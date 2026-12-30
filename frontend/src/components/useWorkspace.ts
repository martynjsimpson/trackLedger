import { useEffect, useRef } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type Workspace } from '../api';

/** The job kinds whose end changes what the workspace reports. */
const WORKSPACE_JOBS = [
  'library_scan', 'duplicate_analysis', 'policy_simulation', 'move_planning',
  'audio_measurement', 'metadata_lookup',
];

/** How old a cached copy may be before a page that only reads its own need reloads it. */
const OLD = 5 * 60_000;

/**
 * The workspace, reloaded when a job that affects it changes state.
 *
 * Working it out takes seconds on a large library. A caller that wants only to
 * know whether something is still waiting passes `waiting`, and then makes do
 * with a cached copy unless that says it is, or the copy is old.
 */
export function useWorkspace({
  enabled = true,
  waiting,
}: { enabled?: boolean; waiting?: (data: Workspace) => boolean } = {}) {
  const client = useQueryClient();
  const workspace = useQuery({
    queryKey: ['workspace'],
    queryFn: api.workspace,
    enabled,
    // No timer, for the same reason.
    refetchOnMount: (query) => {
      const { data, dataUpdatedAt } = query.state;
      const reuse = waiting && data && !waiting(data) && Date.now() - dataUpdatedAt < OLD;
      return reuse ? false : 'always';
    },
    refetchOnWindowFocus: false,
  });

  const unmet = !!(workspace.data && waiting?.(workspace.data));
  // Such a caller has nothing to learn from a finished job unless it is waiting.
  const later = !!waiting && !unmet;
  const jobs = useQuery({
    queryKey: ['jobs'],
    queryFn: api.jobs,
    enabled,
    // Asked about jobs only while there is something to wait for.
    refetchInterval: unmet ? 10000 : false,
    select: (result) =>
      result.jobs
        .filter((job) => WORKSPACE_JOBS.includes(job.kind))
        .map((job) => `${job.job_id}:${job.state}`)
        .join(),
  });
  const seen = useRef(jobs.data);
  useEffect(() => {
    if (seen.current !== undefined && seen.current !== jobs.data) {
      // Marked stale either way, so the Overview reloads it.
      void client.invalidateQueries({
        queryKey: ['workspace'],
        refetchType: later ? 'none' : 'active',
      });
    }
    seen.current = jobs.data;
  }, [jobs.data, later, client]);

  return workspace;
}
