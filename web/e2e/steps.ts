// What several tests do on the way to what they are about.
import { execFileSync } from 'node:child_process'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import type { Page } from '@playwright/test'
import { expect, linkFor, register } from './app'

export const files = mkdtempSync(join(tmpdir(), 'clipforge-e2e-'))
/** A minute of quiet with ten loud seconds, which is the moment to find. */
export function video(name: string, picture = 'testsrc2=s=1280x720:r=30:d=60') {
  const path = join(files, name)
  execFileSync('ffmpeg', ['-y', '-v', 'error', '-f', 'lavfi', '-i', picture, '-f', 'lavfi', '-i', 'anoisesrc=d=60:c=pink:a=0.5',
    '-af', "volume='if(between(t,30,40),1,0.02)':eval=frame", '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', path])
  return path
}
export function logo(color = '20c070', size = '240x120') {
  const path = join(files, `logo-${color}-${size}.png`)
  execFileSync('ffmpeg', ['-y', '-v', 'error', '-f', 'lavfi', '-i', `color=c=0x${color}:s=${size}`, '-frames:v', '1', path])
  return path
}

export async function addClient(page: Page, home: string, name: string, rights = true) {
  await page.goto(`${home}/clients`)
  await page.getByRole('button', { name: 'Add client' }).first().click()
  await page.getByLabel('Client name').fill(name)
  if (rights) await page.getByLabel('This client allows us').check()
  await page.getByRole('dialog').getByRole('button', { name: 'Add client' }).click()
  await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible()
}

export async function addBrand(page: Page, name: string) {
  await page.getByRole('button', { name: 'New brand' }).click()
  await page.getByLabel('Brand name').fill(name)
  await page.getByRole('button', { name: 'Create brand' }).click()
  await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible()
}

export const main = (page: Page) => page.getByRole('navigation', { name: 'Main' }).first()

/** Someone new joins the workspace of `boss` with this role, for these clients. */
export async function hire(boss: Page, home: string, person: Page, name: string, role: string, clients: string[], greeting = `Hello, ${name}`) {
  const email = `${name.toLowerCase().replace(/\W/g, '')}.${Date.now()}@example.com`
  await boss.goto(`${home}/team`)
  await boss.getByRole('button', { name: 'Invite' }).first().click()
  const dialog = boss.getByRole('dialog')
  await dialog.getByLabel('Email').fill(email)
  await dialog.getByLabel('Role').selectOption({ label: role })
  for (const c of clients) await dialog.getByLabel(c).check()
  await dialog.getByRole('button', { name: 'Send invitation' }).click()
  await expect(dialog).toBeHidden()
  await person.goto(await linkFor(email, /Invitation to/))
  await person.getByRole('link', { name: 'Create an account' }).click()
  await register(person, name, email)
  await person.getByRole('button', { name: 'Accept the invitation' }).click()
  await expect(person.getByRole('heading', { name: greeting })).toBeVisible()
  return email
}

/** A project with one video and its finished clip, made with as few effects as possible, because those take time. */
export async function projectWithClip(page: Page, client: string, name: string, file = video('talk.mp4')) {
  await main(page).getByRole('link', { name: 'Content Studio' }).click()
  await page.getByRole('button', { name: 'New project' }).first().click()
  const form = page.getByRole('dialog')
  await form.getByLabel('Client', { exact: true }).selectOption({ label: client })
  await form.getByLabel('Project name').fill(name)
  await form.getByLabel('Clips per video').fill('1')
  await form.getByLabel('Seconds per clip').fill('15')
  await form.getByText('Shapes and effects').click()
  for (const effect of ['Start with a glimpse', 'End with a slow replay', 'Cut out silent gaps', 'Zoom in', 'Background beat', 'Cover as the first'])
    await form.getByLabel(effect).selectOption('off')
  await form.getByRole('button', { name: 'Create project' }).click()
  await page.getByLabel('Video files').setInputFiles(file)
  await expect(page.getByRole('listitem').filter({ hasText: 'Ready' })).toBeVisible({ timeout: 120_000 })
  await page.getByRole('button', { name: 'Close uploads' }).click()
}

/** On a client's page Accounts: sign in at the platform's stand-in, and choose. */
export async function connect(page: Page, button: string, login: string, names: string[], look?: () => Promise<void>) {
  await page.getByRole('button', { name: button, exact: true }).click()
  await page.getByLabel('Sign in as').fill(login)
  await page.getByRole('button', { name: 'Allow' }).click()
  for (const name of names) await page.getByLabel(name).check()
  await look?.()
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
  for (const name of names) await expect(page.getByRole('listitem').filter({ hasText: name })).toBeVisible()
}

/** A colleague's yes, for a client who isn't asked. The clip is open in its dialog. */
export async function approveHere(page: Page) {
  await page.getByRole('dialog').getByRole('link', { name: 'Review and comments' }).click()
  await page.getByRole('button', { name: 'Send for review' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Send' }).click()
  await page.getByRole('button', { name: 'Approve' }).click()
  await expect(page).toHaveURL(/\/approvals/) // on to the next one
}
export async function clientIsNotAsked(page: Page) {
  await page.getByLabel('The client', { exact: true }).uncheck()
  await page.locator('section').filter({ has: page.getByRole('heading', { name: 'Who approves a clip' }) }).getByRole('button', { name: 'Save who approves' }).click()
  await expect(page.getByText('Saved.')).toBeVisible()
}

type Posted = { id: string; login: string; platform: string; title: string }
/** The stand-in for the platforms, which runs next to the app. */
const control = (page: Page, path: string) => `http://localhost:${Number(new URL(page.url()).port) + 2}/control/${path}`
export const postedAs = async (page: Page, login: string) =>
  ((await (await page.request.get(control(page, 'posts'))).json()) as Posted[]).filter((p) => p.login === login)
/** What the platform will say about this post, in its own words. */
export const reached = (page: Page, post: string, numbers: Record<string, number | string>) => page.request.post(control(page, `numbers?post=${post}`), { data: numbers })

/** Posts the only clip in the library, or in this view of it, now, on these accounts. */
export async function postNow(page: Page, accounts: string[], library?: string) {
  if (library) await page.goto(library)
  else await main(page).getByRole('link', { name: 'Video Library' }).click()
  await page.getByRole('main').getByRole('listitem').getByRole('link').first().click()
  await page.getByRole('dialog').getByRole('button', { name: 'Schedule' }).click()
  const form = page.getByRole('dialog').last()
  for (const name of accounts) await form.getByLabel(name).check()
  if (accounts.some((name) => name.endsWith('on TikTok'))) await form.getByLabel('Who can see it on TikTok').selectOption({ label: 'Everyone' })
  await form.getByRole('button', { name: 'Now', exact: true }).click()
  await form.getByRole('button', { name: 'Post now' }).click()
  await expect(page.getByRole('region', { name: 'Posts' }).getByText('Posted', { exact: true })).toHaveCount(accounts.length, { timeout: 150_000 }) // a platform that fails is asked again after a minute
}
/** The platform does this step next time, but its answer gets lost. */
export const loseAnswer = (page: Page, step: string) => page.request.get(control(page, `lose?step=${step}`))
