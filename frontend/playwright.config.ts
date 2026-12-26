import { defineConfig } from '@playwright/test'

// End-to-end tests against the real backend (Neon, Tesseract) and the Vite dev server.
// Uses the Microsoft Edge already installed on Windows, so no browser download.
// Run in frontend/: `npm run e2e` (backend/.env must hold DATABASE_URL).
export default defineConfig({
  testDir: './e2e',
  timeout: 5 * 60_000, // OCR of a 12-page file plus database round trips
  // Each API call takes about 3 s from the laptop (Neon), more when it is slow.
  expect: { timeout: 30_000 },
  workers: 1, // one backend process checks one file at a time
  fullyParallel: false,
  reporter: [['list']],
  use: {
    baseURL: 'http://127.0.0.1:5173',
    channel: process.env.PW_CHANNEL ?? 'msedge',
    trace: 'retain-on-failure',
  },
  webServer: [
    {
      command: 'uv run uvicorn app.main:app --host 127.0.0.1 --port 8000',
      cwd: '../backend',
      // Repeated runs from one address must not meet the hourly and daily limits.
      env: {
        ...(process.env as Record<string, string>),
        GATEWAY_SCANS_PER_IP_HOUR: '1000',
        GATEWAY_GUESTS_PER_IP_HOUR: '1000',
        GATEWAY_SIGNUPS_PER_IP_HOUR: '1000',
        GATEWAY_DAILY_SCAN_LIMIT: '1000',
      },
      url: 'http://127.0.0.1:8000/health',
      reuseExistingServer: true,
      timeout: 120_000,
    },
    {
      command: 'npx vite --host 127.0.0.1 --port 5173 --strictPort',
      url: 'http://127.0.0.1:5173',
      reuseExistingServer: true,
      timeout: 60_000,
    },
  ],
})
