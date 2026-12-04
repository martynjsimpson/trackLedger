import { useMemo, type PointerEvent } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../api';
import { formatClock } from '../playback/describe';
import { type Envelope, seekTime, waveform } from '../playback/envelope';

export function SeekBar({
  fileId,
  revision,
  duration,
  position,
  seek,
}: {
  fileId: string;
  revision?: string;
  duration: number | null;
  position: number;
  seek: (seconds: number) => void;
}) {
  const { data } = useQuery({
    queryKey: ['peaks', fileId, revision],
    // A status poll must never restart a job the owner just cancelled.
    queryFn: async ({ client, queryKey }) => {
      const polling = client.getQueryData<Envelope>(queryKey)?.status === 'pending';
      const envelope = await api.peaks(fileId, revision, polling);
      if (!polling || envelope.status !== 'pending') {
        void client.invalidateQueries({ queryKey: ['candidate-waveforms'] });
      }
      return envelope;
    },
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
    refetchInterval: (query) =>
      query.state.data?.status === 'pending' && !query.state.error
        ? Math.max(1000, query.state.data.retry_after_ms)
        : false,
  });
  const shape = useMemo(() => waveform(data, fileId), [data, fileId]);
  const percent = `${duration ? Math.min(100, (100 * position) / duration) : 0}%`;
  const accent = 'var(--mantine-primary-color-filled)';
  function point(e: PointerEvent<HTMLDivElement>) {
    const { left, width } = e.currentTarget.getBoundingClientRect();
    if (duration && width) seek(seekTime(e.clientX, left, width, duration));
  }
  return (
    <div
      role="slider"
      aria-label="Seek"
      tabIndex={duration ? 0 : -1}
      aria-disabled={!duration}
      aria-valuemin={0}
      aria-valuemax={duration ?? 0}
      aria-valuenow={Math.min(position, duration ?? 0)}
      aria-valuetext={formatClock(position)}
      style={{
        flex: 1,
        minWidth: 0,
        height: 32,
        position: 'relative',
        display: 'grid',
        alignItems: 'center',
        touchAction: 'none',
        cursor: duration ? 'pointer' : 'default',
      }}
      onPointerDown={(e) => {
        if (e.button !== 0) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        point(e);
      }}
      onPointerMove={(e) => {
        if (e.currentTarget.hasPointerCapture(e.pointerId)) point(e);
      }}
      onKeyDown={(e) => {
        if (!duration) return;
        const keys: Record<string, number> = {
          Home: 0,
          End: duration,
          ArrowLeft: position - 5,
          ArrowDown: position - 5,
          ArrowRight: position + 5,
          ArrowUp: position + 5,
        };
        const target = keys[e.key];
        if (target !== undefined) {
          e.preventDefault();
          seek(Math.max(0, Math.min(duration, target)));
        }
      }}
    >
      <div style={{ height: shape ? 1 : 5, borderRadius: 4, background: 'var(--mantine-color-dark-3)' }}>
        <div style={{ height: '100%', width: percent, background: accent }} />
      </div>
      {shape && (
        <svg
          aria-hidden="true"
          viewBox={`0 0 ${shape.count} 2`}
          preserveAspectRatio="none"
          style={{ position: 'absolute', width: '100%', height: '100%' }}
        >
          <defs>
            <linearGradient id="played" gradientUnits="userSpaceOnUse" x2={shape.count}>
              <stop offset={percent} stopColor="var(--mantine-color-indigo-4)" />
              <stop offset={percent} stopColor="var(--mantine-color-dark-2)" />
            </linearGradient>
          </defs>
          <path d={shape.path} fill="url(#played)" />
        </svg>
      )}
      <div
        style={{
          position: 'absolute',
          left: percent,
          transform: 'translateX(-50%)',
          width: shape ? 2 : 12,
          height: shape ? 32 : 12,
          borderRadius: 8,
          background: 'var(--mantine-color-white)',
        }}
      />
    </div>
  );
}
