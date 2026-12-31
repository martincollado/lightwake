// SPDX-License-Identifier: AGPL-3.0-or-later
// The shots list grouped by site: first what still has no site, one group per place it is written
// for, then everything that has one.
import type { Shot } from './types.ts';

export interface ShotGroup {
  key: string;
  kind: 'unsited' | 'sited';
  /** The place the shots are written for; null when they say none (or for the sited group). */
  label: string | null;
  shots: Shot[];
  /** Distinct sites of the sited group. */
  sites: number;
}

export function groupBySite(shots: readonly Shot[]): ShotGroup[] {
  const unsited = new Map<string, ShotGroup>();
  const sited: ShotGroup = { key: 'sited', kind: 'sited', label: null, shots: [], sites: 0 };
  const sites = new Set<string>();
  for (const shot of shots) {
    const [site] = shot.locations;
    if (site) {
      sited.shots.push(shot);
      sites.add(site);
      continue;
    }
    const key = `unsited:${shot.group ?? ''}`;
    const group = unsited.get(key);
    if (group) group.shots.push(shot);
    else
      unsited.set(key, {
        key,
        kind: 'unsited',
        label: shot.group || null,
        shots: [shot],
        sites: 0,
      });
  }
  sited.sites = sites.size;
  return [...unsited.values(), ...(sited.shots.length > 0 ? [sited] : [])];
}
