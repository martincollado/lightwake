// SPDX-License-Identifier: AGPL-3.0-or-later
// Which assistant screen a page is. Pages declare it explicitly when they know better (the shot
// sheet is `shot`); everything else derives from the sidebar section the layout already has.
import type { NavKey } from '../../lib/nav.ts';
import type { Screen } from './assistantModel.ts';

const BY_NAV: Record<NavKey, Screen> = {
  summary: 'project',
  activity: 'project',
  chain: 'project',
  canvas: 'canvas',
  montage: 'project',
  brief: 'project',
  shots: 'shots',
  sites: 'locations',
  day: 'project',
  sound: 'sound',
  texts: 'texts',
  permits: 'permits',
  projectSettings: 'project',
  export: 'export',
  delivery: 'export',
  spend: 'spend',
  settings: 'settings',
  references: 'settings',
  places: 'settings',
  craft: 'settings',
  gear: 'settings',
  help: 'settings',
};

export function screenFor(active: NavKey | undefined, hasProject: boolean): Screen {
  if (active) return BY_NAV[active];
  return hasProject ? 'project' : 'projects';
}
