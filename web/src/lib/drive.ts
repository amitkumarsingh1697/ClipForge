import { queryOptions } from '@tanstack/react-query'
import { api, get } from '@/api/client'

export const driveQuery = (id: string) =>
  queryOptions({
    queryKey: ['org', id, 'drive'],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/drive', { params: { path: { org_id: id } } })),
    staleTime: 60_000,
  })

const BACK = 'clipforge.drive' // where to go when people cancel at Google, which doesn't tell us where they came from

/** Leaves this page: for Google's sign-in, or for our page with Google's window. */
export async function goToDrive(org_id: string, project_id: string, back: string, another = false) {
  const { url } = await get(api.POST('/api/v1/orgs/{org_id}/projects/{project_id}/drive', { params: { path: { org_id, project_id } }, body: { switch: another } }))
  sessionStorage.setItem(BACK, back)
  location.assign(url)
}

export function homeFromDrive() {
  const path = sessionStorage.getItem(BACK) ?? '/'
  return /^\/(?!\/)/.test(path) ? path : '/'
}
