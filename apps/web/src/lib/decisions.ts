// SPDX-License-Identifier: AGPL-3.0-or-later
// «What is left to decide» on the project overview: the pending lists and the chain items grouped
// into a few decisions, each solved in bulk somewhere. Computed from what the API already gives,
// and only from the keys named here: a key this web does not know is simply not a decision.
// Pure, so it is tested without a screen.
import type { Pending } from './types.ts';

export type Decision =
  | { kind: 'site'; n: number; places: { label: string; n: number }[] }
  | { kind: 'voice'; n: number; total: number }
  | { kind: 'script'; n: number; codes: string[] }
  | { kind: 'permits'; n: number; shots: number; first: string }
  | { kind: 'reality' | 'coords' | 'frames' | 'shoot'; n: number };

export interface DecisionInput {
  shots: readonly {
    code: string;
    group: string | null;
    permits: string[];
    shoot_status: string;
  }[];
  pending: Partial<Pending> | null;
  chain: {
    stages: { items: { key: string; params: Record<string, string | number> }[] }[];
  } | null;
  /** The voice of the audio view; null for a photo project or when it could not be read. */
  voices: readonly { alternative_of?: string | null; voice_narrator?: unknown }[] | null;
  shootFrom: string | null | undefined;
}

export interface Decisions {
  rows: Decision[];
  /** Shots still to shoot that are not a decision yet: the project has no shooting date. */
  later: number;
}

export function decisionsOf({
  shots,
  pending,
  chain,
  voices,
  shootFrom,
}: DecisionInput): Decisions {
  const rows: Decision[] = [];

  const noSite = new Set(pending?.no_site ?? []);
  if (noSite.size > 0) {
    const places = new Map<string, number>();
    for (const shot of shots) {
      if (noSite.has(shot.code) && shot.group) {
        places.set(shot.group, (places.get(shot.group) ?? 0) + 1);
      }
    }
    rows.push({
      kind: 'site',
      n: noSite.size,
      places: [...places].map(([label, n]) => ({ label, n })).sort((a, b) => b.n - a.n),
    });
  }

  // A narrator is missing only where the API says nobody voices a block; `undefined` says nothing.
  const own = (voices ?? []).filter((v) => !v.alternative_of);
  const silent = own.filter((v) => v.voice_narrator === null).length;
  if (silent > 0) rows.push({ kind: 'voice', n: silent, total: own.length });

  const codes = (chain?.stages ?? [])
    .flatMap((stage) => stage.items)
    .filter((item) => item.key === 'texts_voice_block_incomplete')
    .flatMap((item) => (item.params.code ? [String(item.params.code)] : []));
  if (codes.length > 0) rows.push({ kind: 'script', n: codes.length, codes });

  const permits = pending?.permits_not_requested ?? [];
  const [first] = permits;
  if (first !== undefined) {
    const wanted = new Set(permits);
    const blocked = shots.filter((shot) => shot.permits.some((p) => wanted.has(p))).length;
    rows.push({ kind: 'permits', n: permits.length, shots: blocked, first });
  }

  const count = (kind: 'reality' | 'coords' | 'frames', list: readonly string[] | undefined) => {
    if (list && list.length > 0) rows.push({ kind, n: list.length });
  };
  count('reality', pending?.to_check);
  count('coords', pending?.no_coords);
  count('frames', pending?.no_frame);

  // «Not shot» is not a decision until there is a day to shoot on.
  const unshot = shots.filter((shot) => shot.shoot_status === 'pending').length;
  if (unshot > 0 && shootFrom) rows.push({ kind: 'shoot', n: unshot });

  return { rows, later: shootFrom ? 0 : unshot };
}
