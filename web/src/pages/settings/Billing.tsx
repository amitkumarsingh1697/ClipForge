import { useMutation, useQuery } from '@tanstack/react-query'
import { Check, Download, ExternalLink, FlaskConical } from 'lucide-react'
import { useState } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { billingQuery, usageQuery } from '@/lib/data'
import { date, money, number, plural } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { useWorkspace, workspaceQuery } from '@/lib/session'
import { Button, buttonClass } from '@/ui/Button'
import { cx } from '@/ui/cx'
import { Confirm, Dialog } from '@/ui/Dialog'
import { fieldError, FormError, Select, TextArea, TextField, values } from '@/ui/Field'
import { Loaded, Panel } from '@/ui/Page'
import { Status } from '@/ui/Status'
import { toast } from '@/ui/toast'
import { USAGE_WORDS } from './Usage'

type Billing = Schemas['BillingOut']
type Plan = Schemas['PlanOffer']

const inr = (paise: number) => money(paise, 'INR')

function useBilling() {
  const { id, slug, org } = useWorkspace()
  return {
    path: { params: { path: { org_id: id } } },
    day: (iso: string) => date(iso, org.timezone),
    onSuccess: (now: Billing) => {
      const before = queryClient.getQueryData(billingQuery(id).queryKey)
      queryClient.setQueryData(billingQuery(id).queryKey, now)
      if (before && (before.state !== now.state || before.plan !== now.plan)) {
        void queryClient.invalidateQueries({ queryKey: workspaceQuery(slug).queryKey }) // the notice on every page
        void queryClient.invalidateQueries({ queryKey: usageQuery(id).queryKey })
      }
    },
  }
}

function BuyerForm({ billing, onDone, onClose, action }: { billing: Billing; onDone?: () => void; onClose: () => void; action: string }) {
  const { path, onSuccess } = useBilling()
  const { org } = useWorkspace()
  const b = billing.buyer
  const save = useMutation({
    mutationFn: (v: Record<string, string>) =>
      get(api.PUT('/api/v1/orgs/{org_id}/billing/buyer', {
        ...path,
        body: { name: v.name!, address: v.address!, state: v.state!, gstin: v.gstin ?? '', email: v.email || null },
      })),
    onSuccess: (now) => {
      onSuccess(now)
      if (onDone) onDone()
      else {
        toast.ok('Saved. The next invoices use it.')
        onClose()
      }
    },
  })
  const wrong = (field: string) => fieldError(save.error, field)
  return (
    <form
      className="grid gap-5"
      onSubmit={(e) => {
        e.preventDefault()
        save.mutate(values(e.currentTarget))
      }}
    >
      <TextField label="Name on the invoice" name="name" autoComplete="organization" defaultValue={b?.name ?? org.name} maxLength={80} required error={wrong('name')} />
      <TextArea label="Address" name="address" autoComplete="street-address" defaultValue={b?.address} minLength={5} maxLength={400} required hint="Street, city and PIN code." error={wrong('address')} />
      <Select label="State" name="state" defaultValue={b?.state ?? ''} required error={wrong('state')}>
        <option value="">Choose a state</option>
        {Object.entries(billing.states).sort((x, y) => x[1].localeCompare(y[1])).map(([code, name]) => (
          <option key={code} value={code}>{name}</option>
        ))}
      </Select>
      <TextField label="GSTIN" name="gstin" optional autoComplete="off" defaultValue={b?.gstin} maxLength={30} hint="If your business is registered for GST." error={wrong('gstin')} />
      <TextField label="Email for payment receipts" name="email" type="email" optional defaultValue={b?.email ?? ''} error={wrong('email')} />
      <FormError error={save.error} shown={['name', 'address', 'state', 'gstin', 'email']} />
      <Button type="submit" look="primary" busy={save.isPending}>{action}</Button>
    </form>
  )
}

function PayLink({ url, children, look = 'primary' }: { url: string; children: string; look?: 'primary' | 'secondary' }) {
  return (
    <a href={url} target="_blank" rel="noopener noreferrer" className={buttonClass(look, 'justify-self-start')}>
      {children} <ExternalLink size={16} aria-label="(opens a new tab)" />
    </a>
  )
}

