import { Alert, Button, Group, Stack, Text } from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { api, isTerminal, type RecordingRules } from '../api';
import { readJobHandle, saveJobHandle } from '../jobHandles';

export function RecordingRulePanel() {
  const saved = useQuery({ queryKey: ['recording-rules'], queryFn: api.recordingRules });
  return (
    <details>
      <summary>Automatic recording matches</summary>
      {saved.error && <Alert color="red">{saved.error.message}</Alert>}
      {saved.data && <RuleForm initial={saved.data} />}
    </details>
  );
}
function RuleForm({ initial }: { initial: RecordingRules }) {
  const [rules, setRules] = useState(initial);
  const [jobId, setJobId] = useState(() => readJobHandle('recording-review'));
  const client = useQueryClient();
  const track = ({ job_id }: { job_id: string }) => {
    saveJobHandle('recording-review', job_id);
    setJobId(job_id);
  };
  const verify = useMutation({ mutationFn: api.verifyCandidates, onSuccess: track });
  const preview = useMutation({ mutationFn: api.previewRules });
  const save = useMutation({
    mutationFn: api.saveRules,
    onSuccess: (job) => {
      track(job);
      void client.invalidateQueries({ queryKey: ['recording-rules'] });
      preview.reset();
    },
  });
  const job = useQuery({
    queryKey: ['recording-review-job', jobId],
    enabled: !!jobId,
    queryFn: () => api.job(jobId ?? ''),
    refetchInterval: (q) => (q.state.data && isTerminal(q.state.data.state) ? false : 2000),
  });
  useEffect(() => {
    if (job.data && isTerminal(job.data.state)) {
      for (const key of ['duplicate-pairs', 'duplicate-summary'])
        void client.invalidateQueries({ queryKey: [key] });
    }
  }, [job.data, client]);
  const edit = (patch: Partial<RecordingRules>) => {
    preview.reset();
    setRules({ ...rules, ...patch });
  };
  const labels = {
    similarity: 'Minimum audio similarity (%)',
    coverage: 'Minimum coverage (%)',
    duration: 'Musical duration tolerance (s)',
    leading: 'Leading silence allowance (s)',
    trailing: 'Trailing silence allowance (s)',
  };
  const error = verify.error ?? preview.error ?? save.error ?? job.error;
  return (
    <Stack mt="sm">
      <Group>
        {(['audio', 'tags'] as const).map((key) => (
          <label key={key}>
            <input
              type="checkbox"
              checked={rules[key]}
              onChange={(e) => edit({ [key]: e.target.checked })}
            />
            {key === 'audio'
              ? 'Probably the same recording'
              : 'Matching artist and title with verified audio'}
          </label>
        ))}
      </Group>
      <Group>
        {(Object.keys(labels) as (keyof typeof labels)[]).map((key) => (
          <label key={key}>
            {labels[key]}{' '}
            <input
              style={{ width: '6em' }}
              type="number"
              step=".01"
              min={key === 'similarity' || key === 'coverage' ? 90 : 0}
              max={key === 'similarity' || key === 'coverage' ? 100 : key === 'duration' ? 5 : 10}
              value={
                key === 'similarity' || key === 'coverage'
                  ? Number((100 * rules[key]).toFixed(4))
                  : rules[key]
              }
              onChange={(e) =>
                edit({
                  [key]:
                    Number(e.target.value) / (key === 'similarity' || key === 'coverage' ? 100 : 1),
                })
              }
            />
          </label>
        ))}
      </Group>
      <Group>
        <Button variant="light" loading={verify.isPending} onClick={() => verify.mutate()}>
          Verify candidate audio
        </Button>
        <Button variant="light" loading={preview.isPending} onClick={() => preview.mutate(rules)}>
          Preview rules
        </Button>
      </Group>
      {job.data && (
        <Text size="sm">
          Verification {job.data.state} · {job.data.progress.current ?? 0} /{' '}
          {job.data.progress.total ?? '…'} {job.data.error}
        </Text>
      )}
      {preview.data && (
        <>
          <Text>
            Audio matches {preview.data.audio} · Tag matches with verified audio {preview.data.tags}{' '}
            · Needs review {preview.data.review} · Manual verdicts {preview.data.manual} · Automatic
            verdicts to withdraw {preview.data.withdraw}
          </Text>
          <Text size="sm">
            {preview.data.pending} pairs still need full-track evidence. Applying the rules also
            verifies these pairs.
          </Text>
          {preview.data.examples.map(([, a, b, reason]) => (
            <Text size="xs" key={a + b}>
              {a} / {b} · {reason}
            </Text>
          ))}
          <Button loading={save.isPending} onClick={() => save.mutate(rules)}>
            Apply rules to this library
          </Button>
        </>
      )}
      {error && <Alert color="red">{error.message}</Alert>}
    </Stack>
  );
}
