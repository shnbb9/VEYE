import { defineConfig, devices } from "@playwright/test";

/* VEYE end-to-end acceptance against the LOCAL Docker stack
   (platform/scripts/local-up.ps1):
     api      http://localhost:8001
     mailpit  http://localhost:8026
     web      a PRODUCTION build of this project served on http://localhost:3013
              for the length of the run. Playwright builds, starts and STOPS
              it; the person's own VEYE runtime (the Docker web service on
              http://localhost:3012) is never touched, so it is still there
              when the suite exits. CORS for 3013 is in the local env file.
              Set E2E_BASE_URL=http://localhost:3012 to run the suite against
              that Docker development server instead (no build, no server).
   The stack seeds the synthetic QA accounts (app/seed/users.py). Tests that
   need a fresh member sign one up with a unique address. Override the API and
   mailbox with E2E_API_URL / E2E_MAILPIT_URL. */

const externalWeb = process.env.E2E_BASE_URL;
const E2E_PORT = 3013;
const baseURL = externalWeb ?? `http://localhost:${E2E_PORT}`;
const apiURL = process.env.E2E_API_URL ?? "http://localhost:8001";

export default defineConfig({
  testDir: "./e2e",
  // With a look on for the whole run (E2E_SEASONAL), the spec that switches it
  // off and on would pull it out from under the others.
  testIgnore: process.env.E2E_SEASONAL ? /seasonal-look\.spec\.ts/ : undefined,
  globalSetup: "./e2e/global-setup.ts",
  globalTeardown: "./e2e/global-teardown.ts",
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [["list"], ["html", { open: "never", outputFolder: "test-output/playwright-report" }]],
  outputDir: "test-output/playwright-results",
  webServer: externalWeb ? undefined : {
    // `npm run e2e` builds first (pree2e → e2e/build.mjs); this only serves it.
    command: `npx next start -p ${E2E_PORT}`,
    url: `${baseURL}/login`,
    reuseExistingServer: true,
    timeout: 120_000,
    // The same directory `pree2e` built into, never the development server's.
    env: { NEXT_PUBLIC_API_URL: apiURL, NEXT_DIST_DIR: process.env.NEXT_DIST_DIR ?? ".next-e2e" },
  },
  use: {
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    // E2E_COLOR_SCHEME=dark: the visitor's device set to dark. Every account
    // starts on Appearance → Match device (25 Dec 2026), so the whole suite
    // then runs on the dark design: the member app, the console and the
    // screens before sign-in (the marketing pages stay light). e2e/appearance
    // .spec.ts covers choosing Light and Dark themselves.
    colorScheme: process.env.E2E_COLOR_SCHEME === "dark" ? "dark" : "light",
    video: "off",
  },
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } },
    // Safari's engine, on a phone, for the Companion's own screens. Asked for
    // (E2E_WEBKIT=1, after `npx playwright install webkit`), so that a machine
    // with Chromium alone still runs the suite.
    ...(process.env.E2E_WEBKIT === "1" ? [{ name: "webkit-phone", use: { ...devices["iPhone 13"] }, testMatch: /sprout-(responsive|actions)\.spec\.ts/ }] : []),
  ],
});
