import { describe, expect, it } from 'vitest';

import { ApiError, TERMINAL_JOB_STATES, isTerminal } from '../src/api';

describe('isTerminal', () => {
  it('accepts every state the module declares terminal', () => {
    for (const state of TERMINAL_JOB_STATES) {
      expect(isTerminal(state)).toBe(true);
    }
  });

  it('rejects states a job can still move out of', () => {
    expect(isTerminal('queued')).toBe(false);
    expect(isTerminal('running')).toBe(false);
  });

  it('does not treat an unrecognised state as finished', () => {
    // A state the backend adds later must not read as terminal here. The jobs
    // page stops polling on a terminal state, so guessing wrong leaves a
    // running job looking finished.
    expect(isTerminal('paused')).toBe(false);
  });
});

describe('ApiError', () => {
  it('reports 401 as unauthorised and nothing else', () => {
    expect(new ApiError('nope', 401).isUnauthorised).toBe(true);
    expect(new ApiError('nope', 403).isUnauthorised).toBe(false);
    expect(new ApiError('nope', 500).isUnauthorised).toBe(false);
  });

  it('carries the refusal conflicts it was given', () => {
    const conflicts = [{ group_key: 'bytes:abc', reason: 'would leave no keeper', members: 2 }];
    expect(new ApiError('refused', 409, 'cid-1', conflicts).conflicts).toEqual(conflicts);
  });
});
