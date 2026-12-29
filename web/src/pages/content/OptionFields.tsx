import { CAPTIONS, FORMATS, LANGUAGES, RANKINGS, SWITCHES, type Format, type Options, type Switch } from '@/lib/content'
import { Checkbox, Select, TextField } from '@/ui/Field'

/** Only what was changed is sent. Everything else stays the engine's or the brand's choice. */
export function readOptions(form: FormData): Options {
  const text = (name: string) => String(form.get(name) ?? '')
  const out: Options = {}
  if (text('clips')) out.clips = Number(text('clips'))
  if (text('clip_seconds')) out.clip_seconds = Number(text('clip_seconds'))
  if (text('caption_style')) out.caption_style = text('caption_style') as Options['caption_style']
  if (text('ranking')) out.ranking = text('ranking') as Options['ranking']
  if (text('spoken_language')) out.spoken_language = text('spoken_language') as Options['spoken_language']
  if (text('captions_language')) out.captions_language = text('captions_language') as Options['captions_language']
  if (text('brief').trim()) out.brief = text('brief').trim()
  const formats = form.getAll('format') as Format[]
  if (formats.length) out.formats = formats
  for (const key of Object.keys(SWITCHES) as Switch[]) if (text(key)) out[key] = text(key) === 'on'
  return out
}

const Languages = () => LANGUAGES.map(([code, name]) => <option key={code} value={code}>{name}</option>)

/** `options` are only the start: give it a new key to start again with others. */
export function OptionFields({ options }: { options: Options }) {
  return (
    <div className="grid gap-5">
      <div className="grid gap-5 sm:grid-cols-2">
        <TextField label="Clips per video" name="clips" type="number" min={1} max={10} defaultValue={options.clips ?? ''} placeholder="Automatic" hint="1 to 10" />
        <TextField label="Seconds per clip" name="clip_seconds" type="number" min={15} max={300} defaultValue={options.clip_seconds ?? ''} placeholder="Automatic" hint="15 to 300" />
        <Select label="What to look for" name="ranking" defaultValue={options.ranking ?? ''} hint="Used when AI helps to choose.">
          <option value="">As in the brand</option>
          {Object.entries(RANKINGS).map(([value, label]) => (
            <option key={value} value={value}>{label}</option>
          ))}
        </Select>
        <Select label="Spoken language" name="spoken_language" defaultValue={options.spoken_language ?? ''}>
          <option value="">Recognise it</option>
          <Languages />
        </Select>
        <Select label="Language of the captions" name="captions_language" defaultValue={options.captions_language ?? ''} hint="Another language needs an AI provider.">
          <option value="">As it is spoken</option>
          <Languages />
        </Select>
      </div>
      <TextField label="What the texts should do" name="brief" defaultValue={options.brief ?? ''} maxLength={300} optional placeholder="Make people want to hear the whole conversation" hint="The AI reads this before it writes a hook or a title." />
      <details className="group rounded-control border border-line">
        <summary className="px-4 py-2.5 font-medium">Shapes and effects</summary>
        <div className="grid gap-5 border-t border-line p-4">
          <fieldset>
            <legend className="mb-2.5 font-medium">Shapes</legend>
            <div className="grid gap-2.5 sm:grid-cols-2">
              {(Object.keys(FORMATS) as Format[]).map((f) => (
                <Checkbox key={f} name="format" value={f} defaultChecked={options.formats?.includes(f)} label={FORMATS[f]} />
              ))}
            </div>
            <p className="mt-2 text-sm text-text-3">Choose none to use the shapes of the brand.</p>
          </fieldset>
          <div className="grid gap-4 sm:grid-cols-2">
            <Select label="Look of the captions" name="caption_style" defaultValue={options.caption_style ?? ''}>
              <option value="">As in the brand</option>
              {Object.entries(CAPTIONS).map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </Select>
            {(Object.keys(SWITCHES) as Switch[]).map((key) => (
              <Select key={key} label={SWITCHES[key]} name={key} defaultValue={options[key] == null ? '' : options[key] ? 'on' : 'off'}>
                <option value="">Automatic</option>
                <option value="on">On</option>
                <option value="off">Off</option>
              </Select>
            ))}
          </div>
        </div>
      </details>
    </div>
  )
}
