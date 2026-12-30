import { defineConfig } from '@playwright/test'
import { existsSync } from 'node:fs'

const own = new URL('../.venv/bin/python', import.meta.url)
const python = process.env.PYTHON ?? (existsSync(own) ? own.pathname : 'python3')
// Another port makes a second run possible at the same time, each with its own server and database
export const PORT = Number(process.env.E2E_PORT ?? 8090)
// firefox or webkit, which is the engine of Safari. CI runs what people do most in each of them
const browser = (process.env.BROWSER ?? 'chromium') as 'chromium' | 'firefox' | 'webkit'
export const OUTBOX = `/tmp/clipforge-e2e-outbox-${PORT}`

/** The real app in a real browser: API, PostgreSQL, storage and a worker. Needs TEST_DATABASE_URL and a built web app. */
export default defineConfig({
  testDir: 'e2e',
  outputDir: `test-results/${PORT}`,
  fullyParallel: false,
  workers: 1, // all tests share one server, and the longer ones render videos on the same CPUs
  timeout: 60_000,
  expect: { timeout: 10_000 },
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    actionTimeout: 15_000,
    navigationTimeout: 60_000,
    baseURL: `http://localhost:${PORT}`,
    viewport: { width: 1440, height: 900 },
    browserName: browser,
    launchOptions: { executablePath: browser === 'chromium' ? process.env.CHROMIUM : undefined },
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
  webServer: {
    command: `rm -rf ${OUTBOX} && ${python} ../scripts/dev_hosted.py --port ${PORT}`,
    url: `http://localhost:${PORT}/health`,
    env: { DEV_OUTBOX: OUTBOX, HF_HUB_OFFLINE: '1' },
    timeout: 120_000,
    gracefulShutdown: { signal: 'SIGTERM', timeout: 30_000 },
    stdout: 'ignore',
  },
})
