import type { MeasureState, Reading } from '../api';

/** Words for readings from the audio, shared by the Audio tab and the track drawer. */

export const MEASURE_STATE_LABEL: Record<MeasureState, string> = {
  not_measured: 'Not measured',
  clear: 'Clear',
  check: 'To check',
  unknown: 'Could not tell',
  failed: 'Failed',
  unavailable: 'Not available',
};

export const isMeasured = (reading: Reading): reading is Reading & { value: string } =>
  (reading.state === 'clear' || reading.state === 'check') && reading.value !== null;

/** A tempo arrives with two decimals; `87.50` reads as 87.5. */
export const tempoWords = (value: string) => String(Number(value));
