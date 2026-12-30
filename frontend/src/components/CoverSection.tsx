import { Alert, Anchor, Button, Card, Group, SimpleGrid, Stack, Text, Title } from '@mantine/core';
import type { CoverDetail, MetadataDetail } from '../api';
import { CoverImage, dimensions } from './CoverImage';
import { UNDO_NOTE, useAnswering } from './MetadataAnswers';
import { CHANGED_SINCE_ANSWER, COVER_STATE_LABEL, NO_RELEASE_WORDS } from './metadataText';

/** The cover part of one track: the file's, the one found, and the owner's choice. */

const CHOICE = {
  use: 'You chose the cover found for this release.',
  keep: 'You chose to keep what the file has.',
  remove: 'You chose to remove the cover.',
};

const RELEASE_CHANGED =
  'The chosen release has changed since you answered. Your answer is not being used.';

const UNCLEAR =
  'This file has more than one picture that could be its front cover, or one that cannot be read. You can only keep what it has.';

const fileSize = (bytes: number) =>
  bytes >= 1024 * 1024
    ? `${(bytes / 1024 / 1024).toFixed(1)} MB`
    : `${Math.max(1, Math.round(bytes / 1024)).toLocaleString()} KB`;

const area = ({ width, height }: { width: number | null; height: number | null }) =>
  (width ?? 0) * (height ?? 0);

export function CoverSection({
  data,
  cover,
  onFind,
  busy,
  onOpenProposals,
}: {
  data: MetadataDetail;
  cover: CoverDetail;
  /** Absent while the Cover Art Archive is off. */
  onFind?: () => void;
  busy: boolean;
  onOpenProposals?: (proposalId?: string) => void;
}) {
  // Its own, so that a refusal is said here, beside the buttons that were pressed.
  const answering = useAnswering(data);
  const { found, release, answer, proposal_id: proposal } = cover;
  const front = cover.pictures.find((picture) => picture.front);
  // With no single front, every picture is shown so that none is mistaken for absent.
  const shown = front ? [front] : cover.front === 'unclear' ? cover.pictures : [];
  const same = !!found && found.asset_sha256 === front?.asset_sha256;
  const larger = !!found && !!front && !same && area(front) > area(found);
  // A file that has a cover is included: finding another is how it gets replaced.
  const findable = !!release && !found && cover.front !== 'unclear';

  return (
    <Card withBorder radius="md" padding="sm" role="group" aria-label="Cover">
      <Stack gap="xs" align="flex-start">
        <Title order={5}>Cover</Title>
        {cover.state && (
          <Text size="sm">
            <b>{COVER_STATE_LABEL[cover.state]}</b>
            {cover.reason_text && `: ${cover.reason_text}`}
          </Text>
        )}
        {answering.error && <Alert color="red">{answering.error.message}</Alert>}
        {!release && <Text size="sm">{NO_RELEASE_WORDS}</Text>}
        <SimpleGrid cols={found ? 2 : 1} spacing="sm" w="100%">
          <Stack gap={4} align="flex-start">
            <Text size="xs" c="dimmed">
              In your file now
            </Text>
            {shown.length === 0 && <Text size="sm">No front cover</Text>}
            {shown.map((picture, index) => (
              <Stack key={index} gap={2} align="flex-start">
                <CoverImage sha={picture.asset_sha256} alt="Cover in your file" size={120} />
                <Text size="xs">{dimensions(picture)}</Text>
              </Stack>
            ))}
          </Stack>
          {found && (
            <Stack gap={4} align="flex-start" style={{ minWidth: 0 }}>
              <Text size="xs" c="dimmed">
                Found for your chosen release
              </Text>
              <CoverImage
                sha={found.asset_sha256}
                alt={`Cover found for ${release?.title ?? 'your chosen release'}`}
                size={120}
              />
              <Text size="xs">
                {dimensions(found)} · {fileSize(found.size_bytes)}
              </Text>
              {release && (
                <Text size="xs">
                  Cover Art Archive ·{' '}
                  <Anchor size="xs" href={release.url} target="_blank" rel="noreferrer noopener">
                    {release.title}
                  </Anchor>
                  {cover.sure && ` · ${cover.sure}`}
                </Text>
              )}
            </Stack>
          )}
        </SimpleGrid>
        {cover.front === 'unclear' && <Text size="sm">{UNCLEAR}</Text>}
        {larger && <Text size="sm">The cover in your file is larger.</Text>}
        {same && <Text size="sm">Your file already has this image.</Text>}
        {answer && (
          <Stack gap="xs" align="flex-start" role="status">
            <Text size="sm">{CHOICE[answer.choice]}</Text>
            {!answer.current && <Text size="sm">{answer.why === 'release_changed' ? RELEASE_CHANGED : CHANGED_SINCE_ANSWER}</Text>}
            <Group gap="xs">
              {!answer.current && answer.why !== 'release_changed' && answer.choice !== 'keep' && (
                <Button
                  size="xs"
                  disabled={answering.busy}
                  onClick={() => answering.stillRight(answer.id)}
                >
                  Still right
                </Button>
              )}
              <Button
                size="xs"
                variant="default"
                disabled={answering.busy}
                onClick={() => answering.undo(answer.id)}
              >
                Undo
              </Button>
            </Group>
            <Text size="xs" c="dimmed">
              Undo: {UNDO_NOTE}
            </Text>
          </Stack>
        )}
        {proposal && onOpenProposals && (
          <Button size="xs" variant="light" onClick={() => onOpenProposals(proposal)}>
            See the proposal
          </Button>
        )}
        <Group gap="xs">
          {cover.can.use && found && release && !same && !(answer?.choice === 'use' && answer.current) && (
            <Button
              size="xs"
              disabled={answering.busy}
              onClick={() =>
                answering.answer({
                  answer: 'cover',
                  choice: 'use',
                  release_id: release.id,
                  asset_sha256: found.asset_sha256,
                })
              }
            >
              {cover.front === 'one' ? 'Replace with this cover' : 'Use this cover'}
            </Button>
          )}
          {cover.can.keep && answer?.choice !== 'keep' && (
            <Button
              size="xs"
              variant="default"
              disabled={answering.busy}
              onClick={() => answering.answer({ answer: 'cover', choice: 'keep' })}
            >
              Keep what the file has
            </Button>
          )}
          {cover.can.remove && answer?.choice !== 'remove' && (
            <Button
              size="xs"
              variant="default"
              disabled={answering.busy}
              onClick={() => answering.answer({ answer: 'cover', choice: 'remove' })}
            >
              Remove the cover
            </Button>
          )}
        </Group>
        {findable && onFind && (
          <Group gap="xs">
            <Button size="xs" variant="light" disabled={busy} onClick={onFind}>
              Find cover
            </Button>
            {busy && (
              <Text size="sm" c="dimmed">
                A lookup is already running
              </Text>
            )}
          </Group>
        )}
      </Stack>
    </Card>
  );
}
