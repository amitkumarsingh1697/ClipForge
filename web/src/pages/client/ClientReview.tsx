import { useQuery } from '@tanstack/react-query'
import { CircleCheckBig } from 'lucide-react'
import { api, get } from '@/api/client'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { Items, steady, type PortalPage } from '@/portal/Items'
import { Empty, Loaded, Page, Panel } from '@/ui/Page'

/** For client approvers, who have an account instead of a link. */
export function ClientReview() {
  const { id } = useWorkspace()
  const queryKey = ['org', id, 'client-review']
  const page = useQuery({
    queryKey,
    queryFn: async () => steady(await get(api.GET('/api/v1/orgs/{org_id}/client-review', { params: { path: { org_id: id } } }))),
    refetchOnMount: 'always',
  })
  const show = (p: PortalPage) => queryClient.setQueryData(queryKey, steady(p))
  const at = (request_id: string) => ({ params: { path: { org_id: id, request_id } } })
  return (
    <Page title="For your approval" about="Videos the agency has sent you.">
      <Loaded query={page}>
        {(p) =>
          p.items.length ? (
            <Items
              page={p}
              portal={{
                decide: async (r, body) => show(await get(api.POST('/api/v1/orgs/{org_id}/client-review/{request_id}/decisions', { ...at(r), body }))),
                comment: async (r, body) => show(await get(api.POST('/api/v1/orgs/{org_id}/client-review/{request_id}/comments', { ...at(r), body }))),
                refresh: () => void page.refetch(),
                sure: (then) => then(),
              }}
            />
          ) : (
            <Panel flush><Empty icon={CircleCheckBig} title="Nothing to approve yet">Videos appear here when the agency sends them to you.</Empty></Panel>
          )
        }
      </Loaded>
    </Page>
  )
}
