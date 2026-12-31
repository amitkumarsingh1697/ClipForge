import { accessible, expect, linkFor, newAgency, onPhone, PASSWORD, register, shot, test } from './app'
import { PORT } from '../playwright.config'

test('a new agency is set up without help, and an invited editor joins it', async ({ page, newPerson }) => {
  await page.goto('/')
  await page.getByRole('link', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/sign-in$/)
  await accessible(page, 'sign-in')
  await shot(page, 'sign-in')
  await page.getByRole('link', { name: 'Create an account' }).click()
  await accessible(page, 'register')
  const home = await newAgency(page)
  await accessible(page, 'home')
  await shot(page, 'home')

  await page.getByRole('link', { name: /Invite your team/ }).click()
  await page.getByRole('button', { name: 'Invite' }).click()
  await expect(page.getByLabel('Role')).toHaveValue(/.+/)
  await accessible(page, 'invite')
  await shot(page, 'invite')
  const editor = `editor.${Date.now()}@example.com`
  await page.getByLabel('Email').fill(editor)
  await page.getByRole('button', { name: 'Send invitation' }).click()
  await expect(page.getByText(`Invitation sent to ${editor}.`)).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Open invitations' })).toBeVisible()

  // The editor has no account yet. The invitation survives registering and confirming
  const other = await newPerson()
  await other.goto(await linkFor(editor, /Invitation to Bright Reels/))
  expect(other.url()).toContain('/invitation')
  await other.getByRole('link', { name: 'Create an account' }).click()
  await register(other, 'Ravi Menon', editor)
  await other.getByRole('button', { name: 'Accept the invitation' }).click()
  await expect(other.getByRole('heading', { name: 'Hello, Ravi Menon' })).toBeVisible()
  const main = other.getByRole('navigation', { name: 'Main' }).first()
  await expect(main.getByRole('link', { name: 'Dashboard' })).toBeVisible()
  await expect(main.getByRole('link', { name: 'Settings' })).toHaveCount(0)
  await expect(main.getByRole('link', { name: 'Team' })).toHaveCount(0)

  await page.reload()
  await expect(page.getByText('Ravi Menon')).toBeVisible()
  await accessible(page, 'team')
  await shot(page, 'team')

  // Suspending takes effect at once
  await page.getByRole('button', { name: 'Actions for Ravi Menon' }).click()
  await page.getByRole('menuitem', { name: 'Suspend' }).click()
  await expect(page.getByText('Suspended')).toBeVisible()
  await other.goto(home)
  await expect(other.getByRole('alert')).toContainText('does not exist, or you are not in it')
})

test('settings, roles and the activity log', async ({ page }) => {
  const home = await newAgency(page)
  await page.goto(`${home}/settings`)
  await page.getByLabel('Agency name').fill('Brighter Reels')
  await page.getByLabel(/Keep uploaded videos/).fill('30')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByText('Saved.')).toBeVisible()
  await expect(page.getByRole('button', { name: /^Workspace: Brighter Reels/ }).first()).toBeVisible()
  await accessible(page, 'general settings')

  for (const [tab, seen] of [['AI', 'Who writes'], ['Usage', 'Plan: Free trial'], ['Billing', 'Agency Starter'], ['Activity log', 'changed the workspace settings']]) {
    await page.getByRole('navigation', { name: 'Settings' }).getByRole('link', { name: tab }).click()
    await expect(page.getByText(seen!).first()).toBeVisible()
    await accessible(page, tab!)
    await shot(page, `settings-${tab!.split(' ')[0]!.toLowerCase()}`)
  }

  await page.goto(`${home}/team/roles`)
  await page.getByRole('button', { name: 'New role' }).click()
  await page.getByLabel('Name').fill('Night shift')
  await page.getByLabel('Edit clips').check()
  await accessible(page, 'new role')
  await shot(page, 'new-role')
  await page.getByRole('button', { name: 'Create role' }).click()
  await expect(page.getByText('Night shift')).toBeVisible()
})

