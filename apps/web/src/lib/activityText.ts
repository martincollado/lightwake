// SPDX-License-Identifier: AGPL-3.0-or-later
// The words of an activity row (DESIGN.md §6g · E79): the sentence, the link to the thing it is
// about and the detail line. Pure, so the language and the links are tested without a browser.
import type { ActivityItem } from './collab.ts';

export interface ActivityWords {
  sentences: Record<string, string>;
  /** «tú»: added after your own name, so the verb keeps the third person («Mateo (tú) guardó»). */
  you: string;
  someone: string;
  system: string;
  /** «el lienzo»: the audit calls a thread on an empty spot «canvas». */
  canvas: string;
  /** The role names of the workspace, for «como editor». */
  roles: Record<string, string>;
}

const fill = (template: string, vars: Record<string, string>) =>
  template.replace(/\{(\w+)\}/g, (m, k: string) => (k in vars ? (vars[k] ?? '') : m));

/** The name of what a row is about; an empty-canvas thread says «el lienzo», not the audit's «canvas». */
export function entityLabel(item: ActivityItem, words: Pick<ActivityWords, 'canvas'>): string {
  const raw = item.entity.label ?? item.detail.label ?? '';
  return item.entity.kind === 'thread' && raw === 'canvas' ? words.canvas : raw;
}

/** The sentence of a row, in the page's language: «Iker Sanz comentó en 1.2». */
export function activitySentence(
  item: ActivityItem,
  words: ActivityWords,
  meId: string | null,
  locale: 'es' | 'en',
): string {
  const template = words.sentences[item.action] ?? words.sentences.other ?? '{name}';
  const name = item.actor
    ? item.actor.member_id === meId
      ? `${item.actor.name} (${words.you})`
      : item.actor.name
    : item.via === 'system' || item.via === 'worker'
      ? words.system
      : words.someone;
  const cost = Number(item.detail.cost);
  const money = Number.isFinite(cost)
    ? new Intl.NumberFormat(locale, { style: 'currency', currency: 'USD' }).format(cost)
    : '';
  // the shot code sits in the audit target's tail (`slug/1.2`): the API already gives it as label
  const label = entityLabel(item, words);
  return fill(template, {
    name,
    label,
    codes: item.detail.codes ?? '',
    shot: item.detail.shot ?? '',
    who: item.detail.who ?? '',
    role: words.roles[item.detail.role ?? ''] ?? item.detail.role ?? '',
    cost: money,
  }).replace(/\s·\s*$/, '');
}

/** Where a row's entity pill leads, or null when it leads nowhere in particular. */
export function entityHref(item: ActivityItem, slug: string): string | null {
  const base = `/p/${encodeURIComponent(slug)}`;
  const { kind, ref } = item.entity;
  if (kind === 'shot' && ref) return `${base}/planos/${encodeURIComponent(ref)}`;
  if (kind === 'location') return `${base}/sitios`;
  if (kind === 'thread') return `${base}/lienzo`;
  if (kind === 'generation') return `${base}/gasto`;
  return base;
}

/**
 * The mono «CLAVE valor» pairs of a row and the quote of a comment. Only the keys the page has a
 * word for are shown (`keyNames`): the audit also stores plumbing and raw English keys, and a row
 * must never print those.
 */
export function activityDetail(
  item: ActivityItem,
  keyNames: Record<string, string>,
): {
  quote: string | null;
  pairs: { key: string; value: string }[];
} {
  const quote = item.detail.excerpt ? `«${item.detail.excerpt}»` : null;
  const pairs = Object.entries(item.detail)
    .filter(([k, v]) => k in keyNames && v !== '' && v !== 'None')
    .map(([key, value]) => ({ key: keyNames[key] ?? key, value }));
  return { quote, pairs };
}
