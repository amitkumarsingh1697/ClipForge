// What several tests do on the way to what they are about.
import { execFileSync } from 'node:child_process'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import type { Page } from '@playwright/test'
import { expect, linkFor, register } from './app'

export const files = mkdtempSync(join(tmpdir(), 'clipforge-e2e-'))
/** A minute of quiet with ten loud seconds, which is the moment to find. */
export function video(name: string) {
  const path = join(files, name)
  execFileSync('ffmpeg', ['-y', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=1280x720:r=30:d=60', '-f', 'lavfi', '-i', 'anoisesrc=d=60:c=pink:a=0.5',
    '-af', "volume='if(between(t,30,40),1,0.02)':eval=frame", '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', path])
  return path
}
export function logo() {
  const path = join(files, 'logo.png')
  execFileSync('ffmpeg', ['-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x20c070:s=240x120', '-frames:v', '1', path])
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
export async function hire(boss: Page, home: string, person: Page, name: string, role: string, clients: string[]) {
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
  await expect(person.getByRole('heading', { name: `Hello, ${name}` })).toBeVisible()
}
