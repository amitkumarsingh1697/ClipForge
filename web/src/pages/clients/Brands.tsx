import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useNavigate } from '@tanstack/react-router'
import { Palette, Plus } from 'lucide-react'
import { useState } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { brandsQuery, FORMATS, type Brand } from '@/lib/content'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { fieldError, FormError, TextField, values } from '@/ui/Field'
import { Empty, Loaded, Panel } from '@/ui/Page'
import { useClientId } from './Client'

export const DEFAULT_COLORS = { highlight: '#FFE600', keyword: '#3DFF7A', hook_text: '#000000', hook_background: '#FFFFFF' } as const
export const COLOR_NAMES = { highlight: 'Highlight', keyword: 'Key words', hook_text: 'Hook text', hook_background: 'Hook background' } as const

function NewBrand({ onClose }: { onClose: () => void }) {
  const { id, slug } = useWorkspace()
  const clientId = useClientId()
  const navigate = useNavigate()
  const create = useMutation({
    mutationFn: (name: string) =>
      get(api.POST('/api/v1/orgs/{org_id}/clients/{client_id}/brands', { params: { path: { org_id: id, client_id: clientId } }, body: { name, kit: {}, voice: {} } as Schemas['NewBrand'] })),
    onSuccess: async (made) => {
      void queryClient.invalidateQueries({ queryKey: ['org', id, 'brands'] })
      await navigate({ to: '/w/$slug/clients/$clientId/brands/$brandId', params: { slug, clientId, brandId: made.id } })
    },
  })
  return (
    <Dialog title="New brand" onClose={onClose}>
      <form
        className="grid gap-5"
        onSubmit={(e) => {
          e.preventDefault()
          create.mutate(values(e.currentTarget).name!)
        }}
      >
        <TextField label="Brand name" name="name" required maxLength={80} hint="Colours, logo and captions come next." error={fieldError(create.error, 'name')} />
        <FormError error={create.error} shown={['name']} />
        <Button type="submit" look="primary" busy={create.isPending}>
          Create brand
        </Button>
      </form>
    </Dialog>
  )
}

function Card({ brand }: { brand: Brand }) {
  const { slug } = useWorkspace()
  const colors = Object.keys(COLOR_NAMES) as (keyof typeof COLOR_NAMES)[]
  return (
    <Link to="/w/$slug/clients/$clientId/brands/$brandId" params={{ slug, clientId: brand.client_id, brandId: brand.id }} className="group overflow-hidden rounded-panel border border-line bg-surface-1 shadow-edge transition-colors hover:border-line-strong">
      <span className="flex h-44 items-center justify-center bg-canvas">
        {brand.preview.url ? (
          <img src={brand.preview.url} alt="" loading="lazy" className="h-full object-contain" />
        ) : brand.logo_url ? (
          <img src={brand.logo_url} alt="" loading="lazy" className="max-h-20 max-w-[60%] object-contain" />
        ) : (
          <Palette size={28} className="text-text-3" aria-hidden />
        )}
      </span>
      <span className="flex items-center justify-between gap-3 border-t border-line px-4 py-3">
        <span className="min-w-0">
          <span className="block truncate font-medium">{brand.name}</span>
          <span className="block truncate text-sm text-text-3">{brand.kit.formats?.length ? brand.kit.formats.map((f) => FORMATS[f]).join(', ') : FORMATS.vertical}</span>
        </span>
        <span className="flex shrink-0 -space-x-1" aria-hidden>
          {colors.map((c) => (
            <span key={c} className="size-4.5 rounded-full border border-surface-1" style={{ backgroundColor: brand.kit.colors?.[c] ?? DEFAULT_COLORS[c] }} />
          ))}
        </span>
      </span>
    </Link>
  )
}

export function Brands() {
  const { id, can } = useWorkspace()
  const clientId = useClientId()
  const brands = useQuery(brandsQuery(id, clientId))
  const [adding, setAdding] = useState(false)
  const add = can('brands.manage') && (
    <Button look="primary" icon={Plus} onClick={() => setAdding(true)}>
      New brand
    </Button>
  )
  return (
    <>
      <Loaded query={brands}>
        {(items) =>
          items.length ? (
            <div className="grid gap-4">
              <div className="flex justify-end">{add}</div>
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {items.map((b) => (
                  <Card key={b.id} brand={b} />
                ))}
              </div>
            </div>
          ) : (
            <Panel flush>
              <Empty icon={Palette} title="No brand yet" action={add}>
                A brand holds the colours, logo, captions and voice. Every clip of its projects is made with it.
              </Empty>
            </Panel>
          )
        }
      </Loaded>
      {adding && <NewBrand onClose={() => setAdding(false)} />}
    </>
  )
}
