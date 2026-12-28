import { readFileSync } from 'node:fs'
import { accessible, expect, newAgency, onPhone, shot, test } from './app'
import { addBrand, addClient, main, video } from './steps'

const DRIVE = 'Google Drive stand-in'

test('videos come from Google Drive, and only the picked ones', async ({ page, request }) => {
  test.setTimeout(240_000)
  const login = `mia${Date.now()}`
  const platforms = `http://localhost:${Number(process.env.E2E_PORT ?? 8090) + 2}`
  const put = (name: string, data: Buffer) => request.post(`${platforms}/control/drive`, { params: { login, name }, data })
  await put('Founder talk.mp4', readFileSync(video('drive.mp4')))
  await put('Private.mp4', Buffer.from('x'))
  await put('Empty.mp4', Buffer.alloc(0))

  const home = await newAgency(page)
  await addClient(page, home, 'Acme')
  await addBrand(page, 'Acme')
  await main(page).getByRole('link', { name: 'Content Studio' }).click()
  await page.getByRole('button', { name: 'New project' }).first().click()
  const form = page.getByRole('dialog')
  await form.getByLabel('Project name').fill('Talks')
  await form.getByLabel('Clips per video').fill('1')
  await form.getByLabel('Seconds per clip').fill('15')
  await form.getByRole('button', { name: 'Create project' }).click()
  const start = page.getByRole('button', { name: 'Google Drive' })
  await expect(start).toBeVisible()
  await shot(page, 'drive-start')
  const project = page.url()

  // Changing one's mind at Google leads back to the project
  await start.click()
  await page.getByRole('button', { name: 'Cancel' }).click()
  await expect(page).toHaveURL(project)

  await start.click()
  await page.getByLabel('Sign in as').fill(login)
  await page.getByRole('button', { name: 'Allow' }).click()
  const drive = page.frameLocator(`iframe[title="${DRIVE}"]`)
  await expect(drive.getByRole('heading', { name: `Drive of ${login}` })).toBeVisible()
  expect(page.url()).not.toContain('code=')
  await drive.getByRole('button', { name: 'Cancel' }).click()
  await expect(page).toHaveURL(project)

  // The second time there is no sign-in
  await start.click()
  await drive.getByLabel('Founder talk.mp4').check()
  await drive.getByLabel('Empty.mp4').check()
  await drive.getByRole('button', { name: 'Select' }).click()
  await expect(page.getByText('This file is empty.')).toBeVisible()
  await expect(page.getByText('1 video added.')).toBeVisible()
  await expect(page.getByText(`${login}@gmail.com`)).toBeVisible()
  await accessible(page, 'Google Drive')
  await shot(page, 'drive-result')
  await onPhone(page, 'Google Drive')
  await page.getByRole('link', { name: 'Back to ClipForge' }).click()

  await expect(page.getByText('Founder talk', { exact: true })).toBeVisible()
  await expect(page.getByText('Private', { exact: true })).toHaveCount(0)
  await expect(page.getByRole('listitem').filter({ hasText: 'Ready' })).toBeVisible({ timeout: 180_000 })
  await page.getByRole('button', { name: 'Steps' }).first().click()
  await expect(page.getByText('Copied from Google Drive')).toBeVisible()

  await start.click()
  await drive.getByRole('button', { name: 'Cancel' }).waitFor()
  await page.locator('iframe').evaluate((f) => f.remove()) // it covers the page
  await page.getByRole('button', { name: 'Disconnect Google Drive' }).click()
  await expect(page).toHaveURL(project)
  await start.click()
  await expect(page.getByLabel('Sign in as')).toBeVisible()
})
