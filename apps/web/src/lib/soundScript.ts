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
  /** The clips that sound (one per cue, punch-ins over the mother); silence between them is not said. */
  clips?: readonly { start_s: number; end_s: number; asset_id: string | null }[];
  /** The narrator that applies to the block: who speaks, never who wrote (ADR-058). */
  voice_narrator?: { name: string } | null;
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
  /** Where it sounds, merged and in order: the clips with audio, else the placed range. */
  spans: { start_s: number; end_s: number }[];
  sentences: ScriptSentence[];
}

function soundingSpans(v: ScriptBlockIn): { start_s: number; end_s: number }[] {
  const raw = (v.clips ?? [])
    .filter((c) => c.asset_id && c.end_s > c.start_s)
    .map((c) => ({ start_s: c.start_s, end_s: c.end_s }));
  if (raw.length === 0) return v.placed ? [{ ...v.placed }] : [];
  raw.sort((a, b) => a.start_s - b.start_s);
  const out = [raw[0] as { start_s: number; end_s: number }];
  for (const r of raw.slice(1)) {
    const top = out[out.length - 1] as { start_s: number; end_s: number };
    if (r.start_s <= top.end_s) top.end_s = Math.max(top.end_s, r.end_s);
    else out.push(r);
  }
  return out;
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
      const who = v.voice_narrator?.name ?? null;
      const spans = v.placed ? soundingSpans(v) : [];
      return { id: v.id, code: v.code, placed: v.placed, at, who, spans, sentences };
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
  const placed = blocks.filter((b) => b.spans.length > 0);
  const active = placed.find((b) => b.spans.some((r) => seconds >= r.start_s && seconds < r.end_s));
  if (active) {
    let total = 0;
    let said = 0;
    for (const r of active.spans) {
      total += r.end_s - r.start_s;
      said += Math.max(0, Math.min(seconds, r.end_s) - r.start_s);
    }
    const share = total > 0 ? said / total : 0;
    const index = active.sentences.findIndex((s) => share < s.to);
    return {
      active: active.id,
      sentence: index === -1 ? Math.max(0, active.sentences.length - 1) : index,
      focus: active.id,
    };
  }
  const first = (b: ScriptBlock) => (b.spans[0] as { start_s: number }).start_s;
  const end = (b: ScriptBlock) => (b.spans[b.spans.length - 1] as { end_s: number }).end_s;
  const next = placed.find((b) => first(b) > seconds);
  const last = [...placed].reverse().find((b) => end(b) <= seconds);
  return { active: null, sentence: 0, focus: next?.id ?? last?.id ?? null };
}

/** Whether a block is already said at `seconds` (drawn quieter than the ones to come). */
export function blockSaid(block: ScriptBlock, seconds: number): boolean {
  const last = block.spans[block.spans.length - 1];
  return last !== undefined && last.end_s <= seconds;
}
