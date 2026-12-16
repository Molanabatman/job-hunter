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
