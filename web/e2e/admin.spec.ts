import { execFileSync } from 'node:child_process'
import { createHmac } from 'node:crypto'
import { existsSync } from 'node:fs'
import { OUTBOX } from '../playwright.config'
import { accessible, expect, newAgency, onPhone, shot, test } from './app'

/** What an authenticator app does with the secret. */
function codeFor(secret: string): string {
  const bits = [...secret].map((c) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'.indexOf(c).toString(2).padStart(5, '0')).join('')
  const key = Buffer.from(bits.match(/.{8}/g)!.map((b) => parseInt(b, 2)))
  const step = Buffer.alloc(8)
  step.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000)))
  const digest = createHmac('sha1', key).update(step).digest()
  return String((digest.readUInt32BE(digest[19]! & 15) & 0x7fffffff) % 1_000_000).padStart(6, '0')
}

test('the person who runs ClipForge sees how it runs, and can stop things', async ({ page }) => {
  await newAgency(page, 'Admin Agency')
  const { user } = await (await page.request.get('/api/v1/me')).json()
  await page.goto('/admin')
  await expect(page.getByText("This address doesn't exist.")).toBeVisible()

  const python = process.env.PYTHON ?? (existsSync('../.venv/bin/python') ? '../.venv/bin/python' : 'python3')
  const said = execFileSync('sh', ['-c', '. "$1/admin.env" && "$2" ../scripts/make_admin.py "$3"', 'sh', OUTBOX, python, user.email], { encoding: 'utf8' })
  const secret = /^ {2}([A-Z2-7]{32})$/m.exec(said)![1]!
  await page.reload()
  await page.getByLabel('Code from your authenticator app').fill('000000')
  await page.getByRole('button', { name: 'Open' }).click()
  await expect(page.getByRole('alert')).toContainText('This code is not right')
  await accessible(page, 'admin, locked')
  await page.getByLabel('Code from your authenticator app').fill(codeFor(secret))
  await page.getByRole('button', { name: 'Open' }).click()
  await expect(page.getByText('Running', { exact: true })).toHaveCount(2) // a worker and a courier, for real
  await accessible(page, 'admin')
  await shot(page, 'admin')
  await onPhone(page, 'admin')

  const tabs = page.getByRole('navigation', { name: 'Administration' })
  await tabs.getByRole('link', { name: 'Workspaces' }).click()
  await page.getByRole('searchbox').fill('Admin Agency')
  await expect(page.getByRole('row')).toHaveCount(2)
  await expect(page.getByRole('row', { name: /Admin Agency/ })).toContainText('Free trial')
  await accessible(page, 'admin, workspaces')
  await shot(page, 'admin-workspaces')
  for (const name of ['People', 'Payments', 'Jobs']) {
    await tabs.getByRole('link', { name }).click()
    await expect(tabs.getByRole('link', { name })).toHaveAttribute('aria-current', 'page')
    await accessible(page, `admin, ${name}`)
  }
  await tabs.getByRole('link', { name: 'Overview' }).click()
  await page.getByRole('button', { name: 'Turn off: New accounts' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Turn off' }).click()
  await expect(page.getByText(/^Off since/)).toBeVisible()
  await page.getByRole('button', { name: 'Turn on: New accounts' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Turn on' }).click()
  await expect(page.getByText(/^Off since/)).toHaveCount(0)
  await tabs.getByRole('link', { name: 'Log' }).click()
  await expect(page.getByRole('row', { name: /turned off registration/ })).toBeVisible()
})
