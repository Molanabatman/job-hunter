import { expect, test, type Page } from "@playwright/test";

/** A card's button: its label, then the lead title for screen readers ("Skip : <title>"). */
function cardButton(page: Page, label: string, title: string) {
  const escaped = title.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return page.getByRole("button", { name: new RegExp(`^${label}\\s*:\\s*${escaped}$`) });
}

// The Projects page on made-up leads (src/lib/fixtures.ts): cards, route labels,
// status buttons and tabs. Also the lead parts of Health and Settings.

test("project leads: cards, buttons and tabs", async ({ page }) => {
  test.skip(!!process.env.E2E_BASE_URL, "This test uses fixture leads.");

  await page.goto("/");
  await page.getByLabel("Password").fill(process.env.E2E_PASSWORD ?? "");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByRole("link", { name: "Projects" }).click();
  await expect(page.getByRole("heading", { name: "Projects", level: 1 })).toBeVisible();

  // Best score first, with its route and the poster's apply route.
  const first = page.locator("article").first();
  await expect(first.getByRole("heading", { level: 2 })).toHaveText("WooCommerce checkout fix and speed-up");
  await expect(first.getByText("Score 92")).toBeVisible();
  await expect(first.getByText("Reply by: Email or form the poster gave")).toBeVisible();
  await expect(first.getByText("shop-jobs@example.com")).toBeVisible();
  await expect(first.getByText("Alerted")).toBeVisible();

  // The business brief: each line links its page; the robots.txt stop is said plainly.
  await first.getByText("Business brief: Example Shop (shop.example.com)").click();
  await expect(first.getByRole("listitem").filter({ hasText: "Built with: WooCommerce" })).toBeVisible();
  await expect(first.getByRole("link", { name: /^source\s*:\s*Problem$/ })).toHaveAttribute("href", "https://shop.example.com/checkout");
  await page.getByText("Business brief: clinic.example.org").click();
  await expect(page.getByText("The site's robots.txt does not allow reading it.")).toBeVisible();

  // The draft: pick the second first line and copy the message. Nothing is sent.
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await first.getByRole("radio").nth(1).check();
  await cardButton(page, "Copy message", "WooCommerce checkout fix and speed-up").click();
  await expect(first.getByText("Copied. Edit it before you send.")).toBeVisible();
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  expect(copied.startsWith("Your checkout asks for an account before payment")).toBe(true);
  expect(copied).toContain("https://portfolio.example.com/shop-checkout");
  await expect(first.getByText("Projects file: shop-checkout")).toBeVisible();

  // A marketplace that bans links before hire: the draft has no project link and says why.
  const bid = page.locator("article").filter({ hasText: "Booking form for a tutoring site" });
  await expect(bid.getByText("Reply by: Free bid")).toBeVisible();
  await expect(bid.getByText(/^No project link: this site bans links/)).toBeVisible();
  await expect(bid.getByText(/portfolio\.example\.com/)).toHaveCount(0);

  // A post that tells repliers what to write: shown to the owner, never put in the draft.
  await expect(page.getByText("Start your reply with the word pineapple")).toBeVisible();

  // A cross-post shows where else it was posted; a vague post is flagged.
  await expect(page.getByText("Also posted at:")).toBeVisible();
  await expect(page.getByText("Vague", { exact: true })).toBeVisible();
  await expect(page.getByText("Reply by: Bid only")).toBeVisible();

  // Skip a lead: it leaves New and shows under Skipped, then goes back.
  const title = "[Hiring] n8n workflow to sync orders to a sheet";
  await cardButton(page, "Skip", title).click();
  await expect(page.getByRole("heading", { name: title })).toHaveCount(0);
  await page.getByRole("link", { name: /^Skipped/ }).click();
  await expect(page).toHaveURL(/status=skipped/);
  await expect(page.getByRole("heading", { name: title })).toBeVisible();
  await cardButton(page, "Back to new", title).click();
  await expect(page.getByRole("heading", { name: title })).toHaveCount(0);

  // Replied tab: "They answered" only where the poster has not answered yet.
  await page.getByRole("link", { name: /^Replied/ }).click();
  await expect(cardButton(page, "They answered", "Shopify theme tweaks")).toBeVisible();
  await expect(cardButton(page, "They answered", "Make.com scenario for lead intake")).toHaveCount(0);

  // Health: three Apify accounts and the project leads tile.
  await page.getByRole("link", { name: "Health" }).click();
  await expect(page.getByText("Second (Reddit)")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Project leads" })).toBeVisible();
  await expect(page.getByText("reddit_hiring has found nothing for a day.")).toBeVisible();

  // Settings: the phone alert settings.
  await page.getByRole("link", { name: "Settings" }).click();
  await expect(page.getByLabel("Lowest score for an alert")).toHaveValue("70");
  await expect(page.getByLabel("Alerts a day")).toHaveValue("5");
  await expect(page.getByLabel("Lowest score for a draft")).toHaveValue("60");
});
