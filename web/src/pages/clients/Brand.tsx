import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useBlocker, useParams } from '@tanstack/react-router'
import { RotateCcw, Type } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { brandQuery, CAPTIONS, FONTS, FORMATS, RANKINGS, type Brand, type Format } from '@/lib/content'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { ClientSwitcher } from '@/shell/ClientSwitcher'
import { Button, IconButton } from '@/ui/Button'
import { Confirm } from '@/ui/Dialog'
import { Checkbox, fieldError, FormError, Select, TextArea, TextField } from '@/ui/Field'
import { asPng, LogoPicker } from '@/ui/LogoPicker'
import { Loaded, Page, Panel, Trail } from '@/ui/Page'
import { Progress } from '@/ui/Progress'
import { toast } from '@/ui/toast'
import { COLOR_NAMES, DEFAULT_COLORS } from './Brands'

type Look = NonNullable<Schemas['Kit']['captions']>
type ColorKey = keyof typeof COLOR_NAMES
type Colors = Record<ColorKey, string | null>
const HINTS: Record<ColorKey | 'captions', string> = {
  captions: 'All other words of the captions',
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

const LABELS = { ...COLOR_NAMES, captions: 'Text' }
const STANDARD = { ...DEFAULT_COLORS, captions: '#FFFFFF' }
function ColorField({ name, value, onChange }: { name: ColorKey | 'captions'; value: string | null; onChange: (v: string | null) => void }) {
  return (
    <div className="flex items-center gap-3">
      <input
        type="color"
        id={`color-${name}`}
        aria-describedby={`color-${name}-hint`}
        value={value ?? STANDARD[name]}
        onChange={(e) => onChange(e.target.value.toUpperCase())}
        className="h-10 w-12 shrink-0 cursor-pointer rounded-control border border-line-strong bg-canvas p-1"
      />
      <div className="min-w-0 grow">
        <label htmlFor={`color-${name}`} className="font-medium">
          {LABELS[name]} <span className="tabular font-normal text-text-3">{value ?? STANDARD[name]}</span>
        </label>
        <p id={`color-${name}-hint`} className="text-sm text-text-3">{HINTS[name]}</p>
      </div>
      {value && <IconButton icon={RotateCcw} label={`${LABELS[name]}: back to the standard colour`} onClick={() => onChange(null)} />}
    </div>
  )
}

function LogoPanel({ brand }: { brand: Brand }) {
  const { id, can } = useWorkspace()
  const path = { params: { path: { org_id: id, brand_id: brand.id } } }
  const done = (b: Brand) => {
    queryClient.setQueryData(brandQuery(id, brand.id).queryKey, b)
    void queryClient.invalidateQueries({ queryKey: ['org', id, 'brands'] })
  }
  const set = useMutation({
    mutationFn: (file: File) =>
      get(api.PUT('/api/v1/orgs/{org_id}/brands/{brand_id}/logo', { ...path, ...asPng(file) })),
    onSuccess: done,
  })
  const remove = useMutation({ mutationFn: () => get(api.DELETE('/api/v1/orgs/{org_id}/brands/{brand_id}/logo', path)), onSuccess: done, onError: toast.bad })
  return (
    <Panel title="Logo">
      <LogoPicker url={brand.logo_url} alt={`Logo of ${brand.name}`} about="It appears in the top left corner of every clip, and on reports." set={set} remove={remove} disabled={!can('brands.manage')} />
    </Panel>
  )
}

/** The font file. Which font the captions use is chosen in the form. */
function FontPanel({ brand }: { brand: Brand }) {
  const { id } = useWorkspace()
  const picker = useRef<HTMLInputElement>(null)
  const path = { params: { path: { org_id: id, brand_id: brand.id } } }
  const done = (b: Brand) => queryClient.setQueryData(brandQuery(id, brand.id).queryKey, b)
  const set = useMutation({
    mutationFn: (file: File) => get(api.PUT('/api/v1/orgs/{org_id}/brands/{brand_id}/font', { ...path, ...asPng(file), headers: { 'Content-Type': 'font/ttf' } })),
    onSuccess: done,
  })
  const remove = useMutation({ mutationFn: () => get(api.DELETE('/api/v1/orgs/{org_id}/brands/{brand_id}/font', path)), onSuccess: done, onError: toast.bad })
  return (
    <Panel title="Own font">
      <div className="grid gap-3">
        <p className="text-text-2">
          {brand.font_name ? <>Your font is <strong className="font-medium text-text">{brand.font_name}</strong>.</> : 'A TTF or OTF file up to 2.5 MB, for captions, hooks and covers.'} Only add a font that you may use in videos.
        </p>
        <div className="flex gap-2">
          <input
            ref={picker}
            type="file"
            accept=".ttf,.otf"
            aria-label="Font file"
            className="hidden"
            onChange={(e) => {
              const file = e.target.files?.[0]
              if (file) set.mutate(file)
              e.target.value = ''
            }}
          />
          <Button icon={Type} busy={set.isPending} onClick={() => picker.current?.click()}>{brand.font_name ? 'Replace' : 'Choose a font file'}</Button>
          {brand.font_name && <Button look="ghost" busy={remove.isPending} onClick={() => remove.mutate()}>Remove font</Button>}
        </div>
        <FormError error={set.error} />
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
  const look = kit.captions ?? {}
  const [textColor, setTextColor] = useState(look.color ?? null)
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
    const list = (name: string, between: RegExp) => text(name).split(between).map((w) => w.trim()).filter(Boolean)
    save.mutate({
      base_version: brand.kit_version,
      name: text('name'),
      kit: {
        colors,
        caption_style: (text('caption_style') || null) as Schemas['Kit']['caption_style'],
        captions: {
          font: (text('font') || null) as Look['font'],
          position: text('position') as Look['position'],
          size: text('size') as Look['size'],
          words: text('words') ? Number(text('words')) : null,
          capitals: form.has('capitals'),
          color: textColor,
        },
        formats: form.getAll('format') as Format[],
        ranking: (text('ranking') || null) as Schemas['Kit']['ranking'],
        watermark: text('watermark'),
        default_hashtags: text('default_hashtags'),
        beat_volume: text('beat_volume') ? Number(text('beat_volume')) / 100 : null,
      },
      voice: {
        tone: text('tone'),
        audience: text('audience'),
        language: text('language'),
        industry: text('industry'),
        prefer: list('prefer', /[\n,]/),
        avoid: list('avoid', /[\n,]/),
        rules: list('rules', /\n/),
        cta: text('cta'),
      },
    })
  }
  return (
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <div className="grid gap-6">
        <LogoPanel brand={brand} />
        {manage && <FontPanel brand={brand} />}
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
                  <Select label="What to look for" name="ranking" defaultValue={kit.ranking ?? 'engagement'} hint="Used when AI helps to choose the moments.">
                    {Object.entries(RANKINGS).map(([value, label]) => (
                      <option key={value} value={value}>{label}</option>
                    ))}
                  </Select>
                  <TextField label="Loudness of the background beat (%)" name="beat_volume" type="number" min={0} max={100} step={1} defaultValue={kit.beat_volume == null ? '' : Math.round(kit.beat_volume * 100)} placeholder="Standard" />
                  <TextField label="Watermark text" name="watermark" defaultValue={kit.watermark ?? ''} maxLength={40} optional placeholder="@brand" hint="Small, in the top right corner." />
                  <TextField label="Hashtags to always add" name="default_hashtags" defaultValue={kit.default_hashtags ?? ''} maxLength={200} optional placeholder="#brand #shorts" />
                </Two>
              </div>
            </Panel>
            <Panel title="Captions">
              <div className="grid gap-5">
                <Two>
                  <Select label="Captions" name="caption_style" defaultValue={kit.caption_style ?? ''}>
                    <option value="">Standard</option>
                    {Object.entries(CAPTIONS).map(([value, label]) => (
                      <option key={value} value={value}>{label}</option>
                    ))}
                  </Select>
                  <Select key={brand.font_name} label="Font" name="font" defaultValue={look.font ?? ''} hint="For the hook and the cover too." error={fieldError(save.error, 'font')}>
                    <option value="">Standard</option>
                    {Object.entries(FONTS).map(([value, label]) => (value !== 'own' || brand.font_name) && (
                      <option key={value} value={value}>{value === 'own' ? brand.font_name : label}</option>
                    ))}
                  </Select>
                  <Select label="Place" name="position" defaultValue={look.position ?? 'lower'}>
                    <option value="lower">Lower part, above the buttons of the apps</option>
                    <option value="middle">Middle</option>
                    <option value="top">Top, below the hook</option>
                  </Select>
                  <Select label="Size" name="size" defaultValue={look.size ?? 'normal'}>
                    <option value="small">Small</option>
                    <option value="normal">Normal</option>
                    <option value="large">Large</option>
                  </Select>
                  <TextField label="Words shown together" name="words" type="number" min={1} max={6} defaultValue={look.words ?? ''} placeholder="3" hint="1 to 6" />
                  <ColorField
                    name="captions"
                    value={textColor}
                    onChange={(v) => {
                      setTextColor(v)
                      setUnsaved(true)
                    }}
                  />
                </Two>
                <Checkbox name="capitals" defaultChecked={look.capitals !== false} label="In capitals" />
              </div>
            </Panel>
            <Panel title="Voice">
              <div className="grid gap-5">
                <p className="text-text-2">The AI reads this before it writes a title, hook or description.</p>
                <TextField label="Tone" name="tone" defaultValue={voice.tone ?? ''} maxLength={200} optional placeholder="Friendly and direct, a little humour" />
                <TextField label="Audience" name="audience" defaultValue={voice.audience ?? ''} maxLength={200} optional placeholder="Founders of small software companies" />
                <TextField label="Language" name="language" defaultValue={voice.language ?? ''} maxLength={200} optional placeholder="English, with a few Hindi words" />
                <TextField label="Industry" name="industry" defaultValue={voice.industry ?? ''} maxLength={200} optional placeholder="Dental care" />
                <TextArea label="Words and names to use" name="prefer" defaultValue={(voice.prefer ?? []).join(', ')} optional hint="Written exactly like this. Separate them with commas." />
                <TextArea label="Words to avoid" name="avoid" defaultValue={(voice.avoid ?? []).join(', ')} optional hint="Separate them with commas. Clips that use them get a reminder." />
                <TextArea label="Rules for the texts" name="rules" defaultValue={(voice.rules ?? []).join('\n')} optional placeholder="Never promise results" hint="One per line, up to 20." />
                <TextField label="Call to action" name="cta" defaultValue={voice.cta ?? ''} maxLength={200} optional placeholder="Book a free first visit at example.com" hint="Added word for word below the description of every clip." />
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