test('AI: a backup model, a monthly limit and the log', async ({ page }) => {
  const home = await newAgency(page)
  const answer = (path: string, body: unknown) => page.route(`**/api/v1/orgs/*/ai/${path}`, (r) => (r.request().method() === 'GET' ? r.fulfill({ json: body }) : r.fallback()))
  const key = { hint: '1234', created_at: '2026-12-01T10:00:00Z' }
  // No real provider is asked here: its answers are made up, and the limit is saved for real
  await answer('providers', { items: [{ id: 'ollama', label: 'Ollama (local)', local: true, key_url: '', key: null }, { id: 'claude', label: 'Claude (Anthropic API)', local: false, key_url: 'https://example.com', key }, { id: 'gemini', label: 'Gemini', local: false, key_url: 'https://example.com', key }] })
  await answer('providers/*/models', { items: ['model-a', 'model-b'] })
  await answer('usage', { month_start: '2026-12-01T00:00:00Z', monthly_tokens: 500000, tokens: 420000, requests: 140, failed: 2, cost_micros: 1240000, unpriced: 3 })
  const run = { client_id: null, purpose: 'texts', prompt_version: 'abcd1234', provider: 'claude', model: 'model-a', outcome: 'ok', input_tokens: 2100, output_tokens: 900, cost_micros: 660, ms: 4200, created_at: '2026-12-20T10:00:00Z' }
  await answer('runs?*', { items: [{ ...run, id: 3 }, { ...run, id: 2, provider: 'gemini', purpose: 'ranking', cost_micros: null }, { ...run, id: 1, outcome: 'rate_limited', input_tokens: null, output_tokens: null, cost_micros: null }], next_cursor: null })

  await page.goto(`${home}/settings/ai`)
  await expect(page.getByText('140 requests since')).toContainText('2 without a usable answer. About $1.24 at list prices. 3 requests are not in the cost')
  await expect(page.getByText('almost used up')).toBeVisible()
  await expect(page.getByText('Too busy')).toBeVisible()
  await expect(page.getByRole('listitem').filter({ hasText: 'Ollama (local)' })).toContainText('No key needed')
  await page.getByLabel('Provider', { exact: true }).selectOption('ollama')
  await expect(page.getByLabel('Model', { exact: true })).toBeVisible()
  await page.getByLabel('Provider', { exact: true }).selectOption('claude')
  const save = page.getByRole('button', { name: 'Save', exact: true })
  await expect(save).toBeDisabled() // no model yet
  await page.getByLabel('Model', { exact: true }).selectOption('model-a')
  await page.getByLabel('Backup', { exact: true }).selectOption('claude')
  await expect(page.getByLabel('Backup model').getByRole('option')).toHaveText(['Choose a model', 'model-b'])
  await page.getByLabel('Backup', { exact: true }).selectOption('gemini')
  await page.getByLabel('Backup model').selectOption('model-b')
  await accessible(page, 'ai settings')
  await shot(page, 'settings-ai-used')
  await onPhone(page, 'settings-ai-used')

  await page.getByLabel('Provider', { exact: true }).selectOption('')
  await page.getByLabel(/Monthly limit in tokens/).fill('500000')
  await save.click()
  await expect(page.getByText('Saved. New videos use it.')).toBeVisible()
  await page.reload()
  await expect(page.getByLabel(/Monthly limit in tokens/)).toHaveValue('500000')
})

