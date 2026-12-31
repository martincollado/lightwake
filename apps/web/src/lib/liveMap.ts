// SPDX-License-Identifier: AGPL-3.0-or-later
// Which live events matter to which page. The API names the KIND of change (ids only); every
// screen decides here whether that kind changes anything it shows.
import type { NavKey } from './nav.ts';

export const LIVE_KINDS = [
  'canvas',
  'shots',
  'parts',
  'locations',
  'permits',
  'people',
  'documents',
  'voice',
  'music',
  'cues',
  'mix',
  'takes',
  'frames',
  'references',
  'snapshots',
  'proposals',
  'generations',
  'exports',
  'share',
  'gear',
  'project',
  'checklist',
  'brief',
  'comments',
  'notification',
] as const;
export type LiveKind = (typeof LIVE_KINDS)[number];

/** Rows the whole project is built from: a change to any of them touches most screens. */
const ROWS: readonly LiveKind[] = [
  'shots',
  'parts',
  'locations',
  'permits',
  'people',
  'documents',
  'voice',
  'music',
  'cues',
  'mix',
  'takes',
  'frames',
  'gear',
  'project',
  'checklist',
  'snapshots',
  'proposals',
];

/** What each server-rendered page shows. A restore (`snapshots`) and the project itself touch all. */
const BASE: readonly LiveKind[] = ['snapshots', 'project'];
export const PAGE_KINDS: Record<NavKey, readonly LiveKind[]> = {
  summary: [...ROWS, 'comments'],
  activity: [...ROWS, 'comments', 'generations'],
  chain: [...ROWS, 'generations', 'exports'],
  canvas: [...ROWS, 'canvas', 'brief'],
  montage: [...BASE, 'takes', 'shots', 'frames', 'exports'],
  brief: [...BASE, 'brief', 'references', 'proposals'],
  shots: [
    ...BASE,
    'shots',
    'parts',
    'locations',
    'permits',
    'frames',
    'gear',
    'voice',
    'references',
    'proposals',
  ],
  sites: [...BASE, 'locations', 'shots', 'permits', 'references', 'proposals'],
  day: [...BASE, 'shots', 'locations', 'gear', 'proposals'],
  sound: [...BASE, 'voice', 'music', 'cues', 'mix', 'shots', 'takes', 'proposals'],
  texts: [...BASE, 'voice', 'documents', 'shots', 'proposals'],
  permits: [...BASE, 'permits', 'shots', 'parts', 'people', 'checklist', 'gear', 'proposals'],
  projectSettings: BASE,
  export: [...BASE, 'exports', 'shots', 'frames', 'share', 'proposals'],
  delivery: [...BASE, 'exports', 'shots', 'frames', 'share'],
  spend: [...BASE, 'generations'],
  settings: [],
  references: ['references'],
  places: [],
  craft: [],
  gear: ['gear'],
  help: [],
};

export interface LiveEventLike {
  kind: string;
  by: string | null;
  via: string | null;
}

/** True when `event` changes something `page` shows. */
export function affects(page: NavKey | undefined, kind: string): boolean {
  if (!page) return false;
  return (PAGE_KINDS[page] as readonly string[]).includes(kind);
}

/**
 * Whether an event should raise the «there are changes» pill for this person: only for what
 * ANOTHER actor did (their own web edits already update the page they are on). The MCP, the worker
 * and another person all count, even when the MCP acts under the same user.
 */
export function isOthers(event: LiveEventLike, meUser: string | null): boolean {
  if (event.via === 'web' || event.via === null) return event.by !== meUser;
  return true;
}

/**
 * The queries an island refetches for an event kind: islands register interest by area and the
 * hook calls them back. Areas are the names the islands already use for their data.
 */
export type LiveArea =
  | 'canvas'
  | 'brief'
  | 'shot'
  | 'sites'
  | 'references'
  | 'proposals'
  | 'frames'
  | 'studio'
  | 'spend'
  | 'shotsTable'
  | 'sitesMap'
  | 'comments'
  | 'notifications'
  | 'preparation'
  | 'findings';

