import { useState } from 'react';
import { Center, Text } from '@mantine/core';
import { api } from '../api';

export const dimensions = ({ width, height }: { width: number | null; height: number | null }) =>
  width && height ? `${width} × ${height}` : 'Size not known';

/** A cover's thumbnail, or words where there is none to show. */
export function CoverImage({ sha, alt, size }: { sha: string | null; alt: string; size: number }) {
  // The address that failed, so that another picture is tried afresh.
  const [failed, setFailed] = useState<string | null>(null);
  if (!sha || failed === sha) {
    return (
      <Center
        w={size}
        h={size}
        role="img"
        aria-label={`${alt}: no thumbnail`}
        bg="dark.5"
        style={{ borderRadius: 3, flexShrink: 0 }}
      >
        <Text fz={10} c="dimmed" ta="center" lh={1.1} aria-hidden="true">
          No thumbnail
        </Text>
      </Center>
    );
  }
  return (
    <img
      src={api.artworkUrl(sha)}
      alt={alt}
      width={size}
      height={size}
      onError={() => setFailed(sha)}
      style={{ borderRadius: 3, objectFit: 'contain', flexShrink: 0, verticalAlign: 'middle' }}
    />
  );
}
