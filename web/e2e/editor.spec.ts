import { accessible, expect, newAgency, onPhone, shot, test } from './app'
import { addBrand, addClient, projectWithClip } from './steps'

test('a clip is edited, and an older version comes back', async ({ page }) => {
  test.setTimeout(240_000)
  const home = await newAgency(page, 'Fine Cut')
  await addClient(page, home, 'Acme')
  await addBrand(page, 'Acme')
  await projectWithClip(page, 'Acme', 'Podcast')
  await page.getByRole('listitem').filter({ hasText: 'Ready' }).getByRole('link').click()
  await page.getByRole('link', { name: 'Edit', exact: true }).click()
  await expect(page.getByRole('heading', { name: /^Edit/, level: 1 })).toBeVisible()
  const make = page.getByRole('button', { name: /^(Make|Save) new version$/ })
  await expect(make).toBeDisabled()

  // The original plays, from the start of the clip
  const player = page.getByLabel('The original video')
  await expect.poll(() => player.evaluate((v: HTMLVideoElement) => v.readyState)).toBeGreaterThan(1)
  await page.getByRole('button', { name: 'Play' }).click()
  const time = () => player.evaluate((v: HTMLVideoElement) => v.currentTime)
  const began = await time()
  await expect.poll(time).toBeGreaterThan(began + 0.5)
  await page.getByRole('button', { name: 'Pause' }).click()
  await accessible(page, 'editor')
  await onPhone(page, 'editor')
  await shot(page, 'editor')

  // Both ends move with the keyboard, and never closer than a clip can be short
  const start = page.getByLabel('Start of the clip')
  const was = Number(await start.inputValue())
  await start.focus()
  await page.keyboard.press('ArrowRight')
  await page.keyboard.press('ArrowRight')
  await expect.poll(async () => Number(await start.inputValue())).toBeCloseTo(was + 0.2, 1)
  const end = Number(await page.getByLabel('End of the clip').inputValue())
  await page.getByLabel('Starts at second').fill(String(end))
  await page.keyboard.press('Enter')
  await expect.poll(async () => Number(await start.inputValue())).toBeCloseTo(end - 5, 1)

  // No speech is in this video, so the lines are written by hand
  await page.getByRole('button', { name: 'Captions' }).click()
  await page.getByRole('button', { name: /^Add a line at/ }).click()
  await page.keyboard.type('Right here')
  await accessible(page, 'captions')
  await shot(page, 'editor-captions')

  await page.getByRole('button', { name: 'Picture' }).click()
  await page.getByLabel('Part of the picture').focus()
  await page.keyboard.press('Home')
  await expect(page.getByText('Chosen by hand.')).toBeVisible()
  await accessible(page, 'picture')
  await shot(page, 'editor-picture')
  await page.getByRole('button', { name: 'Cover', exact: true }).click()
  await page.getByLabel('Text on the cover').fill('Big moment')
  await page.getByRole('button', { name: /^Use the moment at/ }).click()
  await accessible(page, 'cover')

  // Nobody loses work by accident
  await page.getByRole('link', { name: 'Dashboard' }).first().click()
  await page.getByRole('dialog', { name: 'Leave without saving?' }).getByRole('button', { name: 'Keep' }).click()
  await expect(page.getByText('5 changes, not saved yet')).toBeVisible()
  await make.click()
  await expect(page).toHaveURL(/clip=/)
  const clip = page.getByRole('dialog')
  await expect(clip.getByText('Ready', { exact: true })).toBeVisible({ timeout: 90_000 })
  await expect(clip.getByLabel('Version').locator('option')).toHaveCount(2)
  await expect(clip.getByText('0:05', { exact: true })).toBeVisible()
  await shot(page, 'edited')

  // What was changed is where the next edit starts
  await clip.getByRole('link', { name: 'Edit', exact: true }).click()
  await page.getByRole('button', { name: 'Captions' }).click()
  await expect(page.getByRole('textbox', { name: /^Caption at/ })).toHaveValue('Right here')
  await page.getByRole('button', { name: 'Texts' }).click()
  await page.getByLabel('Title').fill('A new name')
  await page.getByRole('button', { name: 'Save new version' }).click()
  await expect(page.getByRole('dialog', { name: 'A new name' })).toBeVisible()
  await expect(clip.getByLabel('Version').locator('option')).toHaveCount(3)

  await clip.getByLabel('Version').selectOption('1')
  await clip.getByRole('button', { name: 'Go back to version 1' }).click()
  await expect(clip.getByLabel('Version').locator('option')).toHaveCount(4)
  await expect(clip.getByText('0:05', { exact: true })).toHaveCount(0) // as long as it was
  await accessible(page, 'versions')
})
