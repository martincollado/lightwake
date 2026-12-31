// SPDX-License-Identifier: AGPL-3.0-or-later
// The same change on many shots, applied at once with its way back. Every action reads the project
// first and writes nothing if a chosen shot changed or is gone since the screen read it; only the
// field that changes is sent, so nothing else of a shot is copied over.
import { undoOf } from './shotSites.ts';
import type {
  DroppedSite,
  ProjectDoc,
  Reality,
  RealityStatus,
  ShootStatus,
  Shot,
  ShotGearLinks,
  ShotPatch,
  ShotPlaceBody,
  ShotsPlaceBody,
  ShotsPlaced,
  ShotsUndo,
  ShotsUndone,
} from './types.ts';

export interface BulkApi {
  project: (ref: string) => Promise<ProjectDoc>;
  putShots: (ref: string, shots: ShotPatch[]) => Promise<unknown>;
  putShotsPlace: (ref: string, body: ShotsPlaceBody) => Promise<ShotsPlaced>;
  setShotLocations: (ref: string, body: ShotsUndo) => Promise<ShotsUndone>;
  addShotsGear: (
    ref: string,
    body: { codes: string[]; item_ids: string[] },
  ) => Promise<{ added: ShotGearLinks[] }>;
  removeShotsGear: (ref: string, items: ShotGearLinks[]) => Promise<unknown>;
}

/** A chosen shot is not as the screen showed it: nothing was written. */
export class ChangedMeanwhile extends Error {
  constructor() {
    super('changed meanwhile');
    this.name = 'ChangedMeanwhile';
  }
}

export interface Applied {
  /** Shots the action really changed. */
  count: number;
  /** Sites that left the project because of it. */
  left?: DroppedSite[];
  undo: () => Promise<Undone>;
}

/** What an undo could not take back: `kept` is true when a copied site stays in the project. */
export interface Undone {
  kept: boolean;
}

type Action = Promise<Applied | null>;

const byCode = (doc: ProjectDoc) => new Map(doc.shots.map((shot) => [shot.code, shot]));

/** The chosen shots as they are now; throws if one is gone or was edited since it was shown. */
async function current(api: BulkApi, slug: string, shown: readonly Shot[]) {
  const doc = await api.project(slug);
  const now = byCode(doc);
  const shots = shown.map((seen) => {
    const shot = now.get(seen.code);
    if (!shot || (seen.updated_at && shot.updated_at !== seen.updated_at)) {
      throw new ChangedMeanwhile();
    }
    return shot;
  });
  return { doc, shots };
}

/**
 * One field of the shots batch (atomic and guarded server side). `next` answers undefined for a
 * shot that already has the value. Undo puts back what each shot had, only if it still has what
 * this action left.
 */
async function patchField<T>(
  api: BulkApi,
  slug: string,
  shown: readonly Shot[],
  read: (shot: Shot) => T,
  next: (shot: Shot) => T | undefined,
  patch: (value: T) => Omit<ShotPatch, 'code'>,
  same: (a: T, b: T) => boolean,
  canRestore: (doc: ProjectDoc, value: T) => boolean = () => true,
): Action {
  const { shots } = await current(api, slug, shown);
  const changes = shots.flatMap((shot) => {
    const value = next(shot);
    return value === undefined ? [] : [{ shot, before: read(shot), after: value }];
  });
  if (changes.length === 0) return null;
  const body = (code: string, value: T, updatedAt: string | undefined): ShotPatch => ({
    code,
    ...patch(value),
    ...(updatedAt ? { expected_updated_at: updatedAt } : {}),
  });
  await api.putShots(
    slug,
    changes.map((c) => body(c.shot.code, c.after, c.shot.updated_at)),
  );
  return {
    count: changes.length,
    undo: async () => {
      const doc = await api.project(slug);
      const now = byCode(doc);
      const back = changes.map((c) => {
        const shot = now.get(c.shot.code);
        if (!shot || !same(read(shot), c.after) || !canRestore(doc, c.before)) {
          throw new ChangedMeanwhile();
        }
        return body(c.shot.code, c.before, shot.updated_at);
      });
      await api.putShots(slug, back);
      return { kept: false };
    },
  };
}

const sameReality = (a: Reality, b: Reality) =>
  a.status === b.status && a.note === b.note && a.checked_on === b.checked_on;

/** The status of reality; each shot keeps its own note. A check carries the day it was made. */
export const setReality = (
  api: BulkApi,
  slug: string,
  shown: readonly Shot[],
  status: RealityStatus,
  today: string,
): Action =>
  patchField<Reality>(
    api,
    slug,
    shown,
    (shot) => shot.reality,
    (shot) =>
      shot.reality.status === status
        ? undefined
        : { status, note: shot.reality.note, checked_on: status === 'to_check' ? null : today },
    (reality) => ({ reality }),
    sameReality,
  );

export const setShootStatus = (
  api: BulkApi,
  slug: string,
  shown: readonly Shot[],
  status: ShootStatus,
): Action =>
  patchField<ShootStatus>(
    api,
    slug,
    shown,
    (shot) => shot.shoot_status,
    (shot) => (shot.shoot_status === status ? undefined : status),
    (shoot_status) => ({ shoot_status }),
    (a, b) => a === b,
  );

const sameSet = (a: readonly string[], b: readonly string[]) =>
  a.length === b.length && a.every((x) => b.includes(x));

/** Adds one of the project's permits to the shots; their other permits stay. */
export const addPermit = (
  api: BulkApi,
  slug: string,
  shown: readonly Shot[],
  entity: string,
): Action =>
  patchField<string[]>(
    api,
    slug,
    shown,
    (shot) => shot.permits,
    (shot) => (shot.permits.includes(entity) ? undefined : [...shot.permits, entity]),
    (permits) => ({ permits }),
    sameSet,
    // a permit deleted meanwhile would be created again by name
    (doc, permits) => permits.every((p) => doc.permits.some((x) => x.entity === p)),
  );

/** The same site as the primary one of every shot. */
export async function putSite(
  api: BulkApi,
  slug: string,
  shown: readonly Shot[],
  site: ShotPlaceBody,
): Action {
  await current(api, slug, shown);
  const out = await api.putShotsPlace(slug, { ...site, codes: shown.map((s) => s.code) });
  const back = undoOf(out);
  if (!back) return null;
  return {
    count: out.previous.length,
    left: out.dropped_sites,
    undo: async () => {
      const undone = await api.setShotLocations(slug, back);
      return { kept: undone.kept.length > 0 };
    },
  };
}

export async function addGear(
  api: BulkApi,
  slug: string,
  shown: readonly Shot[],
  itemIds: string[],
): Action {
  await current(api, slug, shown);
  const { added } = await api.addShotsGear(slug, {
    codes: shown.map((s) => s.code),
    item_ids: itemIds,
  });
  if (added.length === 0) return null;
  return {
    count: added.length,
    undo: async () => {
      await api.removeShotsGear(slug, added);
      return { kept: false };
    },
  };
}
