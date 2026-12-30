/**
 * Handles to jobs still in flight, kept so a reload goes on tracking them
 * (ADR-0027). Not preferences: the value is the bare ID.
 */

const NAMESPACE = 'trackledger:job:';

// Both handles are server-issued UUIDs, and go into a request path.
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

// Dual read of the keys used before 0.5.6. Remove this map, and the fallback
// below, in 0.6.0 or later.
const OLD_KEYS = {
  'recording-review': 'recordingReviewJob',
  'keeper-batch': 'keeperBatch',
} as const;

export type JobHandle = keyof typeof OLD_KEYS;

export function saveJobHandle(name: JobHandle, id: string): void {
  localStorage.setItem(`${NAMESPACE}${name}`, id);
}

/** The stored ID, or null when there is none that can be used. */
export function readJobHandle(name: JobHandle): string | null {
  const key = `${NAMESPACE}${name}`;
  const current = localStorage.getItem(key);
  const value = current ?? localStorage.getItem(OLD_KEYS[name]);
  localStorage.removeItem(OLD_KEYS[name]);
  if (value === null) return null;
  if (!UUID.test(value)) {
    localStorage.removeItem(key);
    return null;
  }
  if (current === null) saveJobHandle(name, value);
  return value;
}
