import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests/e2e',
  timeout: 30_000,
  retries: 0,
  use: {
    baseURL: 'http://127.0.0.1:5173',
    headless: true,
    viewport: { width: 1440, height: 900 },
    screenshot: 'only-on-failure',
  },
  webServer: [
    {
      command:
        process.env.CI
          ? 'python -m uvicorn app.main:app --host 127.0.0.1 --port 8000'
          : 'C:\\Users\\prash\\miniconda3\\envs\\voiceops\\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000',
      cwd: '../backend',
      env: {
        // Dedicated isolated DB so Playwright E2E tests never contaminate baseline experiments
        DATABASE_URL: 'sqlite:///./voiceops_e2e.db',
        MOCK_LLM: 'true',
      },
      url: 'http://127.0.0.1:8000/health/live',
      reuseExistingServer: !process.env.CI,
      timeout: 30_000,
    },
    {
      command: 'npm run dev -- --host 127.0.0.1 --port 5173',
      url: 'http://127.0.0.1:5173',
      reuseExistingServer: true,
      timeout: 30_000,
    },
  ],
});
