import { defineConfig } from '@playwright/test';

const port = Number(process.env.E2E_PORT || 17860);
const baseURL = process.env.E2E_BASE_URL || `http://127.0.0.1:${port}`;
const useExternalServer = Boolean(process.env.E2E_BASE_URL);

export default defineConfig({
  testDir: './e2e',
  timeout: 45_000,
  retries: 0,
  use: {
    baseURL,
    headless: true,
    viewport: { width: 1440, height: 900 },
  },
  ...(useExternalServer
    ? {}
    : {
        webServer: {
          command: `E2E_PORT=${port} ../.venv/bin/python ../scripts/e2e_server.py`,
          url: `${baseURL}/api/health`,
          reuseExistingServer: false,
          timeout: 30_000,
        },
      }),
});
