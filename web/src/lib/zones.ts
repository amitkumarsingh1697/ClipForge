const ZONES = Intl.supportedValuesOf('timeZone')
/** Browsers still say Asia/Calcutta. Both names work in the API; the newer one is nicer to read. */
const NEW_NAMES: Record<string, string> = { 'Asia/Calcutta': 'Asia/Kolkata' }
export const zoneNames = [...new Set(ZONES.map((z) => NEW_NAMES[z] ?? z))].sort()
export function here(): string {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone
  return NEW_NAMES[zone] ?? zone
}
