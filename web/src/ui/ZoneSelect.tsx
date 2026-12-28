import type { ComponentProps } from 'react'
import { zoneNames } from '@/lib/zones'
import { Select } from './Field'

export function ZoneSelect({ none, ...props }: Omit<ComponentProps<typeof Select>, 'children'> & { none?: string }) {
  const chosen = String(props.defaultValue ?? '')
  const names = !chosen || zoneNames.includes(chosen) ? zoneNames : [chosen, ...zoneNames]
  return (
    <Select {...props}>
      {none !== undefined && <option value="">{none}</option>}
      {names.map((z) => (
        <option key={z} value={z}>
          {z.replaceAll('_', ' ')}
        </option>
      ))}
    </Select>
  )
}
