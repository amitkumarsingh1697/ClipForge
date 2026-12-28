import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { choicesQuery, KINDS } from '@/lib/notices'
import { queryClient } from '@/lib/query'
import { useMe, useWorkspace } from '@/lib/session'
import { Loaded, Page, Panel } from '@/ui/Page'
import { toast } from '@/ui/toast'

type Choice = Schemas['Choices']['items'][number]

/** Moves at once, and back again when it could not be saved. */
function Box({ label, on, change }: { label: string; on: boolean; change: (on: boolean) => Promise<unknown> }) {
  const [shown, setShown] = useState(on)
  return (
    <input
      type="checkbox"
      aria-label={label}
      className="m-3 size-4.5 cursor-pointer accent-accent"
      checked={shown}
      onChange={(e) => {
        const wanted = e.target.checked
        setShown(wanted)
        change(wanted).catch(() => setShown(!wanted))
      }}
    />
  )
}

/** Each change is saved at once, so there is no button to forget. */
export function Choices() {
  const { id, org } = useWorkspace()
  const query = choicesQuery(id)
  const save = useMutation({
    mutationFn: (c: Choice) => get(api.PUT('/api/v1/orgs/{org_id}/notification-choices', { params: { path: { org_id: id } }, body: { items: [c] } })),
    onSuccess: (answer) => {
      queryClient.setQueryData(query.queryKey, answer.items)
      toast.ok('Saved.')
    },
    onError: toast.bad,
    scope: { id: 'notice-choices' }, // one after the other, or an older answer could win
  })
  const box = (c: Choice, way: 'app' | 'email', label: string) =>
    c[way] == null ? (
      <td className="px-3 text-center text-text-3">
        <span aria-hidden>–</span>
        <span className="sr-only">not available</span>
      </td>
    ) : (
      <td className="px-3 text-center">
        <Box label={label} on={c[way]} change={(on) => save.mutateAsync({ kind: c.kind, app: c.app, email: c.email, [way]: on })} />
      </td>
    )
  return (
    <Page title="What you are told" about={`Your own choice, for ${org.name}. Emails go to ${useMe().email}.`}>
      <Panel flush className="max-w-3xl">
        <Loaded query={useQuery(query)}>
          {(all) => (
            <table className="w-full">
              <thead>
                <tr className="border-b border-line text-sm text-text-2">
                  <th scope="col" className="px-5 py-3 text-left font-medium">When</th>
                  <th scope="col" className="w-20 px-3 py-3 font-medium">In the app</th>
                  <th scope="col" className="w-20 px-3 py-3 font-medium">By email</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {all.map((c) => {
                  const [name, about] = KINDS[c.kind]
                  return (
                    <tr key={c.kind}>
                      <th scope="row" className="px-5 py-2.5 text-left font-medium">
                        {name}
                        <span className="block text-sm font-normal text-text-3">{about}</span>
                      </th>
                      {box(c, 'app', `${name}: in the app`)}
                      {box(c, 'email', `${name}: by email`)}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </Loaded>
      </Panel>
      <p className="mt-4 max-w-3xl text-sm text-text-3">Emails wait about a minute. Several events then share one email, and what you have read here by then is left out.</p>
    </Page>
  )
}