test('forgotten password, and an ended session comes back to the same page', async ({ page, context }) => {
  const home = await newAgency(page)
  await page.goto('/account')
  const email = (await page.getByText(/Asha Rao, /).textContent())!.replace('Asha Rao, ', '')
  await accessible(page, 'account')
  await page.goto(`${home}/settings/usage`)
  await expect(page.getByText('Plan: Free trial')).toBeVisible()
  await context.clearCookies()
  await page.getByRole('link', { name: 'Activity log' }).click()
  await expect(page).toHaveURL(/\/sign-in\?next=/)
  await page.getByRole('link', { name: 'Forgot password?' }).click()
  await expect(page.getByRole('heading', { name: 'Forgot your password?' })).toBeVisible()
  await page.getByLabel('Email').fill(email)
  await page.getByRole('button', { name: 'Send the link' }).click()
  await page.goto(await linkFor(email, /Choose a new/))
  await page.getByLabel('New password').fill('short')
  await page.getByRole('button', { name: 'Save password' }).click()
  await expect(page.getByRole('heading', { name: 'Choose a new password' })).toBeVisible()
  await page.getByLabel('New password').fill('aaaaaaaaaaaaaa')
  await page.getByRole('button', { name: 'Save password' }).click()
  await expect(page.getByText('This password is too easy to guess.')).toBeVisible()
  await page.getByLabel('New password').fill(`${PASSWORD} two`)
  await page.getByRole('button', { name: 'Save password' }).click()
  await page.getByRole('link', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()

  await page.goto(`/sign-in?next=${encodeURIComponent(`${home}/team`)}`)
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('alert')).toHaveText('The email or password is not right.')
  await page.getByLabel('Password').fill(`${PASSWORD} two`)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(new RegExp(`${home}/team$`))
})

test('a link cannot send someone to another site after signing in', async ({ page }) => {
  await newAgency(page)
  for (const bad of ['//evil.example', '/\\evil.example', 'https://evil.example', 'javascript:alert(1)']) {
    await page.goto(`/sign-in?next=${encodeURIComponent(bad)}`)
    await expect(page.getByRole('heading', { name: 'Hello, Asha Rao' })).toBeVisible()
    expect(new URL(page.url()).host).toBe(`localhost:${PORT}`)
  }
})

test('works on a phone, and with the keyboard alone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const home = await newAgency(page)
  await accessible(page, 'home on a phone')
  await shot(page, 'phone-home')
  await page.getByRole('navigation', { name: 'Main' }).getByRole('button', { name: 'More' }).click()
  await page.getByRole('menuitem', { name: 'Team' }).click()
  await expect(page.getByRole('heading', { name: 'Team', level: 1 })).toBeVisible()
  await accessible(page, 'team on a phone')
  await shot(page, 'phone-team')

  await page.setViewportSize({ width: 1280, height: 800 })
  await page.goto(`${home}/team`)
  const invite = page.getByRole('button', { name: 'Invite' })
  await invite.focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('dialog', { name: 'Invite someone' })).toBeVisible()
  for (let i = 0; i < 12; i++) await page.keyboard.press('Tab')
  expect(await page.evaluate(() => !!document.activeElement?.closest('dialog') || document.activeElement === document.body)).toBe(true)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(invite).toBeFocused()
})

test('the moving picture on sign-in plays, and stays away where it would bother', async ({ page, newPerson }) => {
  await page.goto('/sign-in')
  const scene = page.getByTestId('scene')
  if (await page.evaluate(() => !!document.createElement('canvas').getContext('webgl2'))) {
    await expect(scene.locator('canvas')).toBeVisible()
    await expect(scene).toHaveAttribute('data-scene', 'still', { timeout: 30_000 }) // it ends, and draws no more
  } else await expect(scene).toBeAttached() // Firefox on a computer without a graphics card: the still picture stays
  await accessible(page, 'sign-in with the scene')
  await shot(page, 'scene')

  const calm = await newPerson()
  const loaded: string[] = []
  calm.on('request', (r) => loaded.push(r.url()))
  await calm.emulateMedia({ reducedMotion: 'reduce' })
  await calm.setViewportSize({ width: 1440, height: 900 })
  await calm.goto('/sign-in')
  await expect(calm.getByRole('heading', { name: 'Sign in' })).toBeVisible()
  await calm.waitForTimeout(1000)
  expect(loaded.filter((u) => u.includes('film'))).toEqual([])
  await expect(calm.locator('canvas')).toHaveCount(0)
})
