/** Builders for the `GET /workspace` answer, shared by the clean-up stage tests. */
import type { Stage, Workspace, WorkspaceTarget } from '../../src/api';

export function stage(key: string, overrides: Partial<Stage> = {}): Stage {
  return {
    key, step: 1, label: `Stage ${key}`, state: 'left', can_skip: false, waiting_for: null,
    detail: null, opens: { page: 'catalogue', filters: {} }, figures: [], ...overrides,
  };
}

export function waiting(key: string, what: string, opens?: WorkspaceTarget): Stage {
  return stage(key, {
    state: 'waiting', waiting_for: { stage: 'scan', what, owner_can_act: true },
    ...(opens ? { opens } : {}),
  });
}

export function workspaceOf(stages: Stage[], overrides: Partial<Workspace> = {}): Workspace {
  return {
    computed_at: '2026-12-27T09:00:00Z',
    stages,
    next_step: {
      key: 'nothing', stage: null, title: 'Nothing to do', reason: 'All settled.', count: null,
      opens: null,
    },
    not_available: 'This release does not carry out changes.',
    states: [],
    issues: [],
    approved_in_projection: 0,
    verified: {
      key: 'verified_changes', label: 'Changes carried out and checked', unit: 'change',
      state: 'unavailable', count: null, detail: null, opens: null,
    },
    ...overrides,
  };
}
