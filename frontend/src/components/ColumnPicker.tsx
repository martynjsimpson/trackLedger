import { ActionIcon, Button, Group, Popover, ScrollArea, Stack, Text } from '@mantine/core';
import {
  COLUMN_GROUPS,
  COLUMNS,
  MINIMUM_COLUMN,
  ALL_COLUMN_IDS,
  type CatalogueColumnId,
} from '../catalogueColumns';

/**
 * Add, remove and reorder the catalogue's columns.
 *
 * Reorder is two buttons per column ("Move X up" / "Move X down") rather than
 * drag and drop: they work from the keyboard and with a screen reader, and
 * need no new dependency. The picker only edits the list it is given; it
 * knows nothing about queries, sorting or selection, which is what keeps a
 * column change from touching any of them.
 */
export function ColumnPicker({
  columns,
  isDefault,
  onAdd,
  onRemove,
  onMove,
  onReset,
}: {
  columns: readonly CatalogueColumnId[];
  isDefault: boolean;
  onAdd: (id: CatalogueColumnId) => void;
  onRemove: (id: CatalogueColumnId) => void;
  onMove: (id: CatalogueColumnId, delta: -1 | 1) => void;
  onReset: () => void;
}) {
  const available = ALL_COLUMN_IDS.filter((id) => !columns.includes(id));
  return (
    <Popover width={380} position="bottom-end" withArrow shadow="md" trapFocus>
      <Popover.Target>
        <Button variant="default">Columns</Button>
      </Popover.Target>
      <Popover.Dropdown>
        <ScrollArea.Autosize mah={460}>
          <Stack gap="md">
            <Stack gap={4}>
              <Text size="sm" fw={600}>
                Shown ({columns.length})
              </Text>
              <ul style={{ listStyle: 'none', margin: 0, padding: 0 }} aria-label="Shown columns">
                {columns.map((id, index) => {
                  const { label, hint } = COLUMNS[id];
                  const minimum = id === MINIMUM_COLUMN;
                  return (
                    <li key={id}>
                      <Group justify="space-between" wrap="nowrap" gap="xs" py={2}>
                        <Text size="sm" style={{ flex: 1, minWidth: 0 }} title={hint}>
                          {label}
                        </Text>
                        <Group gap={2} wrap="nowrap">
                          <ActionIcon
                            variant="subtle"
                            size="sm"
                            aria-label={`Move ${label} up`}
                            disabled={index === 0}
                            onClick={() => onMove(id, -1)}
                          >
                            ↑
                          </ActionIcon>
                          <ActionIcon
                            variant="subtle"
                            size="sm"
                            aria-label={`Move ${label} down`}
                            disabled={index === columns.length - 1}
                            onClick={() => onMove(id, 1)}
                          >
                            ↓
                          </ActionIcon>
                          <ActionIcon
                            variant="subtle"
                            size="sm"
                            color="red"
                            aria-label={`Remove ${label}`}
                            title={minimum ? `${label} is always shown: it identifies the row` : undefined}
                            disabled={minimum}
                            onClick={() => onRemove(id)}
                          >
                            ×
                          </ActionIcon>
                        </Group>
                      </Group>
                    </li>
                  );
                })}
              </ul>
            </Stack>

            {COLUMN_GROUPS.map((group) => {
              const ids = available.filter((id) => COLUMNS[id].group === group);
              if (ids.length === 0) return null;
              return (
                <Stack key={group} gap={4}>
                  <Text size="xs" fw={600} tt="uppercase" c="dimmed">
                    Add: {group}
                  </Text>
                  <ul style={{ listStyle: 'none', margin: 0, padding: 0 }} aria-label={`Available: ${group}`}>
                    {ids.map((id) => {
                      const { label, hint } = COLUMNS[id];
                      return (
                        <li key={id}>
                          <Group justify="space-between" wrap="nowrap" gap="xs" py={2}>
                            <Text size="sm" c="dimmed" style={{ flex: 1, minWidth: 0 }} title={hint}>
                              {label}
                            </Text>
                            <Button
                              variant="subtle"
                              size="compact-xs"
                              aria-label={`Add ${label}`}
                              onClick={() => onAdd(id)}
                            >
                              Add
                            </Button>
                          </Group>
                        </li>
                      );
                    })}
                  </ul>
                </Stack>
              );
            })}

            <Button variant="default" size="xs" disabled={isDefault} onClick={onReset}>
              Restore default columns
            </Button>
          </Stack>
        </ScrollArea.Autosize>
      </Popover.Dropdown>
    </Popover>
  );
}
