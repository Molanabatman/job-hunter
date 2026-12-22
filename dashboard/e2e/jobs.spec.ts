import { expect, test } from "@playwright/test";

test("job views keep their filters across pages and include older job type spellings", async ({ page }) => {
  test.skip(!!process.env.E2E_BASE_URL, "This test uses fixture jobs.");

  await page.goto("/");
  await page.getByLabel("Password").fill(process.env.E2E_PASSWORD ?? "");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Apply by hand" })).toBeVisible();

  await expect(page.getByRole("button", { name: "Remote", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("heading", { name: "MERN Stack Developer" })).toHaveCount(0);
  await page.getByRole("button", { name: "24 h" }).click();
  await expect(page).toHaveURL(/age=24/);
  await page.getByLabel("Job type").selectOption("full_time");
  await expect(page).toHaveURL(/type=full_time/);
  await expect(page.getByRole("heading", { name: "Remote Developer 1", exact: true })).toBeVisible();

  const next = page.getByRole("link", { name: "Next page" });
  await expect(next).toHaveAttribute("href", /type=full_time&age=24&after=/);
  await next.click();
  await expect(page.getByRole("heading", { name: "Remote Developer 23" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Remote Developer 1", exact: true })).toHaveCount(0);
  await expect(page.getByLabel("Job type")).toHaveValue("full_time");
  await expect(page.getByRole("button", { name: "24 h" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("Eligibility unclear").first()).toBeVisible();

  await page.getByRole("link", { name: "Previous page" }).click();
  await expect(page.getByRole("heading", { name: "Remote Developer 1", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Pakistan only" }).click();
  await expect(page.getByRole("heading", { name: "MERN Stack Developer" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Remote Developer 1", exact: true })).toHaveCount(0);
  await expect(page.getByText("Last 48 hours")).toBeVisible();
  await page.getByRole("button", { name: "Remote + Pakistan" }).click();
  await expect(page.getByRole("heading", { name: "Remote Developer 1", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "MERN Stack Developer" })).toBeVisible();
});

test("region-locked jobs stay hidden until asked for; jobs open to Pakistan are marked", async ({ page }) => {
  test.skip(!!process.env.E2E_BASE_URL, "This test uses fixture jobs.");

  // Fixture jobs on the Automation track: one remote in APAC (tagged pk_open), one locked to the EU.
  const openJob = page.getByRole("heading", { name: "Workflow Automation Engineer" });
  const lockedJob = page.getByRole("heading", { name: "Python Automation Developer" });
  // By role, so only what is on screen counts: a page left behind stays in the DOM, hidden.
  const filters = page.getByRole("region", { name: "Filters" });
  const showLocked = filters.getByRole("button", { name: "Show region-locked" });
  const cards = page.getByRole("article");

  await page.goto("/");
  await page.getByLabel("Password").fill(process.env.E2E_PASSWORD ?? "");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Apply by hand" })).toBeVisible();

  // Off by default: the APAC job is listed with its badge, the EU-only job is not.
  await expect(showLocked).toHaveAttribute("aria-pressed", "false");
  const openCard = cards.filter({ has: openJob });
  await expect(openCard.getByText("Open to Pakistan", { exact: true })).toBeVisible();
  await expect(openCard.getByText("Remote: Remote - APAC", { exact: true })).toBeVisible();
  await filters.getByLabel("Track").selectOption("automation");
  await expect(page).toHaveURL(/track=automation/);
  await expect(cards).toHaveCount(1);
  await expect(openJob).toBeVisible();
  await expect(lockedJob).toHaveCount(0);

  // On: the region-locked job is listed too, without the badge, and the URL says so.
  await showLocked.click();
  await expect(page).toHaveURL(/track=automation&locked=1/);
  await expect(showLocked).toHaveAttribute("aria-pressed", "true");
  await expect(cards).toHaveCount(2);
  await expect(lockedJob).toBeVisible();
  await expect(openJob).toBeVisible();
  await expect(cards.filter({ has: lockedJob }).getByText("Open to Pakistan")).toHaveCount(0);

  // The switch is on Apply by hand only, and this browser keeps the choice.
  await page.getByRole("link", { name: "Ready to send" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Ready to send" })).toBeVisible();
  await expect(filters.getByLabel("Job type")).toBeVisible();
  await expect(showLocked).toHaveCount(0);
  await page.getByRole("link", { name: "Apply by hand" }).click();
  await expect(page).toHaveURL(/locked=1/);
  await expect(lockedJob).toBeVisible();

  // Off again: hidden again.
  await showLocked.click();
  await expect(page).not.toHaveURL(/locked=1/);
  await expect(showLocked).toHaveAttribute("aria-pressed", "false");
  await expect(cards).toHaveCount(1);
  await expect(lockedJob).toHaveCount(0);
  await expect(openJob).toBeVisible();

  // Paging keeps the choice: on all tracks, the region-locked jobs come last, on page 2.
  await filters.getByLabel("Track").selectOption("");
  await expect(page).toHaveURL(/\/$/);
  await showLocked.click();
  await expect(page).toHaveURL(/\/\?locked=1$/);
  const next = page.getByRole("link", { name: "Next page" });
  await expect(next).toHaveAttribute("href", /locked=1&after=/);
  await next.click();
  await expect(lockedJob).toBeVisible();
  await expect(showLocked).toHaveAttribute("aria-pressed", "true");
});
