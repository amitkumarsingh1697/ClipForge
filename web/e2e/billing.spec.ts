import type { Page } from '@playwright/test'
import { PORT } from '../playwright.config'
import { accessible, expect, newAgency, onPhone, shot, test } from './app'
import { addClient } from './steps'

const control = (what: string) => `http://localhost:${PORT + 2}/control/${what}`
const payPage = (page: Page) => page.getByRole('link', { name: /Open the payment page/ })

async function pay(page: Page) {
  const link = page.getByRole('link', { name: /Open the payment page|Pay now or change the card/ })
  const id = (await link.getAttribute('href'))!.split('/').pop()!
  const [shop] = await Promise.all([page.waitForEvent('popup'), link.click()])
  await shop.getByRole('button', { name: 'Pay' }).click()
  await expect(shop.getByText('Done. You can close this page.')).toBeVisible()
  await shop.close()
  return id
}

test('an agency buys a plan, changes it, misses a payment and cancels', async ({ page }) => {
  test.setTimeout(180_000)
  const home = await newAgency(page, 'Paying Agency')
  await expect(page.getByRole('status', { name: 'Plan' })).toHaveCount(0) // 14 days are left: no need to push
  await page.goto(`${home}/settings/billing`)
  await expect(page.getByText(/^Free until /)).toBeVisible()
  await expect(page.getByText('Test payments.')).toBeVisible()
  await accessible(page, 'billing')
  await shot(page, 'billing-trial')
  await onPhone(page, 'billing-trial')

  await page.getByRole('button', { name: 'Choose Agency Starter' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('heading', { name: 'Who are the invoices for?' })).toBeVisible()
  await dialog.getByLabel('Address').fill('12 MG Road\nBengaluru 560001')
  await dialog.getByLabel('State').selectOption({ label: 'Karnataka' })
  await dialog.getByLabel('GSTIN').fill('29ABCDE1234F1Z0')
  await dialog.getByRole('button', { name: 'Continue' }).click()
  await expect(dialog.getByText('This GSTIN is not valid. Please check it.')).toBeVisible()
  await accessible(page, 'invoice address')
  await dialog.getByLabel('GSTIN').fill('')
  await dialog.getByRole('button', { name: 'Continue' }).click()
  await expect(dialog.getByText('You pay nothing now.', { exact: false })).toBeVisible()
  await expect(dialog.getByText(/From .* it costs ₹4,999 a month/)).toBeVisible()
  await accessible(page, 'plan terms')
  await shot(page, 'billing-terms')
  await dialog.getByRole('button', { name: 'Go on to the payment' }).click()
  await expect(payPage(page)).toBeVisible()
  await accessible(page, 'billing with an open payment')
  await shot(page, 'billing-open')
  const first = await pay(page)
  await expect(page.getByText('Confirmed. Thank you!')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Plan: Agency Starter' })).toBeVisible()
  await expect(page.getByText(/^The next payment of ₹4,999 is on /)).toBeVisible() // the rest of the trial stays free

  // The first month is paid
  await page.request.post(control(`charge?sub=${first}`))
  await expect(async () => {
    await page.reload()
    await expect(page.getByRole('list', { name: 'Invoices' }).getByRole('listitem')).toHaveCount(1, { timeout: 2000 })
  }).toPass({ timeout: 30_000 })
  const invoice = page.getByRole('list', { name: 'Invoices' }).getByRole('listitem')
  await expect(invoice).toContainText('₹4,999')
  const [file] = await Promise.all([page.waitForEvent('download'), invoice.getByRole('link').click()])
  expect(file.suggestedFilename()).toMatch(/\.pdf$/)
  await expect(page.getByRole('heading', { name: 'Plan: Agency Starter' })).toBeVisible()

  // A larger plan costs the difference now
  await page.getByRole('button', { name: 'Upgrade to Growth' }).click()
  await expect(dialog.getByText(/You pay ₹[\d,.]+ now\./)).toBeVisible()
  await dialog.getByRole('button', { name: 'Go on to the payment' }).click()
  const second = await pay(page)
  await expect(page.getByRole('heading', { name: 'Plan: Growth' })).toBeVisible()
  await expect(page.getByRole('list', { name: 'Invoices' }).getByRole('listitem')).toHaveCount(2)
  await accessible(page, 'billing paid')
  await shot(page, 'billing-paid')

  // The next payment fails, and is made good
  await page.request.post(control(`charge?sub=${second}`))
  await page.request.post(control(`charge?sub=${second}&works=0`))
  const notice = page.getByRole('status', { name: 'Plan' })
  await expect(async () => {
    await page.goto(home)
    await expect(notice).toContainText('did not go through', { timeout: 2000 })
  }).toPass({ timeout: 30_000 })
  await accessible(page, 'home with a failed payment')
  await notice.getByRole('link', { name: 'Pay now' }).click()
  await expect(page.getByRole('alert')).toContainText('Your last payment did not go through.')
  await shot(page, 'billing-failed')
  await pay(page)
  await expect(page.getByRole('alert')).toHaveCount(0, { timeout: 30_000 })
  await expect(notice).toHaveCount(0)

  await page.getByRole('button', { name: 'Cancel subscription' }).click()
  await dialog.getByRole('button', { name: 'Cancel subscription' }).click()
  await expect(page.getByText(/^Cancelled\. It can be used until /)).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Plan: Growth' })).toBeVisible()
})

test('a second workspace has no free trial, and is paused until a plan is paid', async ({ page }) => {
  const home = await newAgency(page, 'First One')
  await page.goto('/welcome')
  await page.getByLabel('Agency name').fill('Second One')
  await page.getByRole('button', { name: 'Create workspace' }).click()
  const notice = page.getByRole('status', { name: 'Plan' })
  await expect(notice).toContainText('This workspace is paused.')
  const second = new URL(page.url()).pathname
  await accessible(page, 'paused home')
  await shot(page, 'paused')
  await page.goto(`${second}/clients`)
  await page.getByRole('button', { name: 'Add client' }).first().click()
  await page.getByLabel('Client name').fill('Acme')
  await page.getByRole('dialog').getByRole('button', { name: 'Add client' }).click()
  await expect(page.getByRole('dialog').getByText(/paused/)).toBeVisible()
  await page.getByRole('dialog').getByRole('button', { name: 'Close' }).click()
  await notice.getByRole('link', { name: 'Choose a plan' }).click()
  await page.getByRole('button', { name: 'Choose Creator' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Address').fill('12 MG Road\nBengaluru 560001')
  await dialog.getByLabel('State').selectOption({ label: 'Karnataka' })
  await dialog.getByRole('button', { name: 'Continue' }).click()
  await expect(dialog.getByText('You pay ₹999 now.')).toBeVisible()
  await dialog.getByRole('button', { name: 'Go on to the payment' }).click()
  await pay(page)
  await expect(page.getByRole('heading', { name: 'Plan: Creator' })).toBeVisible()
  await expect(notice).toHaveCount(0)
  await addClient(page, second, 'Acme')
  await page.goto(home) // the first workspace still has its own trial
  await expect(notice).toHaveCount(0)
})
