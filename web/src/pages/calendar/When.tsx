import { useState } from 'react'
import { addDays, dayOf, moment, timeOf } from '@/lib/format'
import { TextField } from '@/ui/Field'

/** A day and a time on the client's clock. */
export function useWhen(zone: string, start?: string, first?: string) {
  const [day, setDay] = useState(() => (start ? dayOf(start, zone) : (first ?? addDays(dayOf(new Date().toISOString(), zone), 1))))
  const [time, setTime] = useState(() => (start ? timeOf(start, zone) : '18:00'))
  return { day, setDay, time, setTime, zone, iso: () => moment(day, time, zone) }
}

export function When({ when, error }: { when: ReturnType<typeof useWhen>; error?: string }) {
  return (
    <div className="grid grid-cols-2 gap-3">
      <TextField label="Day" type="date" required value={when.day} onChange={(e) => setIf(e.target.value, when.setDay)} error={error} />
      <TextField label="Time" type="time" required value={when.time} onChange={(e) => setIf(e.target.value, when.setTime)} hint={when.zone} />
    </div>
  )
}

const setIf = (value: string, set: (v: string) => void) => value && set(value)