/** In words: what is paid today, and what happens after. */
function terms(plan: Plan, day: (iso: string) => string): string[] {
  const { pay_now, start_at, takes_over_at } = plan.change
  const monthly = `${inr(plan.total)} a month`
  const said = [
    pay_now ? `You pay ${inr(pay_now)} now.` : 'You pay nothing now. You only agree to the monthly payment.',
    takes_over_at ? `${plan.name} starts on ${day(takes_over_at)}. Until then you keep the plan you have.` : `${plan.name} starts as soon as this is confirmed.`,
    start_at ? `From ${day(start_at)} it costs ${monthly}, taken automatically.` : `After that it costs ${monthly}, taken automatically.`,
    'You can cancel at any time. What is paid can be used to its end.',
  ]
  if (plan.asks_each_time) said.splice(3, 0, 'Indian banks ask for your one-time code for each payment above ₹15,000. You will get a message from your bank every month and have to confirm it.')
  return said
}

/** What doesn't fit into this plan any more. */
function useTooMuch(plan: Plan): string[] {
  const { id } = useWorkspace()
  const used = useQuery(usageQuery(id)).data?.items ?? []
  return used
    .filter((u) => u.what !== 'processing_minutes' && u.used > (plan.limits[u.what] ?? Infinity))
    .map((u) => `${USAGE_WORDS[u.what][0]}: ${number(u.used)} of ${number(plan.limits[u.what]!)} ${USAGE_WORDS[u.what][1]}`.trim())
}

function Choose({ plan, billing, onClose }: { plan: Plan; billing: Billing; onClose: () => void }) {
  const { path, day, onSuccess } = useBilling()
  const [asked, setAsked] = useState(!!billing.buyer)
  const tooMuch = useTooMuch(plan)
  const choose = useMutation({
    mutationFn: () => get(api.POST('/api/v1/orgs/{org_id}/billing/checkout', { ...path, body: { plan_id: plan.id } })),
    onSuccess: (now) => {
      onSuccess(now)
      onClose() // the page now shows the way to the payment
    },
  })
  if (!asked)
    return (
      <Dialog title="Who are the invoices for?" onClose={onClose}>
        <BuyerForm billing={billing} action="Continue" onClose={onClose} onDone={() => setAsked(true)} />
      </Dialog>
    )
  return (
    <Dialog title={plan.name} onClose={onClose}>
      <div className="grid gap-5">
        <ul className="grid gap-3">
          {terms(plan, day).map((t) => (
            <li key={t} className="flex gap-2.5">
              <Check size={16} className="mt-1 shrink-0 text-text-3" aria-hidden /> {t}
            </li>
          ))}
        </ul>
        {tooMuch.length > 0 && (
          <div className="rounded-control border border-warning/40 bg-warning/6 px-4 py-3">
            <p className="font-medium">You use more than this plan has</p>
            <ul className="mt-1 text-text-2">{tooMuch.map((t) => <li key={t}>{t}</li>)}</ul>
            <p className="mt-1 text-text-2">Nothing is deleted, but you can add nothing more until you are below the limit.</p>
          </div>
        )}
        <FormError error={choose.error} />
        <Button look="primary" busy={choose.isPending} onClick={() => choose.mutate()}>Go on to the payment</Button>
      </div>
    </Dialog>
  )
}

const LIMITS: [string, (n: number) => string][] = [
  ['clients', (n) => plural(n, 'client')],
  ['seats', (n) => (n === 1 ? 'You alone' : `${n} team members`)],
  ['processing_minutes', (n) => `${number(n)} minutes of video a month`],
  ['storage_gb', (n) => `${number(n)} GB of storage`],
  ['parallel_jobs', (n) => (n === 1 ? 'One video at a time' : `${n} videos at the same time`)],
]
const CHOOSE: Record<Plan['change']['kind'], string> = { start: 'Choose', larger: 'Upgrade to', smaller: 'Change to', again: 'Choose', current: '' }

