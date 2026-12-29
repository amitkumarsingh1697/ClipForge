// The first milestone, step by step: docs/IMPLEMENTATION_ROADMAP.md, "The five-client test (W-10)".
import { execFileSync } from 'node:child_process'
import { writeFileSync } from 'node:fs'
import { join } from 'node:path'
import type { Page } from '@playwright/test'
import { dayOf, timeOf } from '../src/lib/format'
import { accessible, codeFor, expect, linkFor, newAgency, shot, test } from './app'
import { addBrand, addClient, connect, files, hire, logo, loseAnswer, postedAs, postNow, projectWithClip, reached, video } from './steps'

const stamp = Date.now().toString(36)
/** Each with their own look and their own account. The colours are far from each other and from the test video's. */
const LOOKS: { name: string; color: string; hook: string; platform: string; views: Record<string, number | string>; shows: string }[] = [
  { name: 'Bluebird Coffee', color: '1f6f8b', hook: '7a3b12', platform: 'YouTube', views: { viewCount: '1111' }, shows: '1,111' },
  { name: 'Nova Fitness', color: 'e0601f', hook: '14532d', platform: 'YouTube', views: { viewCount: '2222' }, shows: '2,222' },
  { name: 'Saffron Table', color: 'd9a520', hook: '4b1d6b', platform: 'Instagram and Facebook', views: { views: 3333 }, shows: '3,333' },
  { name: 'Harbour Homes', color: '3b8f5a', hook: '8b1e3f', platform: 'Instagram and Facebook', views: { fb_reels_total_plays: 4444 }, shows: '4,444' },
  { name: 'Pixel School', color: '8a5cc7', hook: '0f4c5c', platform: 'TikTok', views: { view_count: 5555 }, shows: '5,555' },
]
const CLIENTS = LOOKS.map((c, i) => {
  const login = `${c.name.split(' ')[0]!.toLowerCase()}${stamp}`
  return { ...c, login, account: [`${login} TV`, `${login} TV`, `@${login}`, `${login} Page`, `${login} on TikTok`][i]!, person: ['Priya Shah', 'Daniel Okafor', 'Leila Haddad', 'Tom Becker', 'Sana Mehta'][i]!, email: `contact${i + 1}.${stamp}@example.com` }
})
type Client = (typeof CLIENTS)[number]
const [bluebird, nova, saffron, , pixel] = CLIENTS as [Client, Client, Client, Client, Client]

