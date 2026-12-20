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
  await expect(first.getByRole("heading")).toHaveText("WooCommerce checkout fix and speed-up");
  await expect(first.getByText("Score 92")).toBeVisible();
  await expect(first.getByText("Reply by: Email or form the poster gave")).toBeVisible();
  await expect(first.getByText("shop-jobs@example.com")).toBeVisible();
  await expect(first.getByText("Alerted")).toBeVisible();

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
});
