import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useBlocker, useParams } from '@tanstack/react-router'
import { ImageUp, RotateCcw, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { brandQuery, CAPTIONS, FORMATS, type Brand, type Format } from '@/lib/content'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { ClientSwitcher } from '@/shell/ClientSwitcher'
import { Button, IconButton } from '@/ui/Button'
import { Confirm } from '@/ui/Dialog'
import { Checkbox, fieldError, FormError, Select, TextArea, TextField } from '@/ui/Field'
import { Loaded, Page, Panel, Trail } from '@/ui/Page'
import { Progress } from '@/ui/Progress'
import { toast } from '@/ui/toast'
import { COLOR_NAMES, DEFAULT_COLORS } from './Brands'

type ColorKey = keyof typeof COLOR_NAMES
type Colors = Record<ColorKey, string | null>
const HINTS: Record<ColorKey, string> = {
  highlight: 'The word being spoken, and the progress bar',
  keyword: 'Important words in the captions',
  hook_text: 'The first line of text on a clip',
  hook_background: 'The box behind that line',
}

/** The picture is taken from a real render by a worker, so it shows exactly what the clips will look like. */
function Preview({ brand, unsaved }: { brand: Brand; unsaved: boolean }) {
  const { id } = useWorkspace()
  const { status, url } = brand.preview
  const { mutate, error } = useMutation({
    mutationFn: () => get(api.POST('/api/v1/orgs/{org_id}/brands/{brand_id}/preview', { params: { path: { org_id: id, brand_id: brand.id } } })),
    onSuccess: (b) => queryClient.setQueryData(brandQuery(id, brand.id).queryKey, b),
  })
  useEffect(() => {
    if (status === 'none') mutate()
  }, [status, mutate])
  const waiting = !error && (status === 'none' || status === 'working')
  const square = brand.kit.formats?.[0] === 'square' || brand.kit.formats?.[0] === 'landscape'
  return (
    <Panel title="Preview" className="lg:sticky lg:top-20">
      <div className="grid gap-3" aria-busy={waiting}>
        <div className={`mx-auto flex w-full items-center justify-center overflow-hidden rounded-control bg-canvas ${square ? '' : 'min-h-96'}`}>
          {url ? (
            <img src={url} alt={`A clip in the look of ${brand.name}`} className={`max-h-[32rem] w-full object-contain transition-opacity ${waiting ? 'opacity-45' : ''}`} />
          ) : (
            <p className="px-6 py-20 text-center text-text-3">{waiting ? 'The first picture is being rendered.' : 'There is no picture yet.'}</p>
          )}
        </div>
        {waiting && <Progress label="Rendering the preview" />}
        <p role="status" className="text-sm text-text-2">
          {error || status === 'failed'
            ? 'The preview could not be rendered.'
            : waiting
              ? 'Rendering with your saved settings. This takes a few seconds.'
              : unsaved
                ? 'Save your changes to see them here.'
                : 'Taken from a real render, so your clips will look like this.'}
        </p>
        {(error || status === 'failed') && (
          <Button icon={RotateCcw} onClick={() => mutate()} className="justify-self-start">
            Try again
          </Button>
        )}
      </div>
    </Panel>
  )
}

function ColorField({ name, value, onChange }: { name: ColorKey; value: string | null; onChange: (v: string | null) => void }) {
  return (
    <div className="flex items-center gap-3">
      <input
        type="color"
        id={`color-${name}`}
        aria-describedby={`color-${name}-hint`}
        value={value ?? DEFAULT_COLORS[name]}
        onChange={(e) => onChange(e.target.value.toUpperCase())}
        className="h-10 w-12 shrink-0 cursor-pointer rounded-control border border-line-strong bg-canvas p-1"
      />
      <div className="min-w-0 grow">
        <label htmlFor={`color-${name}`} className="font-medium">
          {COLOR_NAMES[name]} <span className="tabular font-normal text-text-3">{value ?? DEFAULT_COLORS[name]}</span>
        </label>
        <p id={`color-${name}-hint`} className="text-sm text-text-3">{HINTS[name]}</p>
      </div>
      {value && <IconButton icon={RotateCcw} label={`${COLOR_NAMES[name]}: back to the standard colour`} onClick={() => onChange(null)} />}
    </div>
  )
}

function LogoPanel({ brand }: { brand: Brand }) {
  const { id, can } = useWorkspace()
  const picker = useRef<HTMLInputElement>(null)
  const path = { params: { path: { org_id: id, brand_id: brand.id } } }
  const done = (b: Brand) => {
    queryClient.setQueryData(brandQuery(id, brand.id).queryKey, b)
    void queryClient.invalidateQueries({ queryKey: ['org', id, 'brands'] })
  }
  const set = useMutation({
    mutationFn: (file: File) =>
      get(api.PUT('/api/v1/orgs/{org_id}/brands/{brand_id}/logo', {
        ...path, body: file as unknown as string, bodySerializer: (b) => b as unknown as BodyInit, headers: { 'Content-Type': 'image/png' },
      })),
    onSuccess: done,
  })
  const remove = useMutation({ mutationFn: () => get(api.DELETE('/api/v1/orgs/{org_id}/brands/{brand_id}/logo', path)), onSuccess: done, onError: toast.bad })
  return (
    <Panel title="Logo">
      <div className="flex flex-wrap items-center gap-5">
        <div className="flex h-24 w-40 items-center justify-center rounded-control border border-line bg-surface-3 p-3">
          {brand.logo_url ? <img src={brand.logo_url} alt={`Logo of ${brand.name}`} className="max-h-full max-w-full object-contain" /> : <span className="text-sm text-text-2">No logo</span>}
        </div>
        <div className="grid gap-3">
          <p className="max-w-sm text-text-2">A PNG picture up to 2 MB, best with a transparent background. It appears in the top left corner of every clip.</p>
          <div className={can('brands.manage') ? 'flex gap-2' : 'hidden'}>
            <input
              ref={picker}
              type="file"
              accept="image/png"
              aria-label="Logo file"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0]
                if (file) set.mutate(file)
                e.target.value = ''
              }}
            />
            <Button icon={ImageUp} busy={set.isPending} onClick={() => picker.current?.click()}>
              {brand.logo_url ? 'Replace' : 'Choose a file'}
            </Button>
            {brand.logo_url && (
              <Button look="ghost" icon={Trash2} busy={remove.isPending} onClick={() => remove.mutate()}>
                Remove
              </Button>
            )}
          </div>
          <FormError error={set.error} />
        </div>
      </div>
    </Panel>
  )
}

