// SPDX-License-Identifier: AGPL-3.0-or-later
// Sound page · the voice script beside the animatic monitor (E110j): the blocks in timeline order,
// which one is under the playhead, and which sentence of it is being said. Takes carry no word
// timings, so the sentence is placed by its share of the block's characters: close enough to read
// along, and it never runs ahead of the block itself.

export interface ScriptBlockIn {
  id: string;
  code: string;
  text: string;
  placed: { start_s: number; end_s: number } | null;
  /** Where the block goes on the timeline, with or without a take (orders and jumps). */
  hole?: { start_s: number; end_s: number } | null;
  alternative_of: string | null;
  author?: string | null;
  narrator?: { name: string } | null;
}

export interface ScriptSentence {
  text: string;
  /** Share of the block's spoken time where this sentence starts and ends (0..1). */
  from: number;
  to: number;
}

export interface ScriptBlock {
  id: string;
  code: string;
  placed: { start_s: number; end_s: number } | null;
  /** The spot to jump to: where it is placed, else its hole, else nowhere. */
  at: number | null;
  who: string | null;
  sentences: ScriptSentence[];
}

/** Splits on sentence ends (., !, ?, …, and the closing quotes after them), keeping the marks. */
export function splitSentences(text: string): string[] {
  const clean = text.replace(/\s+/g, ' ').trim();
  if (!clean) return [];
  const parts = clean.match(/[^.!?…]+(?:[.!?…]+["»”’)]*|$)/g) ?? [clean];
  return parts.map((p) => p.trim()).filter(Boolean);
}

/**
 * The script to show: alternatives are left out (they are another reading of a block already
 * listed), blocks by where they go on the timeline (placed, else their hole), then the rest by code.
 */
export function scriptBlocks(voice: readonly ScriptBlockIn[]): ScriptBlock[] {
  return voice
    .filter((v) => !v.alternative_of && v.text.trim() !== '')
    .map((v) => {
      const parts = splitSentences(v.text);
      const total = parts.reduce((n, p) => n + p.length, 0) || 1;
      let chars = 0;
      const sentences = parts.map((p) => {
        const from = chars / total;
        chars += p.length;
        return { text: p, from, to: chars / total };
      });
      const at = v.placed?.start_s ?? v.hole?.start_s ?? null;
      const who = v.narrator?.name ?? v.author ?? null;
      return { id: v.id, code: v.code, placed: v.placed, at, who, sentences };
    })
    .sort((a, b) => {
      if (a.at !== null && b.at !== null) return a.at - b.at;
      if (a.at !== null) return -1;
      if (b.at !== null) return 1;
      return a.code.localeCompare(b.code, undefined, { numeric: true });
    });
}

export interface ScriptPosition {
  /** The block being said, or null in a gap. */
  active: string | null;
  /** The sentence index in the active block. */
  sentence: number;
  /** The block to keep in view: the active one, else the next to come, else the last said. */
  focus: string | null;
}

export function scriptPosition(blocks: readonly ScriptBlock[], seconds: number): ScriptPosition {
  const placed = blocks.filter((b) => b.placed);
  const active = placed.find(
    (b) => b.placed && seconds >= b.placed.start_s && seconds < b.placed.end_s,
  );
  if (active?.placed) {
    const span = active.placed.end_s - active.placed.start_s;
    const share = span > 0 ? (seconds - active.placed.start_s) / span : 0;
    const index = active.sentences.findIndex((s) => share < s.to);
    return {
      active: active.id,
      sentence: index === -1 ? Math.max(0, active.sentences.length - 1) : index,
      focus: active.id,
    };
  }
  const next = placed.find((b) => b.placed && b.placed.start_s > seconds);
  const last = [...placed].reverse().find((b) => b.placed && b.placed.end_s <= seconds);
  return { active: null, sentence: 0, focus: next?.id ?? last?.id ?? null };
}

/** Whether a block is already said at `seconds` (drawn quieter than the ones to come). */
export function blockSaid(block: ScriptBlock, seconds: number): boolean {
  return block.placed !== null && block.placed.end_s <= seconds;
}
