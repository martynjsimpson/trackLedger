// @vitest-environment jsdom
//
// useTableSort on its own. The catalogue and jobs pages exercise it through their
// tables; this pins the transition rule and the reset callback so a third caller
// gets the same behaviour without having to rediscover it.
import { act, renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { useTableSort } from '../../src/components/SortableHeader';

function setup(options: { initial?: string; initialDescending?: boolean } = {}) {
  const onSortChange = vi.fn();
  const view = renderHook(() =>
    useTableSort({ initial: options.initial ?? 'path', ...options, onSortChange }),
  );
  return { ...view, onSortChange };
}

describe('useTableSort', () => {
  it('starts on the given column, ascending unless told otherwise', () => {
    expect(setup().result.current).toMatchObject({ sort: 'path', descending: false });
    expect(setup({ initialDescending: true }).result.current.descending).toBe(true);
  });

  it('a new column starts descending', () => {
    const { result } = setup();
    act(() => result.current.sortBy('bitrate'));
    expect(result.current).toMatchObject({ sort: 'bitrate', descending: true });
  });

  it('choosing the active column flips its direction both ways', () => {
    const { result } = setup({ initial: 'path' });
    act(() => result.current.sortBy('path'));
    expect(result.current.descending).toBe(true);
    act(() => result.current.sortBy('path'));
    expect(result.current.descending).toBe(false);
  });

  it('toggleDirection flips direction without changing the column', () => {
    const { result } = setup({ initial: 'artist' });
    act(() => result.current.toggleDirection());
    expect(result.current).toMatchObject({ sort: 'artist', descending: true });
  });

  it('tells the caller on every change, so it can go back to page one', () => {
    const { result, onSortChange } = setup();
    act(() => result.current.sortBy('bitrate'));
    act(() => result.current.sortBy('bitrate'));
    act(() => result.current.toggleDirection());
    expect(onSortChange).toHaveBeenCalledTimes(3);
  });

  it('does not tell the caller when nothing was chosen', () => {
    const { onSortChange } = setup();
    expect(onSortChange).not.toHaveBeenCalled();
  });
});
