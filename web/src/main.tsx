import { QueryClientProvider } from '@tanstack/react-query'
import { RouterProvider } from '@tanstack/react-router'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { ApiFailure, onSignedOut } from './api/client'
import { meQuery, signedOut } from './lib/session'
import { queryClient } from './lib/query'
import { router } from './router'
import './styles.css'

// The session ended while someone was working: ask them to sign in, then bring them back to the same page
onSignedOut(() => {
  if (!queryClient.getQueryData(meQuery.queryKey)) return
  const here = router.state.location.href
  signedOut()
  void router.navigate({ to: '/sign-in', search: { next: here } })
})

let left = 0
window.addEventListener('beforeunload', () => { left = Date.now() })
const leaving = () => Date.now() - left < 5000

// After an update, a page that is still open asks for files that are gone. Loading it again gets the new ones
window.addEventListener('vite:preloadError', (event) => {
  // Someone goes to another page, so the browser stopped loading this one. Loading it again would take them back
  if (leaving()) return event.preventDefault()
  const last = Number(sessionStorage.getItem('clipforge.reloaded') ?? 0)
  if (Date.now() - last < 60_000) return // it did not help: show the error
  event.preventDefault()
  sessionStorage.setItem('clipforge.reloaded', String(Date.now()))
  window.location.reload()
})

createRoot(document.getElementById('root')!, {
  // The API's refusals are shown on the page. Everything else is a mistake in the app and belongs in the console too
  onCaughtError: (e) => {
    if (!(e instanceof ApiFailure) && !leaving()) reportError(e)
  },
}).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
)
