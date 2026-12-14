import { defineConfig, devices } from "@playwright/test";

// The one browser check (SPEC.md section 9, M9): sign in, open "Ready to send",
// click Send on the first draft, and see the test-mode result. Chromium only.
//
// Two modes:
//
// 1. Default (no E2E_BASE_URL). Playwright starts `next dev` itself with the
//    made-up fixture data (DASHBOARD_FIXTURES=1). Nothing is sent: the send
//    route answers ok with the warning "Fixture mode: nothing was sent."
//    Stop your own `npm run dev` first: only one dev server may run per folder.
//
// 2. Real (E2E_BASE_URL set, for example the deployed site). No server is
//    started. The password comes from E2E_PASSWORD, which you set in your own
//    shell. The site must run with SEND_MODE=test: the test refuses to click
//    Send when the page says Live. A test send lands in the owner's own inbox.

const PORT = 3601;
const HOST = "127.0.0.1";

const realUrl = (process.env.E2E_BASE_URL ?? "").trim();
const REAL_MODE = realUrl !== "";

if (REAL_MODE && !/^https?:\/\/[^\s/]+/i.test(realUrl)) {
  throw new Error("E2E_BASE_URL must start with http:// or https://");
}

// Test-only values for the throwaway dev server. They are not secrets: the server
// only exists for the length of the run, listens on the loopback address and
// serves made-up data. They meet the app's minimums (password 12+, secret 32+).
const FIXTURE_PASSWORD = "e2e-fixture-password";
const FIXTURE_SESSION_SECRET = "e2e-fixture-session-secret-0123456789";

if (!REAL_MODE) process.env.E2E_PASSWORD = FIXTURE_PASSWORD;

const baseURL = REAL_MODE ? realUrl.replace(/\/+$/, "") : `http://${HOST}:${PORT}`;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: !!process.env.CI,
  // The first request to each page compiles it in dev, and a real send takes a few seconds.
  timeout: 90_000,
  expect: { timeout: 20_000 },
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL,
    actionTimeout: 20_000,
    navigationTimeout: 60_000,
    // Real mode types a real password and shows real drafts: keep no trace, screenshot or video.
    trace: REAL_MODE ? "off" : "retain-on-failure",
    screenshot: REAL_MODE ? "off" : "only-on-failure",
    video: "off",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: REAL_MODE
    ? undefined
    : {
        command: `node node_modules/next/dist/bin/next dev -p ${PORT} -H ${HOST}`,
        url: `http://${HOST}:${PORT}/login`,
        // Never reuse a server found on the port: it could be a dev server with real data.
        reuseExistingServer: false,
        timeout: 180_000,
        stdout: "ignore",
        stderr: "pipe",
        env: {
          NODE_ENV: "development",
          DASHBOARD_FIXTURES: "1",
          DASHBOARD_PASSWORD: FIXTURE_PASSWORD,
          SESSION_SECRET: FIXTURE_SESSION_SECRET,
          // Belt and braces: even if fixture mode failed, this server could not send anything real.
          SEND_MODE: "test",
          GMAIL_ADDRESS: "",
          GMAIL_APP_PASSWORD: "",
          SUPABASE_URL: "",
          SUPABASE_SERVICE_ROLE_KEY: "",
        },
      },
});
