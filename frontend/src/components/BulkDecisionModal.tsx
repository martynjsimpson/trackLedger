import { useState } from 'react';
import {
  Alert, Button, Group, List, Loader, Modal, Pagination, SegmentedControl, Stack, Table, Text,
} from '@mantine/core';
import { useMutation, useQuery } from '@tanstack/react-query';
import {
  api, wasRefused, type ActionType, type BulkVerb, type CodeCount, type DecisionPreview,
  type PreviewSection, type PreviewView,
} from '../api';
import { ChangeSummary, EVIDENCE_LABEL, TYPE_LABEL } from './proposalText';

const VERB: Record<BulkVerb, { title: string; act: string; done: string }> = {
  approve: { title: 'Approve proposals', act: 'Approve', done: 'Approved' },
  reject: { title: 'Reject proposals', act: 'Reject', done: 'Rejected' },
  revoke: { title: 'Revoke decisions', act: 'Revoke', done: 'Revoked' },
};

const count = (n: number, word: string) => `${n.toLocaleString()} ${word}${n === 1 ? '' : 's'}`;

/** Confirms a stored preview. The server holds the selection; nothing here can widen it. */
export function BulkDecisionModal({
  preview,
  onClose,
  onDone,
  onRenew,
  renewing,
}: {
  preview: DecisionPreview | null;
  onClose: () => void;
  onDone: () => void;
  onRenew: () => void;
  renewing: boolean;
}) {
  return (
    <Modal
      opened={preview !== null}
      onClose={onClose}
      size="xl"
      title={preview ? VERB[preview.verb].title : ''}
    >
      {preview && (
        <Body
          key={preview.id}
          preview={preview}
          onClose={onClose}
          onDone={onDone}
          onRenew={onRenew}
          renewing={renewing}
        />
      )}
    </Modal>
  );
}

function Body({
  preview,
  onClose,
  onDone,
  onRenew,
  renewing,
}: {
  preview: DecisionPreview;
  onClose: () => void;
  onDone: () => void;
  onRenew: () => void;
  renewing: boolean;
}) {
  // Refreshed after failures too: a lost answer may still have been recorded.
  const check = useMutation({
    mutationFn: () => api.decisionPreview(preview.id),
    onSuccess: (stored) => {
      if (stored.state === 'open') confirm.reset();
      onDone();
    },
  });
  const confirm = useMutation({
    mutationFn: () => api.confirmDecisions(preview.id, preview.eligible),
    onMutate: () => check.reset(),
    onSettled: onDone,
  });
  const result = confirm.data ?? check.data?.result;
  const refused = wasRefused(confirm.error);
  const expired = check.data?.state === 'expired';
  const words = VERB[preview.verb];
  const excluded = preview.matched - preview.eligible;

  return (
    <Stack gap="md">
      <Text size="sm">
        {TYPE_LABEL[preview.type]} ·{' '}
        {preview.evidence_classes.map((value) => EVIDENCE_LABEL[value]).join(', ')}
      </Text>

      {result ? (
        <>
          <Alert color={result.skipped ? 'yellow' : 'teal'} title="Done">
            <Text size="sm">
              {words.done} {count(result.applied, 'proposal')}. Skipped{' '}
              {result.skipped.toLocaleString()}.
            </Text>
            <Counts rows={result.skips} />
          </Alert>
          {!!result.dependents_flagged && (
            <Alert color="yellow" title="Other approvals depend on these">
              <Text size="sm">
                Approved changes now waiting on another decision:{' '}
                {result.dependents_flagged.toLocaleString()}. Nothing else was revoked. Find them
                with the “Waiting on another decision” filter.
              </Text>
            </Alert>
          )}
          {preview.verb === 'revoke' && result.dependents_flagged === null && (
            <Text size="sm">
              To see whether other approvals now wait on these, use the “Waiting on another
              decision” filter.
            </Text>
          )}
          {result.skipped > 0 && (
            <Rows
              previewId={preview.id}
              type={preview.type}
              sections={['skipped']}
              grouped={preview.groups_affected > 0}
            />
          )}
          <Group justify="flex-end">
            <Button onClick={onClose}>Close</Button>
          </Group>
        </>
      ) : (
        <>
          <Stack gap={4}>
            <Text fw={600}>
              {count(preview.eligible, 'proposal')} will be {words.done.toLowerCase()}
            </Text>
            <Text size="sm">
              {count(preview.matched, 'proposal')} matched, covering{' '}
              {count(preview.files_affected, 'file')}
              {preview.groups_affected > 0 && ` in ${count(preview.groups_affected, 'group')}`}.
            </Text>
          </Stack>
          {preview.exceptions.length > 0 && (
            <Alert color="yellow" title={`${count(excluded, 'exception')}, left as they are`}>
              <Counts rows={preview.exceptions} />
            </Alert>
          )}
          {preview.notices.length > 0 && (
            <Alert color="blue" title="Included, but worth knowing">
              <Counts rows={preview.notices} />
            </Alert>
          )}
          <Text size="sm" c="dimmed">
            This list is fixed. Proposals that start matching now are not added. It expires at{' '}
            {new Date(preview.expires_at).toLocaleTimeString()}.
            {preview.verb === 'approve' && ' Approving records your decision. It changes no files.'}
          </Text>
          <Rows
            previewId={preview.id}
            type={preview.type}
            sections={preview.exceptions.length > 0 ? ['eligible', 'exceptions'] : ['eligible']}
            grouped={preview.groups_affected > 0}
          />
          {confirm.error && (refused || expired) && (
            <Alert color="red" title="Nothing was changed">
              <Stack gap="xs" align="flex-start">
                <Text size="sm">
                  {refused ? confirm.error.message : 'This preview expired before it was recorded.'}
                </Text>
                <Button size="compact-sm" loading={renewing} onClick={onRenew}>
                  Make a new preview
                </Button>
              </Stack>
            </Alert>
          )}
          {confirm.error && !refused && !expired && (
            <Alert color="yellow" title="The outcome is unknown">
              <Stack gap="xs" align="flex-start">
                <Text size="sm">
                  No answer arrived, so this may or may not have been recorded.{' '}
                  {confirm.error.message}
                </Text>
                {check.error && <Text size="sm">Could not check: {check.error.message}</Text>}
                <Button size="compact-sm" loading={check.isPending} onClick={() => check.mutate()}>
                  Check the result
                </Button>
              </Stack>
            </Alert>
          )}
          {check.data?.state === 'open' && !confirm.error && !confirm.isPending && (
            <Alert color="blue" title="Not recorded yet">
              You can confirm again.
            </Alert>
          )}
          <Group justify="flex-end">
            <Button variant="default" onClick={onClose}>
              Cancel
            </Button>
            <Button
              color={preview.verb === 'reject' ? 'red' : undefined}
              loading={confirm.isPending}
              disabled={preview.eligible === 0 || confirm.isError}
              onClick={() => confirm.mutate()}
            >
              {words.act} {count(preview.eligible, 'proposal')}
            </Button>
          </Group>
        </>
      )}
    </Stack>
  );
}

