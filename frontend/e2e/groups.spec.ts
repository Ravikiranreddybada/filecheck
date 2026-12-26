import { expect, test, type Page } from "@playwright/test";

async function noSideScroll(page: Page) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(wide, "page scrolls sideways").toBeLessThanOrEqual(1);
}

// Home shows the groups; each group page lays its documents out to suit them (checkout/Group*.tsx).
test("home tiles open a group page with its own layout", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("group-tiles")).toBeVisible();
  await noSideScroll(page);

  for (const [slug, layout] of [["kyc", "gallery"], ["cards", "cardgrid"], ["id-pdfs", "checklist"]]) {
    await page.goto("/");
    await page.getByTestId(`group-${slug}`).click();
    await expect(page).toHaveURL(new RegExp(`/g/${slug}$`));
    await expect(page.getByTestId(`layout-${layout}`)).toBeVisible();
    await noSideScroll(page);
  }
});

test("a group page can open the chooser, and an unknown group says not found", async ({ page }) => {
  await page.goto("/g/passport-visa");
  await page.getByTestId("group-compare").click();
  await expect(page.getByTestId("choose-dialog")).toBeVisible();
  await page.keyboard.press("Escape");

  await page.goto("/g/nope");
  await expect(page.getByText("Group not found")).toBeVisible();
});

test("All specs searches across groups", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("all-specs-link").click();
  await expect(page).toHaveURL(/\/specs$/);
  await page.getByTestId("all-search").fill("passport");
  await expect(page.getByTestId("spec-in_passport_photo")).toBeVisible();
  await expect(page.getByTestId("spec-kyc_selfie")).toHaveCount(0);
  await noSideScroll(page);
});
