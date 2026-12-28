import createClient, { type Middleware } from 'openapi-fetch'
import type { components, paths } from './schema'

export type Schemas = components['schemas']

/** A refusal from the API, in its own words. Those are written for people, so pages can show `message` as it is. */
export class ApiFailure extends Error {
  readonly status: number
  readonly code: string
  readonly fields: Record<string, string>
  readonly requestId?: string

  constructor(status: number, code: string, message: string, fields: Record<string, string> = {}, requestId?: string) {
    super(message)
    this.status = status
    this.code = code
    this.fields = fields
    this.requestId = requestId
  }
}

let csrf = ''
let whenSignedOut: () => void = () => {}
export const setCsrf = (token: string) => void (csrf = token)
export const onSignedOut = (fn: () => void) => void (whenSignedOut = fn)

const session: Middleware = {
  onRequest({ request }) {
    if (request.method !== 'GET' && csrf) request.headers.set('X-CSRF-Token', csrf)
  },
}

export const api = createClient<paths>({ baseUrl: '/' })
api.use(session)

type Answer<T> = { data?: T; error?: unknown; response: Response }

/** The data, or an ApiFailure. Every call goes through here. */
export async function get<T>(call: Promise<Answer<T>>): Promise<T> {
  let answer: Answer<T>
  try {
    answer = await call
  } catch {
    throw new ApiFailure(0, 'offline', 'ClipForge could not be reached. Check your connection and try again.')
  }
  const { data, error, response } = answer
  if (response.ok) return data as T
  const e = (error as { error?: Partial<ApiFailure> & { request_id?: string } } | undefined)?.error
  if (response.status === 401 && e?.code === 'not_signed_in') whenSignedOut()
  throw new ApiFailure(
    response.status,
    e?.code ?? 'error',
    e?.message ?? 'Something went wrong on our side. Please try again.',
    e?.fields,
    e?.request_id,
  )
}
