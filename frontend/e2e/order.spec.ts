import { expect, test, type Page } from "@playwright/test";

const ADMIN = { email: process.env.E2E_ADMIN_EMAIL ?? "admin@example.com", password: process.env.E2E_ADMIN_PASSWORD ?? "admin-pass-123" };
const DEMO = { email: process.env.E2E_DEMO_EMAIL ?? "demo@example.com", password: process.env.E2E_DEMO_PASSWORD ?? "demo-pass-123" };

async function login(page: Page, who: { email: string; password: string }) {
  await page.goto("/ops");
  await page.getByLabel("Email").fill(who.email);
  await page.getByLabel("Password").fill(who.password);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByTestId("ops-me")).toContainText(who.email);
}

async function noSideScroll(page: Page) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(wide, "page scrolls sideways").toBeLessThanOrEqual(1);
}

test("web order: sample photo → pay (test) → staff approve → download", async ({ page, browser }) => {
  await page.goto("/");
  await noSideScroll(page);
  await page.getByTestId("group-passport-visa").click();
  await page.getByTestId("spec-in_passport_photo").click();
  await page.getByTestId("consent").check();
  await page.getByTestId("sample-photo_good").click();

  await expect(page).toHaveURL(/\/o\/.+\?t=/);
  const orderId = new URL(page.url()).pathname.split("/").pop()!;
  const item = page.getByTestId("item-1");
  await expect(item).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
  await expect(page.getByTestId("total")).toHaveText("₹49");
  await noSideScroll(page);

  await page.getByTestId("pay").click();
  await expect(page).toHaveURL(/\/pay\//);
  await expect(page.getByTestId("pay-step")).toHaveText("Step 1 of 2");
  await page.getByTestId("to-pay").click();
  await page.getByTestId("fake-pay").click();
  await expect(page).toHaveURL(/\/o\/.+/, { timeout: 30_000 });
  await expect(item).toHaveAttribute("data-state", "in_review");

  // Staff side, in its own browser context (its own cookies).
  const staff = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const ops = await staff.newPage();
  await login(ops, ADMIN);
  const queue = await (await ops.request.get("/api/ops/queue")).json() as { order_id: string; order_code: string }[];
  const mine = queue.find((r) => r.order_id === orderId);
  expect(mine, "order is in the review queue").toBeTruthy();
  await ops.getByTestId(`row-${mine!.order_code}`).click();
  await expect(ops.getByTestId("item-panel")).toBeVisible();
  await expect(ops.getByRole("img", { name: "Output" })).toBeVisible();
  await ops.getByTestId("approve").click();
  await expect(ops.getByTestId("item-panel")).toHaveCount(0);
  await staff.close();

  await expect(item).toHaveAttribute("data-state", "delivered", { timeout: 30_000 });
  const dl = page.getByTestId("download");
  await expect(dl).toBeVisible();
  const r = await page.request.get((await dl.getAttribute("href"))!);
  expect(r.status()).toBe(200);
  expect(r.headers()["content-type"]).toContain("image/jpeg");
  const kb = (await r.body()).length / 1024;
  expect(kb).toBeGreaterThanOrEqual(50);
  expect(kb).toBeLessThanOrEqual(100);
});

test("a bad photo shows the fix and cannot be paid", async ({ page }) => {
  await page.goto("/s/in_passport_photo");
  await page.getByTestId("consent").check();
  await page.getByTestId("sample-photo_blurry").click();
  await expect(page.getByTestId("item-1")).toHaveAttribute("data-state", "needs_customer", { timeout: 30_000 });
  await expect(page.getByTestId("pay")).toBeDisabled();
  await expect(page.getByTestId("sample-photo_good")).toBeVisible(); // the re-upload strip, which once pushed the page wide
  await noSideScroll(page);
});

test("demo role sees samples only and cannot solve alerts", async ({ page }) => {
  await login(page, DEMO);
  await expect(page.getByText(/Demo role/)).toBeVisible();
  await page.getByRole("tab", { name: "All open" }).click();
  const rows = page.getByTestId("queue").locator("li");
  for (const row of await rows.all()) await expect(row).toContainText("sample");
  await page.getByRole("link", { name: "Alerts" }).click();
  await expect(page.getByRole("button", { name: "Solved" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Failed jobs" })).toHaveCount(0);
});

test("bulk order: CSV and files, the bad row is listed, the good rows reach one order", async ({ page }) => {
  const samples = "../backend/app/samples/files";
  const fs = await import("node:fs");
  const csv = "file,spec,name\nasha.jpg,in_passport_photo,Asha\nasha_sign.jpg,in_passport_signature,Asha\nnope.jpg,in_passport_photo,\n";
  await page.goto("/");
  await page.getByTestId("bulk-link").click();
  await expect(page).toHaveURL(/\/bulk$/);
  await page.getByTestId("bulk-csv").setInputFiles({ name: "order.csv", mimeType: "text/csv", buffer: Buffer.from(csv) });
  await page.getByTestId("bulk-files").setInputFiles([
    { name: "asha.jpg", mimeType: "image/jpeg", buffer: fs.readFileSync(`${samples}/photo_good.jpg`) },
    { name: "asha_sign.jpg", mimeType: "image/jpeg", buffer: fs.readFileSync(`${samples}/signature_good.jpg`) },
  ]);
  await page.getByTestId("bulk-consent").check();
  await page.getByTestId("bulk-send").click();
  await expect(page.getByTestId("bulk-errors")).toContainText("No uploaded file has this name.");
  await page.getByTestId("bulk-order").click();
  await expect(page.getByTestId("item-1")).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
  await expect(page.getByTestId("item-2")).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
  await expect(page.getByTestId("total")).toHaveText("₹98");
  await noSideScroll(page);
});

test("admin sees analytics and the auto-approve switch", async ({ page }) => {
  await login(page, ADMIN);
  await page.getByRole("link", { name: "Analytics" }).click();
  await expect(page.getByTestId("steps")).toBeVisible();
  const csv = await page.request.get("/api/ops/analytics.csv?days=1");
  expect(csv.ok()).toBeTruthy();
  expect((await csv.text()).split("\n")[0]).toContain("order_code,channel,spec");
  await page.getByRole("link", { name: "Auto-approve" }).click();
  await expect(page.getByTestId("auto-limit")).toBeVisible();
  await expect(page.getByTestId("mode-off")).toBeVisible();
  await noSideScroll(page);
});
