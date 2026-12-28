import { execFileSync } from 'node:child_process'
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import type { Page } from '@playwright/test'
import { accessible, expect, newAgency, onPhone, shot, test } from './app'

const files = mkdtempSync(join(tmpdir(), 'clipforge-e2e-'))
/** A minute of quiet with ten loud seconds, which is the moment to find. */
function video(name: string) {
  const path = join(files, name)
  execFileSync('ffmpeg', ['-y', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=1280x720:r=30:d=60', '-f', 'lavfi', '-i', 'anoisesrc=d=60:c=pink:a=0.5',
    '-af', "volume='if(between(t,30,40),1,0.02)':eval=frame", '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', path])
  return path
}
function logo() {
  const path = join(files, 'logo.png')
  execFileSync('ffmpeg', ['-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x20c070:s=240x120', '-frames:v', '1', path])
  return path
}

async function addClient(page: Page, home: string, name: string, rights = true) {
  await page.goto(`${home}/clients`)
  await page.getByRole('button', { name: 'Add client' }).first().click()
  await page.getByLabel('Client name').fill(name)
  if (rights) await page.getByLabel('This client allows us').check()
  await page.getByRole('dialog').getByRole('button', { name: 'Add client' }).click()
  await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible()
}

async function addBrand(page: Page, name: string) {
  await page.getByRole('button', { name: 'New brand' }).click()
  await page.getByLabel('Brand name').fill(name)
  await page.getByRole('button', { name: 'Create brand' }).click()
  await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible()
}

const main = (page: Page) => page.getByRole('navigation', { name: 'Main' }).first()