export function Counts({ rows }: { rows: CodeCount[] }) {
  return (
    <List size="sm">
      {rows.map((row) => (
        <List.Item key={row.code}>
          {row.count.toLocaleString()}: {row.message}
        </List.Item>
      ))}
    </List>
  );
}

const SECTION_LABEL: Record<PreviewSection, string> = {
  eligible: 'Included',
  exceptions: 'Exceptions',
  skipped: 'Skipped',
};

function Rows({
  previewId,
  type,
  sections,
  grouped,
}: {
  previewId: string;
  type: ActionType;
  sections: PreviewSection[];
  grouped: boolean;
}) {
  const [view, setView] = useState<PreviewView>('items');
  const [chosen, setChosen] = useState<PreviewSection | undefined>(sections[0]);
  const [page, setPage] = useState(1);
  const section = chosen ?? 'eligible';
  const rows = useQuery({
    queryKey: ['decision-preview', previewId, view, section, page],
    queryFn: () => api.previewItems(previewId, view, section, page),
  });
  const data = rows.data;

  return (
    <Stack gap="xs">
      <Group gap="xs">
        {sections.length > 1 && (
          <SegmentedControl
            size="xs"
            aria-label="Which proposals"
            value={section}
            onChange={(value) => {
              setChosen(sections.find((s) => s === value));
              setPage(1);
            }}
            data={sections.map((value) => ({ value, label: SECTION_LABEL[value] }))}
          />
        )}
        <SegmentedControl
          size="xs"
          aria-label="List by"
          value={view}
          onChange={(value) => {
            setView(value === 'groups' || value === 'files' ? value : 'items');
            setPage(1);
          }}
          data={[
            { value: 'items', label: 'Proposals' },
            ...(grouped ? [{ value: 'groups', label: 'Groups' }] : []),
            { value: 'files', label: 'Files' },
          ]}
        />
      </Group>
      {rows.isPending && <Loader size="sm" />}
      {rows.error && <Alert color="red">{rows.error.message}</Alert>}
      {data && data.total === 0 && (
        <Text size="sm" c="dimmed">
          Nothing to list.
        </Text>
      )}
      {data && data.total > 0 && (
        <Table.ScrollContainer minWidth={300} mah={320}>
          <Table fz="xs" withTableBorder style={{ overflowWrap: 'anywhere' }}>
            <Table.Tbody>
              {data.items?.map((row) => (
                <Table.Tr key={row.action_id}>
                  <Table.Td>
                    <Stack gap={2}>
                      <Text size="xs">{row.target_path}</Text>
                      <ChangeSummary
                        type={type}
                        changes={row.changes}
                        keptPath={row.counterpart_path}
                      />
                      {row.message && (
                        <Text size="xs" c="yellow">
                          {row.message}
                        </Text>
                      )}
                    </Stack>
                  </Table.Td>
                </Table.Tr>
              ))}
              {data.groups?.map((row) => (
                <Table.Tr key={row.group_keys.join()}>
                  <Table.Td>
                    {row.paths.map((path) => (
                      <div key={path}>{path}</div>
                    ))}
                  </Table.Td>
                  <Table.Td style={{ whiteSpace: 'nowrap' }}>{count(row.count, 'proposal')}</Table.Td>
                </Table.Tr>
              ))}
              {data.files?.map((row) => (
                <Table.Tr key={row.path}>
                  <Table.Td>{row.path}</Table.Td>
                  <Table.Td style={{ whiteSpace: 'nowrap' }}>{count(row.count, 'proposal')}</Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
      {data && data.pages > 1 && (
        <Pagination
          size="sm"
          total={data.pages}
          value={page}
          onChange={setPage}
          getControlProps={(control) => ({ 'aria-label': control })}
        />
      )}
    </Stack>
  );
}
