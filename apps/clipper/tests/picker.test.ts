// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from 'vitest';
import type { TargetProject, TargetShot } from '../src/lib/api';
import { dataUrlToBlob, isUploadable } from '../src/lib/image';
import { fold, visibleProjects } from '../src/lib/picker';

const faro: TargetProject = { id: 'p1', slug: 'faro', title: 'Faro de invierno', kind: 'short' };
const marea: TargetProject = { id: 'p2', slug: 'marea', title: 'Marea baja', kind: 'example' };
const shots: TargetShot[] = [
  { id: 's1', code: '2.3', part: 'Muelle', label: 'Ana mira el faro desde el muelle' },
  { id: 's2', code: '2.4', part: 'Muelle', label: 'La lámpara se enciende' },
];

describe('visibleProjects', () => {
  it('lists every project and expands only the chosen one', () => {
    const out = visibleProjects([faro, marea], { p1: shots }, 'p1', '');
    expect(out.map((p) => p.project.id)).toEqual(['p1', 'p2']);
    expect(out[0]?.shots).toEqual(shots);
    expect(out[1]?.shots).toBeNull();
  });

  it('filters by title without accents or case', () => {
    expect(visibleProjects([faro, marea], {}, null, 'MAREA').map((p) => p.project.id)).toEqual([
      'p2',
    ]);
    expect(fold('Lámpara')).toBe('lampara');
  });

  it('finds a shot in an already-loaded project and opens that project', () => {
    const out = visibleProjects([faro, marea], { p1: shots }, null, 'lampara');
    expect(out).toHaveLength(1);
    expect(out[0]?.shots?.map((s) => s.id)).toEqual(['s2']);
  });

  it('shows all shots when the project title matches', () => {
    const out = visibleProjects([faro], { p1: shots }, 'p1', 'faro');
    expect(out[0]?.shots).toEqual(shots);
  });

  it('cannot find shots of a project whose shots were never loaded', () => {
    expect(visibleProjects([faro], {}, null, '2.3')).toEqual([]);
  });
});

describe('image helpers', () => {
  it('decodes a base64 data URL into a typed blob', async () => {
    const blob = dataUrlToBlob(`data:image/png;base64,${btoa('abc')}`);
    expect(blob.type).toBe('image/png');
    expect(await blob.text()).toBe('abc');
    expect(() => dataUrlToBlob('nope')).toThrow();
  });

  it('accepts only the types the server accepts', () => {
    expect(isUploadable('image/webp')).toBe(true);
    for (const mime of ['image/gif', 'image/avif', 'image/svg+xml']) {
      expect(isUploadable(mime), mime).toBe(false);
    }
  });
});
