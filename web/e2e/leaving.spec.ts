import { accessible, expect, newAgency, onPhone, PASSWORD, shot, test } from './app'
import { addClient } from './steps'

test('an owner downloads everything, deletes the workspace, brings it back, and leaves', async ({ page }) => {
  test.setTimeout(120_000)
  const home = await newAgency(page, 'Leaving Agency')
  await addClient(page, home, 'Acme')
  await page.goto(`${home}/settings/data`)
  await expect(page.getByText('No download yet.')).toBeVisible()
  await page.getByRole('button', { name: 'Make a download' }).click()
  const [file] = await Promise.all([
    page.waitForEvent('download', { timeout: 40_000 }),
    page.getByRole('list', { name: 'Downloads' }).getByRole('button', { name: 'Download' }).click({ timeout: 40_000 }),
  ])
  expect(file.suggestedFilename()).toMatch(/^clipforge-leaving-agency-.*\.zip$/)
  await accessible(page, 'your data')
  await shot(page, 'your-data')
  await onPhone(page, 'your-data')

  await page.getByRole('button', { name: 'Delete workspace' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Type “Leaving Agency”').fill('Something else')
  await dialog.getByLabel('Your password').fill(PASSWORD)
  await dialog.getByRole('button', { name: 'Delete workspace' }).click()
  await expect(dialog.getByText("This is not the workspace's name.")).toBeVisible()
  await accessible(page, 'delete workspace')
  await dialog.getByLabel('Type “Leaving Agency”').fill('Leaving Agency')
  await dialog.getByRole('button', { name: 'Delete workspace' }).click()
  const gone = page.getByRole('list', { name: 'Deleted workspaces' })
  await expect(gone).toContainText('Leaving Agency')
  await accessible(page, 'account with a deleted workspace')
  await gone.getByRole('button', { name: 'Bring back' }).click()
  await expect(gone).toHaveCount(0)

  await page.getByRole('button', { name: 'Delete account' }).click()
  await dialog.getByLabel('Your password').fill(PASSWORD)
  await dialog.getByRole('button', { name: 'Delete account' }).click()
  await expect(dialog.getByRole('alert')).toContainText('You are the only owner')
  await dialog.getByRole('button', { name: 'Close' }).click()
  await page.goto(`${home}/settings/data`)
  await page.getByRole('button', { name: 'Delete workspace' }).click()
  await dialog.getByLabel('Type “Leaving Agency”').fill('Leaving Agency')
  await dialog.getByLabel('Your password').fill(PASSWORD)
  await dialog.getByRole('button', { name: 'Delete workspace' }).click()
  await expect(gone).toBeVisible()
  await page.getByRole('button', { name: 'Delete account' }).click()
  await dialog.getByLabel('Your password').fill(PASSWORD)
  await dialog.getByRole('button', { name: 'Delete account' }).click()
  await expect(page).toHaveURL(/\/sign-in$/)
})

test('anybody can read the terms and what happens with data', async ({ page }) => {
  await page.goto('/register')
  for (const [link, title] of [['terms', 'Terms'], ['privacy page', 'Privacy']] as const) {
    const [text] = await Promise.all([page.waitForEvent('popup'), page.getByRole('link', { name: link }).click()])
    await expect(text.getByRole('heading', { name: title, level: 1 })).toBeVisible()
    await expect(text.getByText('This is a draft.')).toBeVisible()
    await accessible(text, title)
    await shot(text, title.toLowerCase())
    await onPhone(text, title.toLowerCase())
    await text.close()
  }
})
