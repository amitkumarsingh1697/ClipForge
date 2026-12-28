import { QueryClient } from '@tanstack/react-query'
import { ApiFailure } from '@/api/client'

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      retry: (count, e) => count < 2 && (!(e instanceof ApiFailure) || e.status === 0 || e.status >= 500),
    },
  },
})
