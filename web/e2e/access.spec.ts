// What the automated rules in app.ts can't see: very large letters, wider letter spacing, high contrast, and the keyboard.
import type { Page } from '@playwright/test'
import { expect, newAgency, shot, test } from './app'
import { addBrand, addClient, projectWithClip } from './steps'

/** Something that a person needs may not be cut off, lie outside of the window, or need scrolling to the side. */
async function fits(page: Page, name: string) {
  const wide = await page.evaluate(() => ({
    page: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    cut: [...document.querySelectorAll<HTMLElement>('a, button, input, select, textarea, h1, h2, h3, label')].filter((e) => {
      const r = e.getBoundingClientRect()
      if (!r.width || !e.checkVisibility({ opacityProperty: true, visibilityProperty: true }) || e.closest('.sr-only')) return false
      for (let up: HTMLElement | null = e; up; up = up.parentElement) if (/auto|scroll/.test(getComputedStyle(up).overflowX) && up !== document.documentElement && up !== document.body) return false // scrolls by itself
      return r.right > innerWidth + 1 || r.left < -1
    }).map((e) => `${e.tagName} ${(e.textContent || e.getAttribute('aria-label') || '').trim().slice(0, 40)}`),
  }))
  expect.soft(wide, name).toEqual({ page: 0, cut: [] })
}

/** Every page says what it is: one main heading, its own title, a language, and a way past the menu. */
async function structure(page: Page, name: string) {
  const found = await page.evaluate(() => ({
    h1: [...document.querySelectorAll('h1')].filter((e) => e.checkVisibility()).length,
    main: document.querySelectorAll('main').length,
    title: document.title.length > 0,
    lang: document.documentElement.lang,
    // A level left out makes the outline that a screen reader offers misleading
    jumps: [...document.querySelectorAll('h1, h2, h3, h4')].filter((e) => e.checkVisibility()).map((e) => Number(e.tagName[1])).reduce<string[]>((out, level, i, all) => (i && level > all[i - 1]! + 1 ? [...out, `h${all[i - 1]} to h${level}`] : out), []),
  }))
  expect.soft(found, name).toEqual({ h1: 1, main: 1, title: true, lang: 'en', jumps: [] })
}

/** Tab through the page: every stop is visible, shows that it has the focus, and isn't hidden behind something. */
async function byKeyboard(page: Page, name: string) {
  await page.evaluate(() => { (document.activeElement as HTMLElement | null)?.blur(); scrollTo(0, 0) })
  const problems: string[] = []
  let stops = 0
  for (; stops < 90; stops++) {
    await page.keyboard.press('Tab')
    const at = await page.evaluate(() => {
      const e = document.activeElement as HTMLElement | null
      if (!e || e === document.body) return null
      const again = e.hasAttribute('data-seen')
      e.setAttribute('data-seen', '')
      const label = `${e.tagName} ${(e.getAttribute('aria-label') || e.textContent || (e as HTMLInputElement).name || e.id).trim().slice(0, 40)}`
      // Hidden radio buttons, checkboxes and file inputs show their focus on the label or box around them
      const shows = (x: Element) => { const c = getComputedStyle(x); return (c.outlineStyle !== 'none' && parseFloat(c.outlineWidth) >= 1) || c.boxShadow !== 'none' }
      const around = [e, e.parentElement, e.nextElementSibling, e.closest('label')].filter((x): x is HTMLElement => !!x)
      const box = around.map((x) => x.getBoundingClientRect()).find((r) => r.width > 4 && r.height > 4)
      const seen = !!box && box.bottom > 0 && box.top < innerHeight && box.right > 0 && box.left < innerWidth
      const top = box && document.elementFromPoint(Math.min(innerWidth - 1, Math.max(0, box.left + box.width / 2)), Math.min(innerHeight - 1, Math.max(0, box.top + box.height / 2)))
      return { again, label, focus: around.some(shows), seen, covered: !!top && !around.some((x) => x.contains(top) || top.contains(x)) }
    })
    if (!at || at.again) break
    // The knobs of the editor's timeline turn from violet to white, which a computed style doesn't tell
    if (!at.focus && !/INPUT (Start|End) of the clip/.test(at.label)) problems.push(`no visible focus: ${at.label}`)
    if (!at.seen) problems.push(`outside of the window: ${at.label}`)
    else if (at.covered) problems.push(`covered: ${at.label}`)
  }
  await page.evaluate(() => document.querySelectorAll('[data-seen]').forEach((e) => e.removeAttribute('data-seen')))
  expect.soft(problems, name).toEqual([])
  expect.soft(stops, `${name} has something to reach`).toBeGreaterThan(0)
}