test('five clients, each with a brand that looks like its clips', async ({ page }) => {
  test.setTimeout(180_000)
  const home = await newAgency(page, 'Five Lines')
  await main(page).getByRole('link', { name: 'Clients' }).click()
  await expect(page.getByRole('heading', { name: 'No clients yet' })).toBeVisible()
  await accessible(page, 'no clients')
  await shot(page, 'clients-empty')

  const brands = [['Acme Fitness', '#FF5A36'], ['Bloom Skincare', '#F29CC3'], ['Kite Finance', '#38B6FF'], ['Oak and Ember', '#E0A030'], ['Studio Zen', '#7CE0B0']] as const
  for (const [name, color] of brands) {
    await addClient(page, home, name)
    await addBrand(page, name)
    await page.getByLabel(/^Highlight/).fill(color)
    await expect(page.getByText('You have unsaved changes.')).toBeVisible()
    await page.getByRole('button', { name: 'Save brand' }).click()
    await expect(page.getByText('You have unsaved changes.')).toBeHidden()
  }

  // The last one gets a logo, and its picture comes from a real render
  await page.getByLabel('Logo file').setInputFiles(logo())
  await expect(page.getByAltText('Logo of Studio Zen')).toBeVisible()
  await expect(page.getByText('Taken from a real render')).toBeVisible({ timeout: 90_000 })
  const picture = page.getByAltText('A clip in the look of Studio Zen')
  await expect.poll(() => picture.evaluate((img: HTMLImageElement) => img.naturalHeight)).toBe(1920)
  await accessible(page, 'brand')
  await onPhone(page, 'brand')
  await shot(page, 'brand')

  // Leaving with unsaved changes asks first
  await page.getByLabel('Watermark text').fill('@zen')
  await main(page).getByRole('link', { name: 'Clients' }).click()
  await expect(page.getByRole('dialog', { name: 'Leave without saving?' })).toBeVisible()
  await page.getByRole('button', { name: 'Leave' }).click()
  await expect(page.getByRole('heading', { name: 'Clients', level: 1 })).toBeVisible()
  for (const [name] of brands) await expect(page.getByRole('link', { name: new RegExp(name) })).toBeVisible()
  await accessible(page, 'clients')
  await onPhone(page, 'clients')
  await shot(page, 'clients')

  await page.getByLabel('Find a client').fill('kite')
  await expect(page.getByRole('link', { name: /Acme/ })).toHaveCount(0)
  await page.getByRole('link', { name: /Kite Finance/ }).click()
  await expect(page.getByRole('heading', { name: 'Kite Finance', level: 1 })).toBeVisible()
  await page.getByRole('link', { name: 'Brands', exact: true }).click()
  await expect(page.getByRole('link', { name: /Kite Finance/ })).toBeVisible()
  await accessible(page, 'brands')
  await page.getByRole('link', { name: 'Settings' }).last().click()
  await page.getByLabel('Website').fill('kite.example')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByLabel('Website')).toHaveValue('https://kite.example/')
  await accessible(page, 'client settings')
  await page.getByRole('button', { name: 'Archive' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Archive' }).click()
  await expect(page.getByRole('heading', { name: 'Clients', level: 1 })).toBeVisible()
  await expect(page.getByRole('link', { name: /Kite Finance/ })).toHaveCount(0)
  await page.getByRole('button', { name: 'Archived' }).click()
  await expect(page.getByRole('link', { name: /Kite Finance/ })).toBeVisible()
})

test('a video goes up, its progress is shown, and it becomes a clip', async ({ page }) => {
  test.setTimeout(240_000)
  const home = await newAgency(page, 'Long Cut')
  await addClient(page, home, 'Acme', false)
  await addBrand(page, 'Acme')
  await main(page).getByRole('link', { name: 'Content Studio' }).click()
  await page.getByRole('button', { name: 'New project' }).first().click()
  await page.getByLabel('Project name').fill('Podcast 12')
  await page.getByLabel('Clips per video').fill('1')
  await page.getByLabel('Seconds per clip').fill('15')
  await page.getByText('Shapes and effects').click()
  for (const effect of ['Captions', 'Start with a glimpse', 'End with a slow replay', 'Cut out silent gaps', 'Zoom in', 'Background beat', 'Cover as the first'])
    await page.getByLabel(effect, { exact: effect === 'Captions' }).selectOption('off')
  await accessible(page, 'new project')
  await shot(page, 'new-project')
  await page.getByRole('button', { name: 'Create project' }).click()
  await expect(page.getByRole('heading', { name: 'Podcast 12', level: 1 })).toBeVisible()

  // Nobody can upload before the permission of the client is confirmed
  await expect(page.getByRole('button', { name: 'Choose videos' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Yes, they allow it' }).click()
  await expect(page.getByRole('button', { name: 'Choose videos' })).toBeVisible()
  await accessible(page, 'empty project')
  await shot(page, 'project-empty')

  const text = join(files, 'notes.txt')
  writeFileSync(text, 'not a video')
  await page.getByLabel('Video files').setInputFiles(text)
  await expect(page.getByText('Only video files can be added')).toBeVisible()

  // The page is closed while the file goes up, with one part there and the others on their way
  const file = video('episode.mp4')
  const part = (url: string) => new URL(url).searchParams.get('partNumber')
  const storage = (url: URL) => url.port === '8091'
  let first: string | null = null
  await page.route(storage, async (route) => {
    if (route.request().method() !== 'PUT') return route.fallback()
    if (first === null) {
      first = part(route.request().url())
      return route.fallback()
    }
  })
  await page.getByLabel('Video files').setInputFiles(file)
  const tray = page.getByRole('region', { name: 'Uploads' })
  await expect(tray.getByText('episode.mp4')).toBeVisible()
  await page.waitForResponse((r) => r.request().method() === 'PUT' && r.ok() && storage(new URL(r.url())))
  await accessible(page, 'uploading')
  await shot(page, 'uploading')
  page.once('dialog', (d) => void d.accept()) // "Leave site?"
  await page.reload()
  await page.unroute(storage)

  // Choosing the file again sends only what is missing. One try breaks, and is repeated without anyone noticing
  const sent: (string | null)[] = []
  await page.route(storage, (route) => {
    if (route.request().method() !== 'PUT') return route.fallback()
    sent.push(part(route.request().url()))
    return sent.length === 1 ? route.abort() : route.fallback()
  })
  await page.getByLabel('Video files').setInputFiles(file)
  await expect(page.getByText('Uploads finished')).toBeVisible({ timeout: 60_000 })
  expect(sent.length).toBeGreaterThan(1)
  expect(sent).not.toContain(first)
  await page.unroute(storage)
  await expect(page.getByRole('heading', { name: 'Videos' })).toBeVisible()
  await expect(page.getByRole('progressbar', { name: 'Progress of episode' })).toBeVisible({ timeout: 60_000 })
  await page.getByRole('button', { name: 'Steps' }).click()
  await expect(page.getByText('AI picks the best moments').first()).toBeVisible()
  await accessible(page, 'project at work')
  await shot(page, 'project-working')
  await page.getByRole('button', { name: 'Close uploads' }).click()

  await expect(page.getByRole('heading', { name: 'Clips' })).toBeVisible({ timeout: 60_000 })
  const card = page.getByRole('listitem').filter({ hasText: 'Ready' })
  await expect(card).toBeVisible({ timeout: 120_000 })
  await accessible(page, 'project')
  await onPhone(page, 'project')
  await shot(page, 'project')

  await card.getByRole('link').click()
  await expect(page).toHaveURL(/clip=/)
  const player = page.locator('video')
  await expect.poll(() => player.evaluate((v: HTMLVideoElement) => v.duration)).toBeGreaterThan(10)
  await accessible(page, 'clip')
  await onPhone(page, 'clip')
  await shot(page, 'clip')
  const saved = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Download' }).click()
  expect((await saved).suggestedFilename()).toMatch(/ v1\.mp4$/)
  await page.getByRole('button', { name: 'Close', exact: true }).click()
  await expect(page).not.toHaveURL(/clip=/)

  // The dashboard counts what is there, and every number opens the list behind it
  await main(page).getByRole('link', { name: 'Dashboard' }).click()
  await expect(page.getByRole('link', { name: /^Finished clips\s*1$/ })).toBeVisible()
  await expect(page.getByText('Nothing is waiting for you.')).toBeVisible()
  await accessible(page, 'dashboard')
  await onPhone(page, 'dashboard')
  await shot(page, 'dashboard')
  await page.getByRole('link', { name: /: 1 clip$/ }).click()
  await expect(page.getByRole('button', { name: /^Made on/ })).toBeVisible()
  await expect(page.getByRole('listitem').filter({ hasText: 'Ready' })).toHaveCount(1)
  await page.goBack()
  await page.getByRole('link', { name: /In production\s*1/ }).click()
  await expect(page.getByRole('link', { name: /Podcast 12/ })).toBeVisible()

  // Search with the keyboard alone
  await page.keyboard.press('Control+k')
  const found = page.getByRole('dialog', { name: 'Search' })
  await expect(found.getByRole('combobox')).toBeFocused()
  await page.keyboard.type('episode')
  await expect(found.getByRole('option')).toHaveCount(2) // the video and its clip
  await accessible(page, 'search')
  await shot(page, 'search')
  await page.keyboard.press('ArrowDown')
  await expect(found.getByRole('option', { selected: true })).toContainText('episode')
  await page.keyboard.press('ArrowUp')
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/library\?clip=/)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)

  await page.getByRole('button', { name: 'Notifications' }).click()
  await expect(page.getByRole('dialog', { name: 'Notifications' }).getByText('Clip ready')).toBeVisible()
  await accessible(page, 'notifications')
  await shot(page, 'notifications')
  await page.getByRole('button', { name: 'Close', exact: true }).click()
  await page.getByRole('button', { name: 'Help' }).click()
  await accessible(page, 'help')
  await page.keyboard.press('Escape')

  await main(page).getByRole('link', { name: 'Video Library' }).click()
  await expect(page.getByRole('listitem').filter({ hasText: 'Ready' })).toBeVisible()
  await accessible(page, 'library')
  await onPhone(page, 'library')
  await shot(page, 'library')
  await page.getByRole('button', { name: 'List', exact: true }).click()
  await accessible(page, 'library as a list')
  await page.getByLabel('Status').selectOption('failed')
  await expect(page.getByRole('heading', { name: 'No clip matches' })).toBeVisible()
  await page.goBack() // the filters are in the address
  await page.getByRole('checkbox', { name: /^Select/ }).click()
  await page.getByRole('button', { name: 'Delete' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click()
  await expect(page.getByRole('heading', { name: 'No clips yet' })).toBeVisible()
  await page.getByRole('button', { name: 'Original videos' }).click()
  await expect(page.getByRole('link', { name: 'episode' })).toBeVisible()
  await accessible(page, 'original videos')
})

test('a video that is no video says what is wrong, and can be tried again', async ({ page }) => {
  test.setTimeout(120_000)
  const home = await newAgency(page, 'Broken Reel')
  await addClient(page, home, 'Acme')
  await addBrand(page, 'Acme')
  await page.goto(`${home}/projects`)
  await page.getByRole('button', { name: 'New project' }).first().click()
  await page.getByLabel('Project name').fill('Broken')
  await page.getByRole('button', { name: 'Create project' }).click()
  const broken = join(files, 'broken.mp4')
  writeFileSync(broken, 'this is text')
  await page.getByLabel('Video files').setInputFiles(broken)
  const row = page.getByRole('listitem').filter({ has: page.getByRole('button', { name: 'Actions for broken' }) })
  await expect(row.getByText('Failed')).toBeVisible({ timeout: 60_000 })
  await expect(row.locator('p.text-danger')).toHaveText(/\w+.*\./)
  await accessible(page, 'failed video')
  await shot(page, 'project-failed')
  await expect(page.getByRole('button', { name: 'Notifications: 1 did not work' })).toBeVisible()
  await main(page).getByRole('link', { name: 'Dashboard' }).click()
  await page.getByRole('link', { name: '1 video could not be processed' }).click()
  await expect(page.getByRole('link', { name: 'broken', exact: true })).toBeVisible()
  await page.getByRole('link', { name: 'broken', exact: true }).click()
  await row.getByRole('button', { name: 'Try again' }).click()
  await expect(row.getByRole('button', { name: 'Try again' })).toBeHidden()
  await expect(row.getByText('Failed')).toBeVisible({ timeout: 60_000 })
  await row.getByRole('button', { name: 'Actions for broken' }).click()
  await page.getByRole('menuitem', { name: 'Delete' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click()
  await expect(page.getByRole('button', { name: 'Actions for broken' })).toHaveCount(0)
})
