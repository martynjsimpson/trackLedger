import { Table, UnstyledButton } from '@mantine/core';
import { useState } from 'react';

/**
 * Server-side column sorting shared by the catalogue and the jobs table.
 *
 * The page keeps `page`; this hook owns the column, the direction and the one
 * transition rule, so headers and any other control (the catalogue's "Sort by"
 * dropdown) agree because they all go through `sortBy`.
 */

export interface TableSort {
  sort: string;
  descending: boolean;
  /** An active column flips direction; a new column starts descending. */
  sortBy: (column: string) => void;
  toggleDirection: () => void;
}

export function useTableSort({
  initial,
  initialDescending = false,
  onSortChange,
}: {
  initial: string;
  initialDescending?: boolean;
  /** Required so every caller decides what a sort change resets (normally page 1). */
  onSortChange: () => void;
}): TableSort {
  const [sort, setSort] = useState(initial);
  const [descending, setDescending] = useState(initialDescending);

  const sortBy = (column: string) => {
    if (column === sort) {
      setDescending(!descending);
    } else {
      setSort(column);
      setDescending(true);
    }
    onSortChange();
  };

  const toggleDirection = () => {
    setDescending(!descending);
    onSortChange();
  };

  return { sort, descending, sortBy, toggleDirection };
}

/**
 * A column header. With no `column` it is a plain header: not a button and no
 * `aria-sort`, so a column the backend cannot sort on never offers a sort.
 */
export function SortableHeader({
  label,
  column,
  sorting,
  w,
}: {
  label: string;
  column?: string;
  sorting: TableSort;
  w?: number;
}) {
  if (column === undefined) return <Table.Th w={w}>{label}</Table.Th>;
  const active = sorting.sort === column;
  return (
    <Table.Th
      w={w}
      aria-sort={active ? (sorting.descending ? 'descending' : 'ascending') : undefined}
    >
      <UnstyledButton
        fw={600}
        fz="sm"
        style={{ whiteSpace: 'nowrap' }}
        onClick={() => sorting.sortBy(column)}
      >
        {label}
        {active && <span aria-hidden="true">{sorting.descending ? ' ↓' : ' ↑'}</span>}
      </UnstyledButton>
    </Table.Th>
  );
}
