import { defineConfig, devices } from "@playwright/test";

// Needs the API running (cd backend && uv run python -m app.cli dev) with the dev ops users made.
// API_URL points the Vite proxy at it; the default is http://127.0.0.1:8100.
// E2E_PORT runs a second Vite (e.g. 5174) next to one already on 5173.
const PORT = process.env.E2E_PORT ?? "5173";

export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  use: { baseURL: `http://127.0.0.1:${PORT}`, trace: "retain-on-failure" },
  webServer: { command: `npx vite --host 127.0.0.1 --port ${PORT} --strictPort`, url: `http://127.0.0.1:${PORT}`,
    reuseExistingServer: true, timeout: 60_000 },
  projects: [
    { name: "mobile-375", use: { ...devices["Desktop Chrome"], viewport: { width: 375, height: 812 }, hasTouch: true } },
    { name: "desktop-1280", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } } },
  ],
});