function PlanCard({ plan, billing, onChoose }: { plan: Plan; billing: Billing; onChoose: () => void }) {
  const mine = plan.change.kind === 'current'
  const coming = billing.coming?.plan === plan.id
  return (
    <li className={cx('flex flex-col rounded-panel border bg-surface-1 p-5 shadow-edge', mine ? 'border-accent' : 'border-line')}>
      <div className="flex min-h-6 items-center justify-between gap-2">
        <h3 className="text-lg">{plan.name}</h3>
        {mine && <Status tone="good">Your plan</Status>}
        {coming && <Status tone="wait">Comes next</Status>}
      </div>
      <p className="mt-2"><span className="tabular text-2xl font-semibold">{inr(plan.net)}</span> <span className="text-text-2">a month</span></p>
      <p className="text-sm text-text-3">{billing.tax_percent ? `${inr(plan.total)} with ${billing.tax_percent}% GST` : ''}</p>
      <ul className="mt-4 mb-5 grid gap-1.5 text-text-2">
        {LIMITS.map(([key, words]) => plan.limits[key] !== undefined && (
          <li key={key} className="flex gap-2"><Check size={16} className="mt-0.75 shrink-0 text-text-3" aria-hidden /> {words(plan.limits[key]!)}</li>
        ))}
      </ul>
      {!mine && !coming && !billing.by_agreement && (
        <Button className="mt-auto" look={plan.change.kind === 'smaller' ? 'secondary' : 'primary'} onClick={onChoose}>
          {`${CHOOSE[plan.change.kind]} ${plan.name}`}
        </Button>
      )}
    </li>
  )
}

const box = (tone: 'info' | 'warning' | 'danger') =>
  cx('grid gap-3 rounded-panel border px-5 py-4', { info: 'border-info/40 bg-info/6', warning: 'border-warning/40 bg-warning/6', danger: 'border-danger/40 bg-danger/8' }[tone])

/** What stands between this workspace and the plan it wants. */
function ToDo({ billing }: { billing: Billing }) {
  const { day } = useBilling()
  const { checkout, current, state, until, plans } = billing
  const name = (id: string) => plans.find((p) => p.id === id)?.name ?? id
  return (
    <>
      {state === 'past_due' && (
        <section role="alert" className={box('danger')}>
          <p><strong className="font-medium">Your last payment did not go through.</strong> {until && `Please pay by ${day(until)}. After that the workspace is paused until it is paid.`} The payment is also tried again by itself in the next days.</p>
          {current?.pay_url && <PayLink url={current.pay_url}>Pay now or change the card</PayLink>}
        </section>
      )}
      {state === 'paused' && (
        <section className={box('danger')}>
          <p><strong className="font-medium">This workspace is paused.</strong> Everything is still here and can be looked at and downloaded. Posts that were already planned still go out. Choose a plan to add and change things again.</p>
        </section>
      )}
      {checkout?.pay_url && (
        <section aria-label="Open payment" className={box('info')}>
          <p><strong className="font-medium">{name(checkout.plan)} waits for your confirmation.</strong> The payment page opens in a new tab. This page notices by itself when you are done.</p>
          <div className="flex flex-wrap items-center gap-4">
            <PayLink url={checkout.pay_url}>Open the payment page</PayLink>
            <Status tone="busy">Waiting for the payment</Status>
          </div>
        </section>
      )}
    </>
  )
}

function Now({ billing }: { billing: Billing }) {
  const { path, day, onSuccess } = useBilling()
  const [ending, setEnding] = useState(false)
  const { current, coming, state, until } = billing
  const name = (id: string) => billing.plans.find((p) => p.id === id)?.name ?? id
  const cancel = useMutation({
    mutationFn: () => get(api.POST('/api/v1/orgs/{org_id}/billing/cancel', path)),
    onSuccess: (now) => {
      onSuccess(now)
      setEnding(false)
      toast.ok('Cancelled. No more payments are taken.')
    },
  })
  const running = [current, coming].some((x) => x && !x.ending)
  const about = billing.by_agreement
    ? 'Your plan was agreed with us directly. Write to us to change it.'
    : state === 'trial' && until
      ? `Free until ${day(until)}. ${coming || running ? '' : 'Choose a plan before then to go on without a break.'}`
      : state === 'paused'
        ? 'You have no plan at the moment.'
        : current?.ending
          ? `${coming ? `Then ${name(coming.plan)} takes over` : 'Cancelled. It can be used'} ${coming ? 'on' : 'until'} ${current.ends_at ? day(current.ends_at) : 'the end of the paid month'}.`
          : current?.next_payment
            ? `The next payment of ${inr(current.total)} is on ${day(current.next_payment)}.`
            : state === 'past_due' && current
              ? `A payment of ${inr(current.total)} is open.`
              : ''
  return (
    <Panel title={`Plan: ${billing.plan_name}`} action={running && !billing.by_agreement && <Button look="ghost" onClick={() => setEnding(true)}>Cancel subscription</Button>}>
      <p>{about}</p>
      {coming?.next_payment && <p className="mt-1 text-text-2">{name(coming.plan)}: the first payment of {inr(coming.total)} is on {day(coming.next_payment)}.</p>}
      {ending && (
        <Confirm title="Cancel the subscription?" action="Cancel subscription" busy={cancel.isPending} error={cancel.error} onConfirm={() => cancel.mutate()} onClose={() => setEnding(false)}>
          No more payments are taken. You keep the plan until the end of what is paid. Then the workspace is paused: nothing is deleted, but nothing can be added or changed.
        </Confirm>
      )}
    </Panel>
  )
}

