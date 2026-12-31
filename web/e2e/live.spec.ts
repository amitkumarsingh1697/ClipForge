import { readFileSync } from 'node:fs'
import type { Schemas } from '../src/api/client'
import { PORT } from '../playwright.config'
import { accessible, expect, newAgency, onPhone, shot, test } from './app'
import { addBrand, addClient, main, video } from './steps'

test('a live stream is watched, and a moment of it becomes a clip', async ({ page }) => {
  test.setTimeout(120_000)
  const home = await newAgency(page, 'On Air')
  await addClient(page, home, 'Acme')
  await addBrand(page, 'Acme')
  await main(page).getByRole('link', { name: 'Content Studio' }).click()
  await page.getByRole('button', { name: 'New project' }).first().click()
  await page.getByLabel('Project name').fill('Launch night')
  await page.getByRole('button', { name: 'Create project' }).click()

  await page.getByRole('button', { name: 'From a link' }).click()
  const dialog = page.getByRole('dialog', { name: 'Add a video from a link' })
  await dialog.getByLabel('Link', { exact: true }).fill(`http://localhost:${PORT}/inside.m3u8`)
  await dialog.getByLabel('It is live now').check()
  await dialog.getByLabel('Write down what is said').check()
  await dialog.getByLabel(/^Words to listen for/).fill('Launch, price')
  await accessible(page, 'start a live stream')
  await shot(page, 'live-start')
  await dialog.getByRole('button', { name: 'Start watching' }).click()

  // The worker refuses an address of our own network, and the page says that watching has stopped
  await expect(page).toHaveURL(/\/live\/[\w-]+$/)
  await expect(page.getByRole('heading', { name: 'Live stream', level: 1 })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Go on watching' })).toBeVisible({ timeout: 60_000 })
  await expect(page.getByText('Stopped by a problem')).toBeVisible()
  await expect(page.getByRole('alert')).toBeVisible()

  // There is no public stream to test with, so from here on the answers are made up
  const at = new URL(page.url()).pathname.split('/').at(-1)!
  const answer = `**/api/v1/orgs/*/live/${at}`
  const now = (await (await page.request.get((await page.evaluate((id) => performance.getEntriesByType('resource').map((r) => r.name).findLast((n) => n.endsWith(`/live/${id}`)), at))!)).json()) as Schemas['LiveOut']
  const film = `http://localhost:${PORT + 1}/clipforge-dev/moment.mp4`
  expect((await page.request.put(film, { data: readFileSync(video('moment.mp4')), headers: { 'Content-Type': 'video/mp4', 'x-amz-acl': 'public-read' } })).ok()).toBe(true)
  const moment: Schemas['MomentOut'] = {
    id: crypto.randomUUID(), title: 'Moment 1', state: 'waiting', reason: 'chat 4.2x faster + audio 1.8x', said: 'and this is the new price', at_s: 1210, length_s: 60, start_s: 12, end_s: 42, video_url: film, clips: [],
  }
  const live: Schemas['LiveOut'] = {
    ...now, live_transcript: true, silent_s: 1,
    source: { ...now.source, title: 'Launch night live', status: 'processing', error: null, job: { ...now.source.job!, status: 'running' } },
    state: {
      state: 'watching', watched_s: 1800, missed_s: 12, buffer: { held_s: 290, keep_s: 300, last_piece_s: 4 },
      chat: { name: 'Twitch chat', error: null, messages: 900, per_min: 120, normal_per_min: 40 }, gaps: [{ at: 1400, s: 12 }],
      levels: Array.from({ length: 600 }, (_, i) => [1200 + i, 0.05 + Math.abs(Math.sin(i / 9)) * 0.2]),
      events: [{ at: 0, kind: 'start', text: 'Watching began' }, { at: 1210, kind: 'moment', text: moment.reason }, { at: 1400, kind: 'lost', text: 'The connection to the stream was lost' }, { at: 1412, kind: 'back', text: 'Connected again. 12 seconds were missed' }],
      lines: [{ at: 1212, text: 'and this is the new price' }], transcript: { left_out: 0, error: null },
    },
    moments: [moment],
  }
  await page.route(answer, (r) => r.fulfill({ json: live }))
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Launch night live', level: 1 })).toBeVisible()
  await expect(page.getByText('120 a minute, usually 40')).toBeVisible()
  await expect(page.getByText('1 moment waits for you.')).toBeVisible()
  const player = page.getByLabel('Moment 1 at 20:10')
  await expect.poll(() => player.evaluate((v: HTMLVideoElement) => v.readyState)).toBeGreaterThan(0)
  await accessible(page, 'live stream')
  await onPhone(page, 'live stream')
  await shot(page, 'live')

  await page.route(`${answer}/mark`, (r) => r.fulfill({ status: 202, json: null }))
  await page.getByRole('button', { name: 'Clip this now' }).click()
  await expect(page.getByText('Marked. It appears below in a few seconds.')).toBeVisible()

  // Start and end are taken from the player
  await player.evaluate((v: HTMLVideoElement) => new Promise((done) => {
    v.addEventListener('seeked', done, { once: true })
    v.currentTime = 20
  }))
  await page.getByRole('button', { name: 'Start (s): Here, where the video is now' }).click()
  await expect(page.getByLabel('Start (s)', { exact: true })).toHaveValue('20.0')
  let sent: unknown
  await page.route(`**/moments/${moment.id}/clips`, (r) => {
    sent = r.request().postDataJSON()
    moment.state = 'made'
    moment.clips = [{ id: crypto.randomUUID(), title: 'Launch night live #1', format: 'vertical', start_s: 20, end_s: 42, render_status: 'rendering' }]
    return r.fulfill({ status: 202, json: null })
  })
  await page.getByRole('button', { name: 'Make the clip' }).click()
  await expect(page.getByText('Being made', { exact: true })).toBeVisible()
  expect(sent).toEqual({ start_s: 20, end_s: 42 })
  await expect(page.getByRole('button', { name: 'Drop' })).toHaveCount(0)

  // The project's list leads back to it
  await page.unrouteAll()
  await page.getByRole('link', { name: 'Back to the project' }).click()
  await page.getByRole('link', { name: 'Moments' }).click()
  await expect(page.getByRole('heading', { name: 'Live stream', level: 1 })).toBeVisible()
})
