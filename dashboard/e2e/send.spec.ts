import { expect, test } from "@playwright/test";

// The one browser check (SPEC.md section 9, M9): login, then a send in test mode.
// How to run it, and the two modes, are described in playwright.config.ts.
//
// Never print the password: it is only ever passed to fill().

const REAL_MODE = (process.env.E2E_BASE_URL ?? "").trim() !== "";

// The words the app shows (src/app/(app)/ready/parts.tsx and draft-actions.tsx).
const TEST_BANNER = "Test mode: every email goes to your own inbox";
const TEST_SENT = "Test email sent to your inbox";
const FIXTURE_WARNING = "Fixture mode: nothing was sent.";

test("a wrong password is refused", async ({ page }) => {
  test.skip(REAL_MODE, "Skipped on a real site: a wrong try is saved to its database and counts toward the lockout.");

  await page.goto("/login");
  await page.getByLabel("Password").fill("definitely-not-the-password");
  await page.getByRole("button", { name: "Sign in" }).click();

  // Filtered by text: Next's dev route announcer is also an alert.
  await expect(page.getByRole("alert").filter({ hasText: "Wrong password" })).toBeVisible();
  await expect(page).toHaveURL(/\/login$/);
  expect((await page.context().cookies()).some((c) => c.name === "jh_session")).toBe(false);
});

test("sign in, then send the first draft in test mode", async ({ page, context }) => {
  const password = process.env.E2E_PASSWORD ?? "";
  if (!password) throw new Error("E2E_PASSWORD is not set. Real mode needs the dashboard password in that variable.");

  await test.step("a page behind the login sends a signed-out visitor to the login page", async () => {
    await page.goto("/ready");
    await expect(page).toHaveURL(/\/login$/);
  });

  await test.step("the right password signs in", async () => {
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page).not.toHaveURL(/\/login/);
    const session = (await context.cookies()).find((c) => c.name === "jh_session");
    expect(session, "the login cookie is set").toBeDefined();
    expect(session?.httpOnly, "the login cookie is http-only").toBe(true);
  });

  await test.step("open Ready to send", async () => {
    await page.getByRole("link", { name: "Ready to send" }).click();
    await expect(page).toHaveURL(/\/ready$/);
    await expect(page.getByRole("heading", { level: 1, name: "Ready to send" })).toBeVisible();
  });

  await test.step("the page says it is in test mode", async () => {
    const banner = page.getByText(/^(Test mode|Live):/);
    await expect(banner).toBeVisible();
    const text = (await banner.innerText()).trim();
    // The safety gate: on a real site that says Live, a click on Send would email a stranger.
    if (!text.startsWith(TEST_BANNER)) {
      throw new Error("The dashboard is not in test mode (its banner does not say so). Refusing to click Send.");
    }
  });

  const cards = page.getByRole("article", { name: /^Draft:/ });
  const noDrafts = page.getByText(/^No drafts (waiting|match)/);
  const loadFailed = page.getByRole("alert").filter({ hasText: "Could not load the drafts" });

  await test.step("the drafts load", async () => {
    await expect(cards.first().or(noDrafts).or(loadFailed)).toBeVisible();
    await expect(loadFailed, "the drafts could not be loaded").toHaveCount(0);
  });

  if ((await cards.count()) === 0) {
    // Only a real site can be empty: the fixture data always has drafts.
    expect(REAL_MODE, "the fixture data should always have drafts").toBe(true);
    const message = "SEND STEP SKIPPED: no drafts are waiting on this site, so there is nothing to send.";
    console.log(message);
    test.info().annotations.push({ type: "skipped", description: message });
    return;
  }

  await test.step("click Send on the first draft", async () => {
    // Let React take over the page before the click, so the answer shows without a reload.
    await page.waitForLoadState("networkidle");
    const card = cards.first();
    // The accessible name is "Send : <job title>" (the title is screen-reader-only text).
    // The anchored pattern leaves out "Send anyway", which only appears after a refusal.
    await card.getByRole("button", { name: /^Send\s*:/ }).click();

    // The answer appears here once the send finishes (it is empty while sending).
    const answer = card.locator('div[aria-live="polite"]');
    await expect(answer).toHaveText(/\S/, { timeout: REAL_MODE ? 60_000 : 30_000 });
    // If the server refused, this fails with the app's own wording, which names the reason.
    await expect(answer).toContainText(TEST_SENT);

    if (REAL_MODE) {
      await expect(answer).not.toContainText(FIXTURE_WARNING);
    } else {
      await expect(answer).toContainText(FIXTURE_WARNING);
    }
  });
});
