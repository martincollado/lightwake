// SPDX-License-Identifier: AGPL-3.0-or-later
// Where each page of the voice studio lives (E110), so Sonido, the studio's own switcher and its
// breadcrumb build the same links. Pure, so node tests load it without the React islands.

/** The pages of the studio. `takes`, `direction` and `room` are the tabs of the control room. */
export type Screen = 'reader' | 'takes' | 'direction' | 'room' | 'pase';
export type Space = 'cabin' | 'room' | 'pase';
export type RoomTab = 'tomas' | 'direccion' | 'equipo';

export const PATHS: Record<Screen, { path: string; tab?: RoomTab }> = {
  reader: { path: 'estudio' },
  takes: { path: 'estudio/sala', tab: 'tomas' },
  direction: { path: 'estudio/sala', tab: 'direccion' },
  room: { path: 'estudio/sala', tab: 'equipo' },
  pase: { path: 'estudio/pase' },
};

/** The three spaces in switcher order, and the page each one opens on. */
export const SPACES: readonly { space: Space; screen: Screen }[] = [
  { space: 'cabin', screen: 'reader' },
  { space: 'room', screen: 'takes' },
  { space: 'pase', screen: 'pase' },
];

/** `?take=` travels with every link so the three spaces agree on the cue; `tab` picks a section. */
export const studioHref = (slug: string, screen: Screen, take?: string | null) => {
  const { path, tab } = PATHS[screen];
  const query = new URLSearchParams();
  if (take) query.set('take', take);
  if (tab) query.set('tab', tab);
  const text = query.toString();
  return `/p/${encodeURIComponent(slug)}/${path}${text ? `?${text}` : ''}`;
};

/** The breadcrumb over every studio page: the project, then Sonido, where the studio opens from. */
export const studioCrumbs = (slug: string) => {
  const base = `/p/${encodeURIComponent(slug)}`;
  return { project: base, sound: `${base}/sonido` };
};
