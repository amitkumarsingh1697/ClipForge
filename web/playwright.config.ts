import { defineConfig } from '@playwright/test'
import { existsSync } from 'node:fs'

const own = new URL('../.venv/bin/python', import.meta.url)
const python = process.env.PYTHON ?? (existsSync(own) ? own.pathname : 'python3')
export const OUTBOX = '/tmp/clipforge-e2e-outbox'

/** The real app in a real browser: API, PostgreSQL, storage and a worker. Needs TEST_DATABASE_URL and a built web app. */
export default defineConfig({
  testDir: 'e2e',
  outputDir: 'test-results',
  fullyParallel: false,
  workers: 1, // all tests share one server, and the longer ones render videos on the same CPUs
  timeout: 60_000,
  expect: { timeout: 10_000 },
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: 'http://localhost:8090',
    viewport: { width: 1440, height: 900 },
    launchOptions: { executablePath: process.env.CHROMIUM },
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
  webServer: {
    command: `rm -rf ${OUTBOX} && ${python} ../scripts/dev_hosted.py --port 8090`,
    url: 'http://localhost:8090/health',
    env: { DEV_OUTBOX: OUTBOX, HF_HUB_OFFLINE: '1' },
    timeout: 120_000,
    gracefulShutdown: { signal: 'SIGTERM', timeout: 30_000 },
    stdout: 'ignore',
  },
})
