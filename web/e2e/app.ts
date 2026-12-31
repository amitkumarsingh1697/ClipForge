import { AxeBuilder } from '@axe-core/playwright'
import { errors, expect, test as base, type Browser, type Page } from '@playwright/test'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { OUTBOX, PORT } from '../playwright.config'

export const PASSWORD = 'correct horse battery'

/** Every page in every test must be free of script errors and of anything the security policy refuses. */
function watch(page: Page, problems: string[]) {
  // Firefox now and then never reports that the first page of a new window has arrived, while the server goes on answering
  // everybody else. Why is not known. So it is asked once more, and what was there is written down. Twice is a failure
  if (process.env.BROWSER === 'firefox') {
    const goto = page.goto.bind(page)
    page.goto = async (url, options) => {
      const wanted = { waitUntil: 'domcontentloaded', ...options } as const
      try {
        return await goto(url, { timeout: 20_000, ...wanted })
      } catch (e) {
        if (!(e instanceof errors.TimeoutError)) throw e
        process.stderr.write(`Firefox did not report ${url} within 20 seconds. The window shows ${page.url()}. Opening it once more\n`)
        return goto(url, wanted)
      }
    }
  }
  // WebKit's words for a request to our own address that it stopped because the page was left. Our own can't be refused for access
  const left = (text: string) => text.includes(`/localhost:${PORT}/`) && text.endsWith('due to access control checks.')
  page.on('pageerror', (e) => left(e.message) || problems.push(`${page.url()}: ${e.message}`))
  page.on('console', (m) => {
    // The browser itself reports every refused request; those the tests cause on purpose are checked on the page
    if (left(m.text())) return
    // Firefox also reports what it stopped loading because the test went on to the next page (NS_BINDING_ABORTED)
    if (m.type() === 'error' && !m.text().startsWith('Failed to load resource') && !m.text().includes('status=2152398850')) problems.push(`${page.url()}: ${m.text()}`)
  })
}

export const test = base.extend<{ newPerson: () => Promise<Page> }>({
  page: async ({ page }, run) => {
    const problems: string[] = []
    watch(page, problems)
    await run(page)
    expect(problems).toEqual([])
  },
  /** Another person with their own browser. */
  newPerson: async ({ browser }, run) => {
    const problems: string[] = []
    const opened: Awaited<ReturnType<Browser['newContext']>>[] = []
    await run(async () => {
      const context = await browser.newContext()
      opened.push(context)
      const page = await context.newPage()
      watch(page, problems)
      return page
    })
    const found = [...problems] // closing takes a picture, and Playwright's own style for it is refused in WebKit
    for (const c of opened) await c.close()
    expect(found).toEqual([])
  },
})
export { expect }

/** The link in the newest email to this address. */
export const linkFor = (address: string, subject: RegExp) => fromMail(address, subject, /https?:\/\/\S+/)
/** The six digits that a client gets before their first decision. */
export const codeFor = (address: string) => fromMail(address, /Your code for/, /^\d{6}$/m)

async function fromMail(address: string, subject: RegExp, what: RegExp): Promise<string> {
  let found = ''
  await expect(() => {
    const mails = readdirSync(OUTBOX)
      .map((f) => ({ path: `${OUTBOX}/${f}`, at: statSync(`${OUTBOX}/${f}`).mtimeMs }))
      .sort((a, b) => b.at - a.at)
      // Undo quoted-printable: long lines end in "=", and "=" itself is written "=3D"
      .map((f) => readFileSync(f.path, 'utf8').replace(/=\r?\n/g, '').replaceAll('=3D', '='))
    const mail = mails.find((m) => m.includes(`To: ${address}`) && subject.test(m))
    found = mail?.match(what)?.[0] ?? ''
    expect(found).not.toBe('')
  }).toPass({ timeout: 10_000 })
  return found
}

let people = 0
export async function register(page: Page, name: string, email: string) {
  // Everybody has their own address, as in reality: the server allows only so many sign-ups an hour from one
  const address = `10.0.${++people >> 8}.${people & 255}`
  await page.route('**/api/v1/auth/**', (r) => r.continue({ headers: { ...r.request().headers(), 'x-forwarded-for': address } }))
  await page.getByLabel('Your name').fill(name)
  await page.getByLabel('Work email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByLabel('I accept the terms').check()
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByRole('heading', { name: 'Check your email' })).toBeVisible()
  await page.goto(await linkFor(email, /Confirm your email/))
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Confirm and sign in' }).click()
}

let n = 0
/** A new agency with its owner, and the address of its workspace. */
export async function newAgency(page: Page, name = 'Bright Reels'): Promise<string> {
  await page.goto('/register')
  await register(page, 'Asha Rao', `owner${++n}.${Date.now()}@example.com`)
  await page.getByLabel('Agency name').fill(name)
  await page.getByRole('button', { name: 'Create workspace' }).click()
  await expect(page.getByRole('heading', { name: 'Hello, Asha Rao' })).toBeVisible()
  return new URL(page.url()).pathname
}

/** Automated accessibility rules (WCAG 2.2 AA). They find about a third of all problems, so they are a floor. */
export async function accessible(page: Page, name: string) {
  await expect(page.getByRole('status', { name: 'Loading' })).toHaveCount(0)
  // Colours still change right after a page appears, and in WebKit that begins a moment later. So wait until nothing moves
  await page.evaluate(async () => {
    const still = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))
    const moving = () => document.getAnimations().filter((a) => a.effect?.getTiming().iterations !== Infinity && a.playState === 'running')
    await document.fonts.ready
    await still()
    for (let i = 0; i < 20 && moving().length; i++) {
      await Promise.all(moving().map((a) => a.finished.catch(() => {})))
      await still()
    }
  })
  const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze()
  expect(violations.map((v) => `${name}: ${v.id} ${v.nodes.map((x) => x.target.join(' ')).join(', ')}`)).toEqual([])
  const sideways = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  expect(sideways, `${name} scrolls sideways`).toBeLessThanOrEqual(0)
}

/** Pictures to look at: SHOTS=/some/folder npm run e2e */
export async function shot(page: Page, name: string) {
  if (!process.env.SHOTS) return
  const seen = () => [...document.images].every((i) => i.complete || i.getBoundingClientRect().top > innerHeight)
  await page.waitForFunction(seen, undefined, { timeout: 5000 }).catch(() => {})
  await page.screenshot({ path: `${process.env.SHOTS}/${name}.png` })
}

/** The same page on a phone, and back. */
export async function onPhone(page: Page, name: string) {
  const before = page.viewportSize()!
  await page.setViewportSize({ width: 390, height: 844 })
  await accessible(page, `${name} on a phone`)
  await shot(page, `${name}-phone`)
  await page.setViewportSize(before)
}
