import { useQuery } from '@tanstack/react-query';
import { api } from '../api';

/** Counts and the running measuring job, followed while there is one. */
export const useAudioSummary = (enabled = true) =>
  useQuery({
    enabled,
    queryKey: ['audio-summary'],
    queryFn: api.audioSummary,
    refetchInterval: (query) => (query.state.data?.job ? 2000 : false),
  });