const AREA_KINDS: Record<LiveArea, readonly LiveKind[]> = {
  brief: ['brief', 'snapshots'],
  canvas: [
    'canvas',
    'brief',
    'shots',
    'parts',
    'locations',
    'permits',
    'documents',
    'voice',
    'snapshots',
    'proposals',
    'project',
  ],
  shot: [
    'shots',
    'gear',
    'frames',
    'locations',
    'permits',
    'voice',
    'snapshots',
    'proposals',
    'references',
  ],
  sites: ['locations', 'shots', 'permits', 'references', 'snapshots', 'proposals'],
  references: ['references'],
  proposals: ['proposals', 'snapshots'],
  frames: ['frames', 'generations', 'shots', 'snapshots'],
  studio: ['voice', 'cues', 'takes', 'shots', 'snapshots', 'mix', 'music', 'documents'],
  spend: ['generations'],
  // the shots table (planos): shots with their parts, sites, permits, frames, gear and voice
  shotsTable: [
    'shots',
    'parts',
    'locations',
    'permits',
    'frames',
    'gear',
    'voice',
    'references',
    'proposals',
    'snapshots',
  ],
  // the sites map and list (sitios)
  sitesMap: ['locations', 'shots', 'permits', 'references', 'snapshots', 'proposals'],
  // a thread is archived when its row goes and comes back with a restore
  comments: [
    'comments',
    'shots',
    'locations',
    'permits',
    'parts',
    'documents',
    'people',
    'snapshots',
  ],
  // the bell: its own per-person event, and a spend decision settles the requests
  notifications: ['notification', 'generations'],
  // the Preparation screen: dates, permits, people and lists, with the shots they hang from
  preparation: [
    'permits',
    'people',
    'checklist',
    'shots',
    'parts',
    'gear',
    'project',
    'snapshots',
    'proposals',
  ],
  // what the assistant's rules read: its notices and the pills on the rows
  findings: [
    'shots',
    'parts',
    'locations',
    'permits',
    'people',
    'voice',
    'cues',
    'mix',
    'music',
    'takes',
    'frames',
    'gear',
    'references',
    'project',
    'checklist',
    'brief',
    'proposals',
    'snapshots',
  ],
};

export function areaAffected(area: LiveArea, kind: string): boolean {
  return (AREA_KINDS[area] as readonly string[]).includes(kind);
}

/**
 * Pages that redraw by themselves: their island refetches on every live event of its area, so the
 * «Hay cambios» pill would only ask to refresh what is already on screen. The canvas is one.
 */
const REDRAWN_LIVE: Partial<Record<NavKey, LiveArea>> = {
  canvas: 'canvas',
  permits: 'preparation',
};

/**
 * Whether a live event should raise the pill on this page: it changes something the page shows
 * (`affects`) and the page does not already redraw it in place (`REDRAWN_LIVE`).
 */
export function raisesPill(page: NavKey | undefined, kind: string): boolean {
  if (!affects(page, kind)) return false;
  const area = page ? REDRAWN_LIVE[page] : undefined;
  return !(area && areaAffected(area, kind));
}

/** Collapses a burst of events into one refresh per area (a 120-shot import is one reload). */
export function createCoalescer(
  run: (areas: ReadonlySet<LiveArea>) => void,
  windowMs: number,
  timers: {
    set: (fn: () => void, ms: number) => unknown;
    clear: (h: unknown) => void;
  } = {
    set: (fn, ms) => setTimeout(fn, ms),
    clear: (h) => clearTimeout(h as ReturnType<typeof setTimeout>),
  },
): { add(kind: string, interest: readonly LiveArea[]): void; cancel(): void } {
  const pending = new Set<LiveArea>();
  let handle: unknown = null;
  return {
    add(kind, interest) {
      let any = false;
      for (const area of interest) {
        if (areaAffected(area, kind)) {
          pending.add(area);
          any = true;
        }
      }
      if (!any || handle !== null) return;
      handle = timers.set(() => {
        handle = null;
        const out = new Set(pending);
        pending.clear();
        run(out);
      }, windowMs);
    },
    cancel() {
      if (handle !== null) timers.clear(handle);
      handle = null;
      pending.clear();
    },
  };
}

/** What an island that can fetch its own data again tells the page (see `LiveClient.registerRefresher`). */
export interface RefresherLike {
  areas: readonly LiveArea[];
}

/**
 * Which registered refreshers answer to the pill's «Actualizar», or null when the page must reload.
 * Every pending kind has to be shown by at least one island: a kind nobody refetches (the project
 * itself in the header, or any page that is only server-rendered) means a full reload. With no
 * kinds (a gap after a reconnection: nobody knows what changed) every island refetches.
 */
export function pickRefreshers<T extends RefresherLike>(
  kinds: readonly string[],
  registered: readonly T[],
): T[] | null {
  if (registered.length === 0) return null;
  if (kinds.length === 0) return [...registered];
  const picked = new Set<T>();
  for (const kind of kinds) {
    const covering = registered.filter((r) => r.areas.some((area) => areaAffected(area, kind)));
    if (covering.length === 0) return null;
    for (const r of covering) picked.add(r);
  }
  return [...picked];
}
