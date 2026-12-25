import { expect, test } from "@playwright/test";

// The home hero and the "Choose a document" dialog (checkout/ChooseDocument.tsx).
test("choose a document: switch spec, see its shape, go to upload", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("hero")).toBeVisible();
  await page.getByTestId("hero-choose").click();

  const dialog = page.getByTestId("choose-dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText("900 × 1200 px")).toBeVisible(); // the hero opens on the KYC selfie
  await expect(dialog.getByTestId("after-crop")).toBeVisible();

  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);

  await page.getByTestId("hero-choose").click();
  await page.getByTestId("choose-select").selectOption("kyc_id_card");
  await expect(dialog.getByText("800–1600 px wide")).toBeVisible();
  const box = await dialog.getByTestId("after-crop").boundingBox();
  expect(box && box.width / box.height).toBeCloseTo(1.586, 1); // ID-1 card shape from /api/specs ratio

  await dialog.getByTestId("choose-upload").click();
  await expect(page).toHaveURL(/\/s\/kyc_id_card$/);
});

test("the iPhone HEIC sample shows a thumbnail", async ({ page }) => {
  await page.goto("/s/in_passport_photo");
  const img = page.getByTestId("sample-photo_good_heic").locator("img");
  await expect(img).toBeVisible();
  await expect.poll(() => img.evaluate((el: HTMLImageElement) => el.naturalWidth)).toBeGreaterThan(0);
});
