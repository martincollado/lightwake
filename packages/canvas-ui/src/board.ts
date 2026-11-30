// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ProposalChange } from "./types";

/** What a whole-board proposal (E25) adds, counted from its changes. */
export interface BoardOverview {
  /** The angle was proposed. */
  vision: boolean;
  contrasts: number;
  parts: number;
  shots: number;
  places: number;
  /** Shots that carry a voice slot (no text). */
  voiceSlots: number;
  /** Target length: the project's, else where the last shot ends. */
  durationS: number | null;
}

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** A proposal is a «board» when it creates parts: that is what a sentence for an empty project does. */
export function isBoardProposal(changes: ProposalChange[]): boolean {
  return changes.some((c) => c.op === "create_part");
}

export function boardOverview(changes: ProposalChange[]): BoardOverview {
  let durationS: number | null = null;
  let lastEnd: number | null = null;
  let vision = false;
  let contrasts = 0;
  const out = { parts: 0, shots: 0, places: 0, voiceSlots: 0 };
  for (const c of changes) {
    if (c.op === "update_project") {
      vision = vision || typeof c.data.angle === "string";
      contrasts += Array.isArray(c.data.contrasts) ? c.data.contrasts.length : 0;
      durationS = num(c.data.target_duration_s) ?? durationS;
    } else if (c.op === "create_part") out.parts += 1;
    else if (c.op === "create_location") out.places += 1;
    else if (c.op === "upsert_shot") {
      out.shots += 1;
      if (typeof c.data.voice_block === "string") out.voiceSlots += 1;
      lastEnd = Math.max(lastEnd ?? 0, num(c.data.end_s) ?? 0) || lastEnd;
    }
  }
  return { vision, contrasts, ...out, durationS: durationS ?? lastEnd };
}
