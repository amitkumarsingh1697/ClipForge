import { number, plural } from './format'

/** What a plan allows, in words. */
export const LIMITS: [string, (n: number) => string][] = [
  ['clients', (n) => plural(n, 'client')],
  ['seats', (n) => (n === 1 ? 'You alone' : `${n} team members`)],
  ['processing_minutes', (n) => `${number(n)} minutes of video a month`],
  ['storage_gb', (n) => `${number(n)} GB of storage`],
  ['parallel_jobs', (n) => (n === 1 ? 'One video at a time' : `${n} videos at the same time`)],
]