function Invoices({ billing }: { billing: Billing }) {
  const { id } = useWorkspace()
  const { day } = useBilling()
  const [changing, setChanging] = useState(false)
  const b = billing.buyer
  return (
    <Panel title="Invoices" flush action={b && <Button look="ghost" onClick={() => setChanging(true)}>Change address</Button>}>
      {b && <p className="border-b border-line px-5 py-3 text-text-2">For {b.name}, {billing.states[b.state]}{b.gstin && `, GSTIN ${b.gstin}`}</p>}
      {billing.invoices.length ? (
        <ul aria-label="Invoices" className="divide-y divide-line">
          {billing.invoices.map((i) => (
            <li key={i.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-3">
              <span className="min-w-0 grow basis-48"><span className="font-medium">{i.description}</span><span className="block text-sm text-text-3">{i.number}, {day(i.paid_at)}</span></span>
              <span className="tabular">{inr(i.total)}</span>
              <a href={`/api/v1/orgs/${id}/billing/invoices/${i.id}/pdf`} download aria-label={`PDF of invoice ${i.number}`} className={buttonClass('ghost')}><Download size={16} aria-hidden /> PDF</a>
            </li>
          ))}
        </ul>
      ) : (
        <p className="p-5 text-text-2">There is one here for each payment.</p>
      )}
      {changing && (
        <Dialog title="Who are the invoices for?" onClose={() => setChanging(false)}>
          <BuyerForm billing={billing} action="Save" onClose={() => setChanging(false)} />
        </Dialog>
      )}
    </Panel>
  )
}

function Ready({ billing }: { billing: Billing }) {
  const { path, onSuccess } = useBilling()
  const { id } = useWorkspace()
  const [chosen, setChosen] = useState<string | null>(null)
  const waiting = !!billing.checkout || billing.state === 'past_due'
  // Asks the payment provider through us, only while a payment is expected and this page is looked at
  useQuery({
    queryKey: [...billingQuery(id).queryKey, 'waiting'],
    enabled: waiting,
    refetchInterval: billing.checkout ? 5000 : 20_000,
    refetchOnWindowFocus: 'always',
    retry: false,
    queryFn: async () => {
      const now = await get(api.POST('/api/v1/orgs/{org_id}/billing/refresh', path))
      if (billing.checkout && !now.checkout) toast.ok('Confirmed. Thank you!')
      onSuccess(now)
      return now.state
    },
  })
  const plan = billing.plans.find((p) => p.id === chosen)
  if (!billing.enabled)
    return (
      <Panel title={`Plan: ${billing.plan_name}`}>
        <p className="text-text-2">Payments are not set up on this server, so there is nothing to pay here.</p>
      </Panel>
    )
  return (
    <div className="grid gap-6">
      {billing.test_mode && (
        <p className="flex items-center gap-3 rounded-panel border border-warning/40 bg-warning/6 px-5 py-3">
          <FlaskConical size={18} className="shrink-0 text-warning" aria-hidden />
          <span><strong className="font-medium">Test payments.</strong> No real money moves on this server.</span>
        </p>
      )}
      <ToDo billing={billing} />
      <Now billing={billing} />
      <section aria-label="Plans">
        <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {billing.plans.map((p) => <PlanCard key={p.id} plan={p} billing={billing} onChoose={() => setChosen(p.id)} />)}
        </ul>
      </section>
      <Invoices billing={billing} />
      {plan && <Choose plan={plan} billing={billing} onClose={() => setChosen(null)} />}
    </div>
  )
}

export function BillingPage() {
  const { id } = useWorkspace()
  return <Loaded query={useQuery(billingQuery(id))}>{(billing) => <Ready billing={billing} />}</Loaded>
}
