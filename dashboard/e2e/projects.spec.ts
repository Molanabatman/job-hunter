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

  // The Upwork lane: an outside contact shows where its route came from and the day's
  // count; the draft has a subject and opens with the truthful "I saw your post" line.
  const upwork = page.locator("article").filter({ hasText: "Online booking for our yoga studio" });
  await expect(upwork.getByText(/^Outside contact: the public contact route.*lotus\.example\.com\.$/)).toBeVisible();
  await expect(upwork.getByText("info@lotus.example.com", { exact: true })).toBeVisible();
  await expect(upwork.getByText(/Read your own notes on this lane.*Today: 0 of 5\./)).toBeVisible();
  await expect(upwork.getByText("3 applicants", { exact: false })).toBeVisible();
  await cardButton(page, "Copy subject", "Online booking for our yoga studio").click();
  await expect(upwork.getByText("Subject copied.")).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("Online booking for your studio");
  await cardButton(page, "Copy message", "Online booking for our yoga studio").click();
  const outsideCopy = await page.evaluate(() => navigator.clipboard.readText());
  expect(outsideCopy.startsWith("I saw your post about online booking for your studio. Double bookings")).toBe(true);

  // One message per business: a second lead from a business already contacted is refused.
  await cardButton(page, "Replied", "Bakery order form with delivery slots").click();
  await expect(page.getByRole("main").getByRole("alert")).toHaveText(/You already contacted this business once/);
  await expect(page.getByRole("heading", { name: "Bakery order form with delivery slots" })).toBeVisible();

  // Bid only: kept out of New, fewest applicants first.
  await expect(page.getByRole("heading", { name: "Fix a slow WooCommerce checkout" })).toHaveCount(0);
  await page.getByRole("link", { name: /^Bid only/ }).click();
  await expect(page).toHaveURL(/status=bid_only/);
  const firstBid = page.locator("article").first();
  await expect(firstBid.getByRole("heading", { level: 2 })).toHaveText("Fix a slow WooCommerce checkout");
  await expect(firstBid.getByText("Reply by: Bid only · no open route found")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Website for my agency (bids only)" })).toBeVisible();
  await page.getByRole("link", { name: /^New/ }).click();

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