const Two = ({ children }: { children: ReactNode }) => <div className="grid gap-5 sm:grid-cols-2">{children}</div>

function Editor({ brand }: { brand: Brand }) {
  const { id, can } = useWorkspace()
  const { kit, voice } = brand
  const start: Colors = { highlight: null, keyword: null, hook_text: null, hook_background: null, ...kit.colors }
  const [colors, setColors] = useState(start)
  const [unsaved, setUnsaved] = useState(false)
  const manage = can('brands.manage')
  const save = useMutation({
    mutationFn: (body: Schemas['BrandPatch']) => get(api.PATCH('/api/v1/orgs/{org_id}/brands/{brand_id}', { params: { path: { org_id: id, brand_id: brand.id } }, body })),
    onSuccess: (b) => {
      setUnsaved(false)
      queryClient.setQueryData(brandQuery(id, brand.id).queryKey, b)
      void queryClient.invalidateQueries({ queryKey: ['org', id, 'brands'] })
      toast.ok('Brand saved.')
    },
  })
  const leaving = useBlocker({ shouldBlockFn: () => unsaved, enableBeforeUnload: () => unsaved, withResolver: true })

  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    const text = (name: string) => String(form.get(name) ?? '').trim()
    save.mutate({
      base_version: brand.kit_version,
      name: text('name'),
      kit: {
        colors,
        caption_style: (text('caption_style') || null) as Schemas['Kit']['caption_style'],
        formats: form.getAll('format') as Format[],
        watermark: text('watermark'),
        default_hashtags: text('default_hashtags'),
        beat_volume: text('beat_volume') ? Number(text('beat_volume')) / 100 : null,
      },
      voice: {
        tone: text('tone'),
        audience: text('audience'),
        language: text('language'),
        avoid: text('avoid').split(/[\n,]/).map((w) => w.trim()).filter(Boolean),
      },
    })
  }
  return (
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <div className="grid gap-6">
        <LogoPanel brand={brand} />
        <form className="grid gap-6" onSubmit={submit} onChange={() => setUnsaved(true)}>
          <fieldset disabled={!manage} className="grid min-w-0 gap-6">
            <Panel title="Colours">
              <Two>
                {(Object.keys(COLOR_NAMES) as ColorKey[]).map((name) => (
                  <ColorField
                    key={name}
                    name={name}
                    value={colors[name]}
                    onChange={(v) => {
                      setColors((c) => ({ ...c, [name]: v }))
                      setUnsaved(true)
                    }}
                  />
                ))}
              </Two>
            </Panel>
            <Panel title="Clips">
              <div className="grid gap-5">
                <fieldset className="grid gap-2.5">
                  <legend className="mb-2.5 font-medium">Shapes</legend>
                  <div className="grid gap-2.5 sm:grid-cols-2">
                    {(Object.keys(FORMATS) as Format[]).map((f) => (
                      <Checkbox key={f} name="format" value={f} defaultChecked={kit.formats?.length ? kit.formats.includes(f) : f === 'vertical'} label={FORMATS[f]} />
                    ))}
                  </div>
                  <p className="text-sm text-text-3">Every clip is made once in each shape. The preview shows the first one.</p>
                </fieldset>
                <Two>
                  <Select label="Captions" name="caption_style" defaultValue={kit.caption_style ?? ''}>
                    <option value="">Standard</option>
                    {Object.entries(CAPTIONS).map(([value, label]) => (
                      <option key={value} value={value}>{label}</option>
                    ))}
                  </Select>
                  <TextField label="Loudness of the background beat (%)" name="beat_volume" type="number" min={0} max={100} step={1} defaultValue={kit.beat_volume == null ? '' : Math.round(kit.beat_volume * 100)} placeholder="Standard" />
                  <TextField label="Watermark text" name="watermark" defaultValue={kit.watermark ?? ''} maxLength={40} optional placeholder="@brand" hint="Small, in the top right corner." />
                  <TextField label="Hashtags to always add" name="default_hashtags" defaultValue={kit.default_hashtags ?? ''} maxLength={200} optional placeholder="#brand #shorts" />
                </Two>
              </div>
            </Panel>
            <Panel title="Voice">
              <div className="grid gap-5">
                <p className="text-text-2">The AI reads this before it writes a title, hook or description.</p>
                <TextField label="Tone" name="tone" defaultValue={voice.tone ?? ''} maxLength={200} optional placeholder="Friendly and direct, a little humour" />
                <TextField label="Audience" name="audience" defaultValue={voice.audience ?? ''} maxLength={200} optional placeholder="Founders of small software companies" />
                <TextField label="Language" name="language" defaultValue={voice.language ?? ''} maxLength={200} optional placeholder="English, with a few Hindi words" />
                <TextArea label="Words to avoid" name="avoid" defaultValue={(voice.avoid ?? []).join(', ')} optional hint="Separate them with commas." />
              </div>
            </Panel>
            <Panel title="Name">
              <div className="max-w-md">
                <TextField label="Brand name" name="name" defaultValue={brand.name} required maxLength={80} error={fieldError(save.error, 'name')} />
              </div>
            </Panel>
          </fieldset>
          {manage && (
            <div className="sticky bottom-0 -mx-4 grid gap-3 border-t border-line bg-canvas/90 px-4 py-3 backdrop-blur-md max-md:bottom-14 md:-mx-2 md:px-2">
              <FormError error={save.error} shown={['name']} />
              <div className="flex items-center gap-4">
                <Button type="submit" look="primary" busy={save.isPending}>
                  Save brand
                </Button>
                {unsaved && <span className="text-text-2">You have unsaved changes.</span>}
              </div>
            </div>
          )}
        </form>
      </div>
      <Preview key={brand.kit_version} brand={brand} unsaved={unsaved} />
      {leaving.status === 'blocked' && (
        <Confirm title="Leave without saving?" action="Leave" onConfirm={leaving.proceed} onClose={leaving.reset}>
          Your changes to {brand.name} are not saved yet.
        </Confirm>
      )}
    </div>
  )
}

export function BrandPage() {
  const { id, slug } = useWorkspace()
  const { brandId } = useParams({ from: '/inside/w/$slug/clients/$clientId/brands/$brandId' })
  const brand = useQuery(brandQuery(id, brandId))
  return (
    <Loaded query={brand}>
      {(b) => (
        <Page
          title={b.name}
          about="Used for every clip of this brand's projects."
          above={
            <Trail>
              <Link to="/w/$slug/clients" params={{ slug }}>Clients</Link>
              <span aria-hidden>/</span>
              <span className="ml-1"><ClientSwitcher clientId={b.client_id} /></span>
              <span aria-hidden>/</span>
              <Link to="/w/$slug/clients/$clientId/brands" params={{ slug, clientId: b.client_id }}>Brands</Link>
            </Trail>
          }
        >
          <Editor key={b.id} brand={b} />
        </Page>
      )}
    </Loaded>
  )
}
