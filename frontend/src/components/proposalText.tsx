import { Badge, Group, Stack, Text } from '@mantine/core';
import {
  type ActionType, type Confidence, type EvidenceClass, type ProposalChange,
  type ProposalDecision,
} from '../api';
import { CoverImage } from './CoverImage';
import { KeyBeside } from './keyText';

/** Plain words for the proposal values the API sends as identifiers. */

export const TYPE_LABEL: Record<ActionType, string> = {
  quarantine_file: 'Set a copy aside',
  set_tag_fields: 'Change tags',
  set_artwork: 'Change artwork',
  move_file: 'Move or rename',
};

export const EVIDENCE_LABEL: Record<EvidenceClass, string> = {
  bytes: 'Identical files',
  payload: 'Identical encoded audio',
  decoded: 'Identical when decoded',
  owner_confirmed: 'Confirmed by you',
  rule_accepted: 'Accepted by your rules',
  metadata_match: 'Match you accepted',
  owner_typed: 'Typed by you',
  credit_format: 'Tidied credit',
  artist_mapping: 'Artist name you chose',
  path_template: 'Your naming template',
  measured: 'Measured from the audio',
  measured_check: 'Measured, to check',
};

export const CONFIDENCE_LABEL: Record<Confidence, string> = {
  proven: 'Identical audio',
  confirmed: 'Confirmed by you',
  rule_accepted: 'Accepted by your rules',
  measured: 'Measured from the audio',
};

export const CONFIDENCE_CLASSES: Record<Confidence, EvidenceClass[]> = {
  proven: ['bytes', 'payload', 'decoded'],
  confirmed: ['owner_confirmed', 'metadata_match', 'owner_typed', 'artist_mapping'],
  rule_accepted: ['rule_accepted', 'credit_format', 'path_template'],
  measured: ['measured', 'measured_check'],
};

const REVOKE_REASON: Record<string, string> = {
  owner_revoked: 'you withdrew it',
  replaced: 'you changed your answer',
  superseded: 'a newer proposal replaced this one',
  no_longer_proposed: 'it is no longer proposed',
  does_not_fit_format: 'the kept file cannot hold a value only this copy has',
};

export function fieldLabel(field: string): string {
  if (field === 'state') return 'File';
  if (field === 'release') return 'Release details';
  if (field === 'path') return 'Folder and file name';
  const words = field.replaceAll('_', ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Before and after for one proposal, readable without knowing the data model. */
export function ChangeSummary({
  type,
  changes,
  keptPath,
  writtenAs,
}: {
  type: ActionType;
  changes: ProposalChange[];
  keptPath?: string;
  writtenAs?: Record<string, string>;
}) {
  if (type === 'quarantine_file') {
    return (
      <Stack gap={0}>
        <Text size="xs">In the library → set aside</Text>
        {keptPath && (
          <Text size="xs" c="dimmed" style={{ overflowWrap: 'anywhere' }}>
            Kept: {keptPath}
          </Text>
        )}
      </Stack>
    );
  }
  return (
    <Stack gap={2}>
      {changes.map((change) =>
        type === 'set_artwork' ? (
          <Group key={change.field} gap={6}>
            <CoverSide sha={change.before} alt="Front cover in the file now" />
            <Text size="xs" span>
              →
            </Text>
            <CoverSide sha={change.after} alt="Front cover after this change" />
          </Group>
        ) : (
          <Text key={change.field} size="xs" style={{ overflowWrap: 'anywhere' }}>
            {fieldLabel(change.field)}: {change.before ?? <i>empty</i>} →{' '}
            <b>{change.after ?? 'empty'}</b>
            {change.field === 'musical_key' && change.after && <KeyBeside value={change.after} />}
            {writtenAs?.[change.field] && (
              <Text span size="xs" c="dimmed">
                . Will be written as {writtenAs[change.field]}
              </Text>
            )}
          </Text>
        ),
      )}
    </Stack>
  );
}

function CoverSide({ sha, alt }: { sha: string | null; alt: string }) {
  return sha ? (
    <CoverImage sha={sha} alt={alt} size={40} />
  ) : (
    <Text size="xs" span>
      No front cover
    </Text>
  );
}

export function DecisionBadge({
  decision,
  stale,
}: {
  decision: ProposalDecision | null;
  stale?: boolean;
}) {
  const [color, label] = decision
    ? decision.verdict === 'approved'
      ? ['teal', 'Approved']
      : ['red', 'Rejected']
    : ['gray', 'Undecided'];
  return (
    <>
      {stale && (
        <Badge size="sm" variant="light" color="yellow">
          Out of date
        </Badge>
      )}
      {(!stale || decision) && (
        <Badge size="sm" variant="light" color={color}>
          {label}
        </Badge>
      )}
    </>
  );
}

export function describeDecision(row: ProposalDecision): string {
  const verdict = row.verdict === 'approved' ? 'Approved' : 'Rejected';
  const how =
    row.source === 'bulk' ? ' in bulk' : row.source === 'conflict_choice' ? ' when you chose another' : '';
  const made = `${verdict}${how} ${new Date(row.decided_at).toLocaleString()}`;
  if (!row.revoked_at) return made;
  const why = REVOKE_REASON[row.revoke_reason ?? ''] ?? row.revoke_reason ?? 'withdrawn';
  return `${made}. Revoked ${new Date(row.revoked_at).toLocaleString()}: ${why}`;
}
