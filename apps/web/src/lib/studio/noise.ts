// SPDX-License-Identifier: AGPL-3.0-or-later
import { toDb } from './levels.ts';

/** Background noise floor: RMS of a silence recording, in dBFS (spec §6.4). */
export function noiseFloorDb(samples: Float32Array): number {
  if (samples.length === 0) return toDb(0);
  let sum = 0;
  for (let i = 0; i < samples.length; i++) {
    const v = samples[i] as number;
    sum += v * v;
  }
  return toDb(Math.sqrt(sum / samples.length));
}
