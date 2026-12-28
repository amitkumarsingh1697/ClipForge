import { useQuery } from '@tanstack/react-query'
import type { Schemas } from '@/api/client'
import { usageQuery } from '@/lib/data'
import { date } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { Meter } from '@/ui/Meter'
import { Loaded, Panel } from '@/ui/Page'

export const USAGE_WORDS: Record<Schemas['UsageItem']['what'], [string, string]> = {
  clients: ['Active clients', ''],
  seats: ['Team members', ''],
  processing_minutes: ['Video processed this month', 'minutes'],
  storage_gb: ['Storage', 'GB'],
}

export function Usage() {
  const { id, org } = useWorkspace()
  return (
    <Loaded query={useQuery(usageQuery(id))}>
      {(u) => (
        <Panel title={`Plan: ${u.plan_name}`}>
          <div className="grid max-w-xl gap-6">
            {u.items.map((i) => (
              <Meter key={i.what} label={USAGE_WORDS[i.what][0]} unit={USAGE_WORDS[i.what][1]} used={i.used} limit={i.limit} />
            ))}
            <p className="text-sm text-text-3">
              Open invitations count as team members. People at your clients are free. Minutes are counted from {date(u.month_start, org.timezone)}.
            </p>
          </div>
        </Panel>
      )}
    </Loaded>
  )
}
