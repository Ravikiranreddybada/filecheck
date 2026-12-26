import { expect, test, type Page } from "@playwright/test";

// Banking and KYC files (backend/app/specs/catalog.py, the kyc category). Needs the API running with
// the specs seeded (see playwright.config.ts).

async function noSideScroll(page: Page) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(wide, "page scrolls sideways").toBeLessThanOrEqual(1);
}

async function startWithSample(page: Page, spec: string, sample: string) {
  await page.goto(`/s/${spec}`);
  await page.getByTestId("consent").check();
  await page.getByTestId(`sample-${sample}`).click();
  await expect(page).toHaveURL(/\/o\/.+\?t=/);
}

test("home lists Banking and KYC first, and the selfie page shows 3:4 and the KYC notice", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("KYC");
  await expect(page.locator("[data-testid^=group-]").first()).toContainText("Banking & KYC");
  await noSideScroll(page);

  await page.getByTestId("group-kyc").click();
  await expect(page).toHaveURL(/\/g\/kyc$/);
  await noSideScroll(page);
  await page.getByTestId("spec-kyc_selfie").click();
  await expect(page).toHaveURL(/\/s\/kyc_selfie$/);
  await expect(page.getByTestId("kyc-notice")).toBeVisible();
  await expect(page.getByText("3:4 (width:height)")).toBeVisible();
  // The PAN specs wait for a check of the official page, so they are not on sale.
  for (const path of ["/g/kyc", "/specs"]) {
    await page.goto(path);
    await expect(page.getByTestId("spec-kyc_selfie")).toBeVisible();
    await expect(page.getByTestId("spec-pan_photo")).toHaveCount(0);
    await noSideScroll(page);
  }
});

test("a KYC selfie takes a busy wall and is ready to pay", async ({ page }) => {
  await startWithSample(page, "kyc_selfie", "photo_busy_background");
  await expect(page.getByTestId("item-1")).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
  await expect(page.getByTestId("total")).toHaveText("₹19");
  await noSideScroll(page);
});

test("an ID card photo is flattened, its details are confirmed, then it is ready", async ({ page }) => {
  await page.goto("/s/kyc_id_card");
  // Card samples are made for this spec and come first.
  await expect(page.getByTestId("sample-card_good")).toBeVisible();
  await page.getByTestId("consent").check();
  await page.getByTestId("sample-card_good").click();
  const item = page.getByTestId("item-1");
  await expect(item).toHaveAttribute("data-state", "needs_customer", { timeout: 30_000 });
  await expect(item.getByRole("button", { name: "These details are right" })).toBeVisible();
  for (const input of await item.locator("form input").all()) {
    if (!(await input.inputValue())) await input.fill("CHECKED");
  }
  await item.getByRole("button", { name: "These details are right" }).click();
  await expect(item).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
  await noSideScroll(page);
});

test("a card photo with glare shows the fix and cannot be paid", async ({ page }) => {
  await startWithSample(page, "kyc_id_card", "card_glare");
  await expect(page.getByTestId("item-1")).toHaveAttribute("data-state", "needs_customer", { timeout: 30_000 });
  await expect(page.getByTestId("pay")).toBeDisabled();
});

test("a bank statement PDF skips the details step and is ready as it is", async ({ page }) => {
  await page.goto("/s/kyc_statement_pdf");
  await expect(page.getByTestId("statement-notice")).toBeVisible();
  await page.getByTestId("consent").check();
  await page.getByTestId("sample-statement_text").click();
  await expect(page).toHaveURL(/\/o\/.+\?t=/);
  await expect(page.getByTestId("item-1")).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
});

test("a scanned statement is refused with the net-banking fix", async ({ page }) => {
  await startWithSample(page, "kyc_statement_pdf", "statement_scanned");
  const item = page.getByTestId("item-1");
  await expect(item).toHaveAttribute("data-state", "needs_customer", { timeout: 30_000 });
  await expect(item).toContainText(/net banking/i);
});
