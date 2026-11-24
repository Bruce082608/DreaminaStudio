import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests/browser',
  timeout: 45000,
  fullyParallel: false,
  workers: 1,
  // Reduced motion keeps runs deterministic; the 'motion' tests and others that check animations opt back in.
  use: { baseURL: 'http://127.0.0.1:4178', viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce',
    launchOptions: { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined },
    trace: 'retain-on-failure' },
  webServer: { command: 'npm run dev -- --host 127.0.0.1 --port 4178 --strictPort',
    url: 'http://127.0.0.1:4178', reuseExistingServer: !process.env.CI },
});
