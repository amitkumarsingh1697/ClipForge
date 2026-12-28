import { accessible, expect, newAgency, onPhone, shot, test } from './app'
import { addClient, connect } from './steps'

test('the accounts of a client are connected, and a lost permission is shown', async ({ page, request }) => {
  const home = await newAgency(page, 'Plugged In')
  await addClient(page, home, 'Acme')
  await page.getByRole('navigation', { name: 'Acme' }).getByRole('link', { name: 'Accounts' }).click()
  await expect(page.getByRole('heading', { name: 'No account connected' })).toBeVisible()
  await expect(page.getByText('Nothing here reaches a real account')).toBeVisible()

  // Someone changes their mind at the platform
  await page.getByRole('button', { name: 'YouTube' }).click()
  await page.getByRole('button', { name: 'Cancel' }).click()
  await expect(page.getByRole('heading', { name: 'Nothing was connected' })).toBeVisible()
  await page.goBack()
  await page.goBack()

  const login = `acme${Date.now()}`
  await connect(page, 'Instagram and Facebook', login, [`@${login}`, `${login} Page`], async () => {
    expect(new URL(page.url()).search).toBe('')
    await accessible(page, 'choose accounts')
    await shot(page, 'choose-accounts')
  })
  await connect(page, 'YouTube', login, [`${login} TV`])
  await expect(page.getByText('Connected', { exact: true })).toHaveCount(3)
  await request.post(`http://localhost:${Number(new URL(page.url()).port) + 2}/control/revoke?login=${login}`)
  await page.getByRole('button', { name: `Check YouTube ${login} TV now` }).click()
  await expect(page.getByText('does not accept the permission any more')).toBeVisible()
  await accessible(page, 'accounts')
  await onPhone(page, 'accounts')
  await shot(page, 'accounts')
  await expect(page.getByRole('button', { name: 'Notifications: 1 new' })).toBeVisible({ timeout: 40_000 })
  await page.getByRole('button', { name: `Disconnect Facebook ${login} Page` }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Disconnect' }).click()
  await expect(page.getByText(`${login} Page`)).toHaveCount(0)
})