const rgb = (hex: string) => [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16))
/** How many points of a frame have this colour, give or take what compression does to it. */
function points(path: string, at: number, hex: string, crop = 'iw:ih:0:0') {
  const raw = execFileSync('ffmpeg', ['-v', 'error', '-ss', String(at), '-i', path, '-frames:v', '1', '-vf', `crop=${crop}`, '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], { maxBuffer: 1 << 26 })
  const want = rgb(hex)
  let n = 0
  for (let i = 0; i < raw.length; i += 3) if (want.every((v, k) => Math.abs(raw[i + k]! - v) <= 14)) n++
  return n
}

test('an agency with five clients, from sign-up to reports', async ({ page: owner, newPerson }) => {
  test.setTimeout(1_200_000)
  let home = '', org = ''
  const ids: Record<string, string> = {} // of the clients
  const clips: Record<string, string> = {}
  const get = async <T,>(who: Page, path: string) => (await (await who.request.get(`/api/v1/orgs/${org}${path}`)).json()) as T
  const status = async (who: Page, path: string, of = org) => (await who.request.get(`/api/v1/orgs/${of}${path}`)).status()
  const review = (who: Page, c: Client) => who.goto(`${home}/clips/${clips[c.name]}/review`)
  const [ravi, meera, rita] = [await newPerson(), await newPerson(), await newPerson()]
  const phones: Record<string, Page> = {}
  const used: string[] = [] // codes

  const sendForReview = async (editor: Page, c: Client) => {
    await review(editor, c)
    await editor.getByRole('button', { name: 'Send for review' }).click()
    await editor.getByRole('dialog').getByRole('button', { name: 'Send' }).click()
    await expect(editor.getByText('In review')).toBeVisible()
  }
  const colleagueApproves = async (c: Client) => {
    await review(rita, c)
    await rita.getByRole('button', { name: 'Approve' }).click()
    await expect(rita).toHaveURL(/\/approvals|clips\/(?!.*undefined)/)
    await expect.poll(async () => (await get<{ review_status: string }>(owner, `/clips/${clips[c.name]}`)).review_status).toBe('internal_approved')
  }
  const sendToClient = async (c: Client) => {
    await review(owner, c)
    await owner.getByRole('button', { name: 'Send to the client' }).click()
    const dialog = owner.getByRole('dialog')
    await dialog.getByLabel('Name').fill(c.person)
    await dialog.getByLabel('Email').fill(c.email)
    await dialog.getByRole('button', { name: 'Send', exact: true }).click()
    const url = await dialog.getByLabel('The link', { exact: true }).inputValue()
    await dialog.getByRole('button', { name: 'Done' }).click()
    phones[c.name] ??= await newPerson()
    const phone = phones[c.name]!
    await phone.setViewportSize({ width: 390, height: 844 })
    await phone.goto('about:blank')
    await phone.goto(url)
    await expect(phone.getByRole('heading', { name: `Hello ${c.person}` })).toBeVisible()
    await expect(phone.getByRole('main').getByRole('region').or(phone.locator('video'))).not.toHaveCount(0)
    return phone
  }
  /** Before the first answer to each link, a code from their mailbox. */
  const confirm = async (phone: Page, c: Client) => {
    const who = phone.getByRole('dialog', { name: 'Is it you?' })
    await who.getByRole('button', { name: 'Send me the code' }).click()
    let code = ''
    await expect(async () => expect(used).not.toContain((code = await codeFor(c.email)))).toPass({ timeout: 10_000 }) // not the last link's
    used.push(code)
    await who.getByLabel('Code').fill(code)
    await who.getByRole('button', { name: 'Confirm' }).click()
    await expect(who).toBeHidden()
  }
  const clientApproves = async (c: Client) => {
    const phone = await sendToClient(c)
    if (c === nova) await shot(phone, 'five-client-phone')
    await phone.getByRole('button', { name: 'Approve' }).click()
    await confirm(phone, c)
    await expect(phone.getByText('Nothing is waiting for you.')).toBeVisible()
  }
  const newTitle = async (editor: Page, c: Client, title: string) => {
    await editor.goto(`${home}/clips/${clips[c.name]}/edit`)
    await editor.getByLabel('Title').fill(title)
    await editor.getByRole('button', { name: 'Save new version' }).click()
    await expect(editor.getByRole('dialog', { name: title }).getByText('Ready', { exact: true })).toBeVisible({ timeout: 60_000 })
  }

  await test.step('1. The agency registers and confirms the email', async () => {
    home = await newAgency(owner, 'Northwind Media')
    const mine = (await (await owner.request.get('/api/v1/orgs')).json()) as { items: { id: string }[] }
    org = mine.items[0]!.id
    await owner.goto(`${home}/settings`)
    await owner.getByLabel('Logo file').setInputFiles(logo('2b2d42'))
    await expect(owner.getByRole('img', { name: 'Logo of Northwind Media' })).toBeVisible()
  })

  await test.step('2. Five clients, each with their own brand kit and account', async () => {
    for (const c of CLIENTS) {
      await addClient(owner, home, c.name)
      ids[c.name] = owner.url().match(/clients\/([\da-f-]{36})/)![1]!
      await owner.goto(`${home}/clients/${ids[c.name]}/brands`)
      await addBrand(owner, c.name)
      await owner.getByLabel('Logo file').setInputFiles(logo(c.color))
      await expect(owner.getByRole('img', { name: `Logo of ${c.name}` }).first()).toBeVisible()
      await owner.getByLabel(/^Highlight/).fill(`#${c.color}`)
      await owner.getByLabel(/^Hook background/).fill(`#${c.hook}`)
      await owner.getByLabel('Captions').selectOption({ index: 1 + CLIENTS.indexOf(c) % 3 })
      await owner.getByRole('button', { name: 'Save brand' }).click()
      await expect(owner.getByText('Save your changes to see them here.')).toBeHidden()
      await owner.goto(`${home}/clients/${ids[c.name]}/accounts`)
      await connect(owner, c.platform, c.login, [c.account])
    }
    await owner.goto(`${home}/clients`)
    await expect(owner.getByRole('main').getByRole('link', { name: 'Pixel School' }).first()).toBeVisible()
    await accessible(owner, 'five clients')
    await shot(owner, 'five-clients')
  })

  await test.step('3. Two editors with their own clients, and a reviewer', async () => {
    await hire(owner, home, ravi, 'Ravi Menon', 'Editor', CLIENTS.slice(0, 3).map((c) => c.name))
    await hire(owner, home, meera, 'Meera Iyer', 'Editor', CLIENTS.slice(2).map((c) => c.name))
    await hire(owner, home, rita, 'Rita Rao', 'Reviewer', CLIENTS.map((c) => c.name))
    await owner.goto(`${home}/team`)
    await expect(owner.getByText('Rita Rao')).toBeVisible()
    await shot(owner, 'five-team')
  })

  await test.step('4. Each editor uploads, and sees only their own clients', async () => {
    const film = (c: Client) => video(`${c.name}.mp4`, `gradients=s=1280x720:r=30:d=60:c0=0x202028:c1=0xc8c8d4:speed=0.02:seed=${CLIENTS.indexOf(c)}`)
    const upload = async (editor: Page, all: Client[]) => {
      for (const c of all) await projectWithClip(editor, c.name, `${c.name} launch`, film(c))
    }
    await Promise.all([upload(ravi, CLIENTS.slice(0, 2)), upload(meera, CLIENTS.slice(2))])
    for (const c of CLIENTS) {
      const { items } = await get<{ items: { id: string }[] }>(owner, `/clips?client_id=${ids[c.name]}`)
      expect(items, c.name).toHaveLength(1)
      clips[c.name] = items[0]!.id
    }
    await ravi.goto(`${home}/clients`)
    await expect(ravi.getByRole('main').getByRole('link', { name: 'Saffron Table' }).first()).toBeVisible()
    await expect(ravi.getByText('Pixel School')).toHaveCount(0)
    await ravi.goto(`${home}/clients/${ids[pixel.name]}`)
    await expect(ravi.getByRole('alert')).toBeVisible()
    for (const path of [`/clients/${ids[pixel.name]}`, `/clips/${clips[pixel.name]}`, `/clips/${clips[pixel.name]}/media`]) {
      expect(await status(ravi, path), path).toBe(404)
      expect(await status(meera, path), path).toBe(200)
    }
    expect(JSON.stringify(await get(ravi, '/clips'))).not.toContain(clips[pixel.name])
  })

  await test.step('5. Every clip has the look of its own client, seen in its frames', async () => {
    for (const c of CLIENTS) {
      const { video_url } = await get<{ video_url: string }>(owner, `/clips/${clips[c.name]}/media`)
      const path = join(files, `${c.login}.mp4`)
      writeFileSync(path, await (await owner.request.get(video_url)).body())
      const logos = CLIENTS.map((x) => points(path, 8, x.color, 'iw/3:ih/6:0:0'))
      const hooks = CLIENTS.map((x) => points(path, 1, x.hook))
      for (const seen of [logos, hooks]) {
        const own = seen[CLIENTS.indexOf(c)]!
        expect(own, `${c.name}: ${logos} | ${hooks}`).toBeGreaterThan(2000)
        expect(Math.max(...seen.filter((n) => n !== own), 0), `${c.name}: ${logos} | ${hooks}`).toBeLessThan(own / 10)
      }
    }
    await owner.goto(`${home}/library`)
    await expect(owner.getByRole('main').getByRole('listitem')).toHaveCount(5)
    await shot(owner, 'five-library')
  })

  await test.step('6. The reviewer sends one back, and the editor makes a new version', async () => {
    for (const c of CLIENTS) await sendForReview(CLIENTS.indexOf(c) < 3 ? ravi : meera, c)
    await review(rita, nova)
    await rita.getByRole('button', { name: 'Request changes' }).click()
    await rita.getByLabel('What should change?').fill('The title says nothing about the offer')
    await rita.getByRole('dialog').getByRole('button', { name: 'Request changes' }).click()
    await expect(rita.getByRole('dialog')).toBeHidden()
    await review(ravi, nova)
    await expect(ravi.getByText('The title says nothing about the offer')).toBeVisible()
    await newTitle(ravi, nova, 'Your first week is free')
    await sendForReview(ravi, nova)
    for (const c of CLIENTS) await colleagueApproves(c)
  })

  await test.step('7. Each client answers on a phone, through their own link', async () => {
    for (const c of CLIENTS.filter((x) => x !== saffron)) await clientApproves(c)
    const phone = await sendToClient(saffron)
    for (const other of CLIENTS) if (other !== saffron) await expect(phone.getByText(other.name)).toHaveCount(0)
    await phone.getByRole('button', { name: 'Request changes' }).click()
    await confirm(phone, saffron)
    await phone.getByLabel('What should change?').fill('Please name the dish')
    await phone.getByRole('dialog').getByRole('button', { name: 'Send' }).click()
    await expect(phone.getByText('Nothing is waiting for you.')).toBeVisible()
    await newTitle(meera, saffron, 'Saffron risotto in ten minutes')
    await sendForReview(meera, saffron)
    await colleagueApproves(saffron)
    await clientApproves(saffron)
  })

  let due = 0
  await test.step('8. An edit after the approval cancels it, and what was scheduled stays home', async () => {
    await owner.goto(`${home}/library?client=${ids[bluebird.name]}`)
    await owner.getByRole('main').getByRole('listitem').getByRole('link').first().click()
    await owner.getByRole('dialog').getByRole('button', { name: 'Schedule' }).click()
    const form = owner.getByRole('dialog').last()
    await form.getByLabel(bluebird.account).check()
    const zone = (await form.locator('input[type=time]').evaluate((x) => document.getElementById(`${x.id}-hint`)?.textContent))!
    due = Math.ceil(Date.now() / 60_000 + 1) * 60_000
    const at = new Date(due).toISOString()
    await form.getByLabel('Day').fill(dayOf(at, zone))
    await form.getByLabel('Time').fill(timeOf(at, zone))
    await form.getByRole('button', { name: 'Schedule' }).click()
    await expect(owner.getByRole('region', { name: 'Posts' }).getByText('Scheduled', { exact: true })).toBeVisible()
    await newTitle(ravi, bluebird, 'How we roast')
    expect(Date.now(), 'the edit came before the time of the post').toBeLessThan(due)
    await owner.reload()
    await expect(owner.getByRole('region', { name: 'Posts' }).getByText('Will not be posted')).toBeVisible()
    await shot(owner, 'five-cancelled')
  })

  await test.step('9. Approved clips go to each own account, and a failure posts nothing twice', async () => {
    await loseAnswer(owner, 'youtube.publish') // YouTube takes the video, but its answer never arrives
    for (const c of CLIENTS.slice(1)) await postNow(owner, [c.account], `${home}/library?client=${ids[c.name]}`)
    await expect.poll(() => Date.now(), { timeout: 150_000 }).toBeGreaterThan(due + 15_000)
    expect(await postedAs(owner, bluebird.login), 'not approved, so not posted').toEqual([])
    // Approved again, it goes out
    await sendForReview(ravi, bluebird)
    await colleagueApproves(bluebird)
    await clientApproves(bluebird)
    await owner.goto(`${home}/library?client=${ids[bluebird.name]}`)
    await owner.getByRole('main').getByRole('listitem').getByRole('link').first().click()
    const posts = owner.getByRole('region', { name: 'Posts' })
    await posts.getByRole('button', { name: /Not posted/ }).click()
    await owner.getByRole('button', { name: 'Try again now' }).click()
    await expect(posts.getByText('Posted', { exact: true })).toBeVisible({ timeout: 90_000 })
    for (const c of CLIENTS) {
      const there = await postedAs(owner, c.login)
      expect(there, c.name).toHaveLength(1)
      await reached(owner, there[0]!.id, c.views)
    }
    await owner.goto(`${home}/calendar`)
    await expect(owner.getByRole('main').getByRole('button', { name: /Posted/ }).first()).toBeVisible()
    await shot(owner, 'five-calendar')
  })

  await test.step('10. Five reports, each with its own look and only its own numbers', async () => {
    const today = Date.now()
    const day = (n: number) => new Date(today - n * 86_400_000).toISOString().slice(0, 10)
    for (const c of CLIENTS) {
      await owner.goto(`${home}/reports`)
      await owner.getByRole('button', { name: 'New report' }).first().click()
      const make = owner.getByRole('dialog')
      await make.getByRole('combobox', { name: 'Client' }).selectOption({ label: c.name })
      await make.getByLabel('Time').selectOption({ label: 'Other days' })
      await make.getByLabel('From').fill(day(3))
      await make.getByLabel('To', { exact: true }).fill(day(0))
      await make.getByLabel('Title').fill(`${c.name}: launch week`)
      await make.getByRole('button', { name: 'Make the report' }).click()
      await owner.getByRole('button', { name: 'Send to the client' }).click({ timeout: 60_000 })
      const send = owner.getByRole('dialog')
      await send.getByLabel('Name').fill(c.person)
      await send.getByLabel('Email').fill(c.email)
      await send.getByRole('button', { name: 'Send', exact: true }).click()
      await send.getByRole('button', { name: 'Done' }).click()

      const phone = phones[c.name]!
      await phone.goto(await linkFor(c.email, /launch week/))
      await expect(phone.getByRole('heading', { name: `${c.name}: launch week` })).toBeVisible()
      await expect(phone.getByRole('img', { name: `Logo of ${c.name}` })).toBeVisible()
      await expect(phone.locator(`[style*="rgb(${rgb(c.color).join(', ')})"]`)).toHaveCount(1)
      await expect(phone.getByText(c.shows).first()).toBeVisible()
      for (const other of CLIENTS) {
        if (other === c) continue
        await expect(phone.getByText(other.shows)).toHaveCount(0)
        await expect(phone.getByText(other.name)).toHaveCount(0)
      }
      if (c === saffron) await shot(phone, 'five-report-phone')
    }
    await owner.goto(`${home}/reports`)
    await expect(owner.getByRole('main').getByRole('listitem')).toHaveCount(5)
    await shot(owner, 'five-reports')
  })

  await test.step('11. A second agency sees none of it', async () => {
    const rival = await newPerson()
    const other = await newAgency(rival, 'Rival Reels')
    for (const place of ['clients', 'library', 'reports', 'campaigns', 'calendar']) {
      await rival.goto(`${other}/${place}`)
      await expect(rival.getByRole('heading', { level: 1 })).toBeVisible()
      for (const c of CLIENTS) await expect(rival.getByText(c.name)).toHaveCount(0)
    }
    await rival.goto(`${home}/clients`)
    await expect(rival.getByText('This workspace does not exist, or you are not in it.')).toBeVisible()
    const theirs = ((await (await rival.request.get('/api/v1/orgs')).json()) as { items: { id: string }[] }).items
    expect(theirs).toHaveLength(1)
    for (const of of [org, theirs[0]!.id])
      for (const c of CLIENTS)
        for (const path of [`/clients/${ids[c.name]}`, `/clips/${clips[c.name]}`, `/clips/${clips[c.name]}/media`]) expect(await status(rival, path, of), path).toBe(404)
    for (const path of ['/clients', '/clips', '/posts', '/reports']) expect(await status(rival, path), path).toBe(404)
  })
})
