// SPDX-License-Identifier: AGPL-3.0-or-later
// Deals a pasted script out to voice blocks: one paragraph per block, only into blocks without
// text. Pure, so the preview and the write are built from the same plan.

export interface ScriptBlock {
  code: string;
  text: string;
  updated_at?: string;
}

export interface Paragraph {
  /** The block a `V3:` / `V3.` prefix asks for. */
  target: number | null;
  text: string;
}

export type RowKind = 'fill' | 'new' | 'skipped';

export interface PlanRow {
  code: string;
  kind: RowKind;
  text: string;
  /** Why a paragraph is left out: the block has text, or an earlier paragraph took it. */
  reason?: 'has-text' | 'repeated';
}

export interface ScriptPlan {
  rows: PlanRow[];
  /** Blocks without text that no paragraph reached. */
  empty: string[];
  /** Blocks that already have text: never written. */
  locked: string[];
}

export interface VoiceBlockWrite {
  code: string;
  text: string;
  expected_updated_at?: string;
}

// `V3:` or `V3.` followed by a space; `V3.2` is a cue code and stays part of the text.
const PREFIX = /^v([1-9]\d{0,2})(?::|\.(?=\s|$))\s*/i;

/** Blank lines (also lines of only spaces) separate paragraphs; single breaks stay inside one. */
export function splitScript(script: string): Paragraph[] {
  return script
    .replace(/\r\n?/g, '\n')
    .split(/\n\s*\n/)
    .flatMap((chunk) => {
      const trimmed = chunk.replace(/[^\S\n]+$/gm, '').trim();
      const prefix = PREFIX.exec(trimmed);
      const text = prefix ? trimmed.slice(prefix[0].length) : trimmed;
      return text ? [{ target: prefix ? Number(prefix[1]) : null, text }] : [];
    });
}

const orderOf = (code: string) => Number(code.slice(1));

export function planScript(script: string, blocks: readonly ScriptBlock[]): ScriptPlan {
  const byOrder = new Map(blocks.map((block) => [orderOf(block.code), block]));
  const paragraphs = splitScript(script);
  // Explicit targets are reserved first, so an unprefixed paragraph cannot take them.
  const reserved = new Set(paragraphs.flatMap((p) => (p.target === null ? [] : [p.target])));
  const free = [...byOrder]
    .filter(([order, block]) => !block.text.trim() && !reserved.has(order))
    .map(([order]) => order)
    .sort((a, b) => a - b);
  let next = Math.max(0, ...byOrder.keys()) + 1;
  const taken = new Set<number>();
  const rows: PlanRow[] = paragraphs.map(({ target, text }) => {
    let order = target ?? free.shift();
    if (order === undefined) {
      while (reserved.has(next)) next += 1;
      order = next++;
    }
    const block = byOrder.get(order);
    const code = `V${order}`;
    if (block?.text.trim()) return { code, text, kind: 'skipped', reason: 'has-text' };
    if (taken.has(order)) return { code, text, kind: 'skipped', reason: 'repeated' };
    taken.add(order);
    return { code, text, kind: block ? 'fill' : 'new' };
  });
  rows.sort((a, b) => orderOf(a.code) - orderOf(b.code));
  const sorted = [...byOrder].sort(([a], [b]) => a - b).map(([, block]) => block);
  return {
    rows,
    empty: sorted.filter((b) => !b.text.trim() && !taken.has(orderOf(b.code))).map((b) => b.code),
    locked: sorted.filter((b) => b.text.trim()).map((b) => b.code),
  };
}

/** The write: only `code` and `text`, plus the revision read for blocks that exist. */
export function scriptWrites(plan: ScriptPlan, blocks: readonly ScriptBlock[]): VoiceBlockWrite[] {
  const revision = new Map(blocks.map((b) => [b.code, b.updated_at]));
  return plan.rows
    .filter((row) => row.kind !== 'skipped')
    .map(({ code, text }) => {
      const updatedAt = revision.get(code);
      return updatedAt ? { code, text, expected_updated_at: updatedAt } : { code, text };
    });
}

/** Whether two plans would show (and write) the same thing. */
export function samePlan(a: ScriptPlan, b: ScriptPlan): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}
