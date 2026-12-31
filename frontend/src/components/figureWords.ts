import type { WorkspaceFigure, WorkspaceMeasure } from '../api';

const UNMEASURED: Record<Exclude<WorkspaceMeasure['state'], 'ok'>, string> = {
  not_analysed: 'Not checked yet',
  in_progress: 'Working it out…',
  unavailable: 'Not available yet',
};

/** A missing count is never shown as 0: not looked at and none found differ. */
export function words({ state, count }: WorkspaceMeasure, unit?: WorkspaceFigure['unit']): string {
  if (count === null) return state === 'ok' ? 'Not available yet' : UNMEASURED[state];
  if (state !== 'ok' && state !== 'in_progress') return UNMEASURED[state];
  const counted = unit ? ` ${unit}${count === 1 ? '' : 's'}` : '';
  const updating = state === 'in_progress' ? ', updating' : '';
  return `${count.toLocaleString()}${counted}${updating}`;
}
