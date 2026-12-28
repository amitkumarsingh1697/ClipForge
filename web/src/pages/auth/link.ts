import { useState } from 'react'

/** The secret of an emailed link is behind the '#', which browsers never send. It is taken out of the address at once. */
export function useLinkToken(): string {
  const [token] = useState(() => new URLSearchParams(window.location.hash.slice(1)).get('token') ?? '')
  return token
}

const KEY = 'clipforge.invitation'
/**
 * Someone who is invited may have to register first, and the confirmation email opens a new tab. The invitation waits
 * here until then. It works only for the invited address, once, and for 7 days.
 */
export const waitingInvitation = {
  get: () => localStorage.getItem(KEY) ?? '',
  keep: (token: string) => localStorage.setItem(KEY, token),
  forget: () => localStorage.removeItem(KEY),
}
