import { accessible, expect, newAgency, onPhone, shot, test } from './app'
import { addBrand, addClient, connect, projectWithClip } from './steps'

test('an approved clip is planned, moved, and posted', async ({ page, request }) => {
  test.setTimeout(300_000)
  const home = await newAgency(page, 'On Time')
  await addClient(page, home, 'Acme')
  await addBrand(page, 'Acme')
  await page.goto(`${home}/clients`)
  await page.getByRole('main').getByRole('link', { name: 'Acme' }).first().click()
  const tabs = page.getByRole('navigation', { name: 'Acme' })
  await tabs.getByRole('link', { name: 'Settings' }).click()
  await page.getByLabel('The client', { exact: true }).uncheck()
  await page.locator('section').filter({ has: page.getByRole('heading', { name: 'Who approves a clip' }) }).getByRole('button', { name: 'Save who approves' }).click()
  await expect(page.getByText('Saved.')).toBeVisible()
  await tabs.getByRole('link', { name: 'Accounts' }).click()
  const login = `cal${Date.now()}`
  for (const [button, name] of [['YouTube', `${login} TV`], ['TikTok', `${login} on TikTok`]] as const) await connect(page, button, login, [name])

  await projectWithClip(page, 'Acme', 'Podcast')
  await page.getByRole('listitem').filter({ hasText: 'Ready' }).getByRole('link').click()
  const clip = page.getByRole('dialog')
  await expect(clip.getByRole('link', { name: 'Review and comments' })).toBeVisible()
  await expect(clip.getByRole('button', { name: 'Schedule' })).toHaveCount(0) // not approved yet
  await clip.getByRole('link', { name: 'Review and comments' }).click()
  await page.getByRole('button', { name: 'Send for review' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Send' }).click()
  await page.getByRole('button', { name: 'Approve' }).click()
  await expect(page.getByText('Approved', { exact: true }).first()).toBeVisible()

  // The first of next month, so that every day of the test has room to move it
  await page.goto(`${home}/calendar`)
  await page.getByRole('button', { name: 'Later' }).click()
  const days = page.getByRole('main').getByRole('list').filter({ has: page.locator('li[aria-label]') })
  const waiting = page.getByRole('region', { name: 'Approved, not scheduled' }).or(page.locator('section').filter({ has: page.getByRole('heading', { name: 'Approved, not scheduled' }) })).first()
  const day = (n: number) => days.locator(`li[aria-label*=" ${n} "]`).nth(n > 20 ? -1 : 0)
  await waiting.getByRole('listitem').getByRole('button').dragTo(day(12))
  const form = page.getByRole('dialog')
  await expect(form.getByLabel('Day')).toHaveValue(/-12$/)
  await form.getByLabel(`${login} TV`).check()
  await form.getByLabel(`${login} on TikTok`).check()
  await form.getByLabel('Time').fill('09:30')
  await accessible(page, 'schedule')
  await shot(page, 'schedule')
  await form.getByRole('button', { name: 'Schedule' }).click()
  await expect(form.getByLabel('Who can see it on TikTok')).toBeFocused() // nothing is chosen for them
  await form.getByLabel('Who can see it on TikTok').selectOption({ label: 'Everyone' })
  await form.getByRole('button', { name: 'Schedule' }).click()
  await expect(day(12).getByRole('button')).toHaveCount(2)
  await expect(waiting.getByText('Nothing is waiting.')).toBeVisible()

  // Dragged to another day, and back with Undo
  const youtube = (n: number) => day(n).getByRole('button', { name: 'YouTube' })
  await youtube(12).dragTo(day(14))
  await expect(youtube(14)).toBeVisible()
  await page.getByRole('button', { name: 'Undo' }).click()
  await expect(youtube(12)).toBeVisible()
  await accessible(page, 'calendar')
  await shot(page, 'calendar')

  // The keyboard's way
  await youtube(12).press('Enter')
  const post = page.getByRole('dialog')
  await post.getByLabel('Day').fill(await post.getByLabel('Day').inputValue().then((d) => d.replace(/12$/, '13')))
  await accessible(page, 'post')
  await post.getByRole('button', { name: 'Change the time' }).click()
  await expect(youtube(13)).toBeVisible()
  await youtube(13).click()
  await post.getByRole('button', { name: 'Cancel this post' }).click()
  await post.getByRole('button', { name: 'Yes, cancel this post' }).click()
  await expect(youtube(13)).toHaveCount(0)
  await page.getByRole('button', { name: 'Week' }).click()
  await page.getByRole('button', { name: 'List' }).click()
  await onPhone(page, 'calendar list')

  // Now, for real: the courier posts it on the stand-in for YouTube
  await day(12).or(page.getByRole('main')).first().getByRole('button', { name: /TikTok/ }).first().click()
  await post.getByRole('link', { name: 'Open the clip' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Schedule on more accounts' }).click()
  await page.getByRole('dialog').last().getByLabel(`${login} TV`).check()
  await page.getByRole('dialog').last().getByRole('button', { name: 'Now', exact: true }).click()
  await page.getByRole('dialog').last().getByRole('button', { name: 'Post now' }).click()
  await expect(page.getByRole('region', { name: 'Posts' }).getByText('Posted')).toBeVisible({ timeout: 30_000 })
  await shot(page, 'clip-posts')
  const there = await (await request.get(`http://localhost:${Number(new URL(page.url()).port) + 2}/control/posts`)).json() as { login: string; platform: string }[]
  expect(there.filter((p) => p.login === login).map((p) => p.platform)).toEqual(['youtube'])
})