const SPACING = '* { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important } p { margin-bottom: 2em !important }'

test('every page with very large letters, wide spacing, high contrast and the keyboard alone', async ({ page, newPerson }) => {
  test.setTimeout(900_000)
  const guest = await newPerson()
  const home = await newAgency(page)
  await addClient(page, home, 'Bluebird Coffee')
  const client = new URL(page.url()).pathname.match(/.*\/clients\/[\da-f-]{36}/)![0]
  await page.goto(`${client}/brands`)
  await addBrand(page, 'Bluebird')
  const brand = new URL(page.url()).pathname
  await projectWithClip(page, 'Bluebird Coffee', 'Harvest interview')
  const project = new URL(page.url()).pathname
  const org = ((await (await page.request.get('/api/v1/orgs')).json()) as { items: { id: string }[] }).items[0]!.id
  const clip = ((await (await page.request.get(`/api/v1/orgs/${org}/clips`)).json()) as { items: { id: string }[] }).items[0]!.id

  const within = ['', '/clients', '/campaigns', '/work', '/projects', '/library', '/calendar', '/analytics', '/reports', '/approvals', '/notifications', '/team', '/team/roles',
    '/settings', '/settings/ai', '/settings/usage', '/settings/billing', '/settings/data', '/settings/activity', `/clips/${clip}/edit`, `/clips/${clip}/texts`, `/clips/${clip}/review`].map((p) => home + p)
  const pages: [Page, string][] = [
    ...['/', '/privacy', '/terms', '/sign-in', '/register', '/forgot-password'].map((p): [Page, string] => [guest, p]),
    ...[...within, client, ...['/brands', '/team', '/accounts', '/campaigns', '/analytics', '/settings'].map((p) => client + p), brand, project, '/account'].map((p): [Page, string] => [page, p]),
  ]
  for (const [who, path] of pages) {
    const name = path.replace(/[\da-f]{8}-[\da-f-]+/g, '*').replace(home, 'w') || '/'
    await who.setViewportSize({ width: 1280, height: 900 })
    await who.goto(path)
    await expect(who.getByRole('heading', { level: 1 }).first()).toBeVisible()
    await expect(who.getByRole('status', { name: 'Loading' })).toHaveCount(0)
    await structure(who, name)
    await byKeyboard(who, name)
    // 1280 points at 400 % are 320: WCAG 1.4.10
    await who.setViewportSize({ width: 320, height: 640 })
    await fits(who, `${name} at 400 %`)
    await shot(who, `zoom${name.replaceAll('/', '-')}`)
    await who.setViewportSize({ width: 640, height: 900 })
    await fits(who, `${name} at 200 %`)
    // WCAG 1.4.12. The security policy of the page refuses style tags, so this goes around it like a browser extension
    await who.evaluate((css) => { const s = new CSSStyleSheet(); s.replaceSync(css); document.adoptedStyleSheets = [s] }, SPACING)
    await fits(who, `${name} with wide spacing`)
  }
  await page.setViewportSize({ width: 1280, height: 900 })
  await page.emulateMedia({ forcedColors: 'active', reducedMotion: 'reduce' })
  for (const path of [home, `${home}/settings/usage`, `${home}/calendar`, `${home}/clips/${clip}/edit`]) {
    await page.goto(path)
    await expect(page.getByRole('heading', { level: 1 }).first()).toBeVisible()
    await expect(page.getByRole('status', { name: 'Loading' })).toHaveCount(0)
    await byKeyboard(page, `${path} in high contrast`)
    await shot(page, `contrast${path.replace(home, '').replaceAll('/', '-').slice(0, 9)}`)
  }
})
