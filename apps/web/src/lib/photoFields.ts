// SPDX-License-Identifier: AGPL-3.0-or-later
// Photo-only shot fields (ADR-007): orientation, takes and the delivery target. Pure helpers.
import type { DeliveryTarget, Orientation, Shot } from './types.ts';

export const TAKES_MIN = 1;
export const TAKES_MAX = 99;

/** Takes: a whole number 1 to 99, or null when the field is empty or out of range. */
export function parseTakes(value: string): number | null {
  const text = value.trim();
  const n = Number(text);
  return text !== '' && Number.isInteger(n) && n >= TAKES_MIN && n <= TAKES_MAX ? n : null;
}

export interface PhotoLabels {
  orientation: string;
  takes: string;
  delivery: string;
  orientations: Record<Orientation, string>;
  targets: Record<DeliveryTarget, string>;
}

type PhotoShot = Pick<Shot, 'orientation' | 'takes_target' | 'delivery_target' | 'delivery'>;

/** The photo-only rows of a shot as [label, value]; the ones not set are left out. */
export function photoRows(shot: PhotoShot, labels: PhotoLabels): [string, string][] {
  const target = shot.delivery_target ? labels.targets[shot.delivery_target] : '';
  const delivery = [target, shot.delivery ?? ''].filter(Boolean).join(' · ');
  const rows: [string, string][] = [
    [labels.orientation, shot.orientation ? labels.orientations[shot.orientation] : ''],
    [labels.takes, shot.takes_target == null ? '' : String(shot.takes_target)],
    [labels.delivery, delivery],
  ];
  return rows.filter(([, value]) => value !== '');
}
