import base from "./playwright.config";
export default { ...base, webServer: undefined, use: { baseURL: "https://filecheck-india.vercel.app", trace: "off" }, timeout: 120_000, expect: { timeout: 45_000 } };
