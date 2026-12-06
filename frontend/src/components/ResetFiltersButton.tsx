import { Button } from '@mantine/core';

/**
 * Returns one table's filter row to unfiltered.
 *
 * It is disabled when nothing is filtered, so it never offers an action that
 * does nothing. The caller decides what "filtered" means and what to clear;
 * sorting, column configuration and frozen selections are not filters and
 * must not be cleared by `onReset`.
 */
export function ResetFiltersButton({
  filtered,
  onReset,
  size,
}: {
  filtered: boolean;
  onReset: () => void;
  size?: 'xs';
}) {
  return (
    <Button variant="default" size={size} disabled={!filtered} onClick={onReset}>
      Reset filters
    </Button>
  );
}
