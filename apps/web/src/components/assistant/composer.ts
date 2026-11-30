// SPDX-License-Identifier: AGPL-3.0-or-later
// The composer's pure rules: slash commands, @-mentions, keyboard intent and the size of the box.
// Nothing here sends anything: a slash command or a chip only fills the composer, and the message
// leaves on an explicit Enter or click. The server takes 2000 characters and 10 mentions of 80
// characters; everything here stays under that so a message is never refused for its shape.
import type { Messages } from '../../lib/i18n/index.ts';
import type { MentionSources } from './assistantClient.ts';
import {
  MAX_MENTION_REF,
  MAX_MENTIONS,
  MAX_TEXT_CHARS,
  type Mention,
  type MentionKind,
  type Specialist,
} from './assistantModel.ts';

type Copy = Messages['assistant'];

// ---------------------------------------------------------------------------------------------
// Slash commands
// ---------------------------------------------------------------------------------------------

/** Which specialists offer each command; `null` is all of them. The words live in the catalogue. */
export const SLASH_COMMANDS = [
  { id: 'review', specialists: null },
  { id: 'summary', specialists: null },
  { id: 'proposeShots', specialists: ['director', 'writer'] },
  { id: 'orderLight', specialists: ['director', 'location_scout', 'first_ad'] },
  { id: 'pending', specialists: ['director', 'location_scout', 'first_ad'] },
  { id: 'voice', specialists: ['writer', 'sound_editor'] },
  { id: 'sound', specialists: ['sound_editor'] },
  { id: 'budget', specialists: ['art_director'] },
  { id: 'prompts', specialists: ['art_director'] },
] as const satisfies readonly { id: string; specialists: readonly Specialist[] | null }[];

export type SlashId = (typeof SLASH_COMMANDS)[number]['id'];

export interface SlashItem {
  id: SlashId;
  /** What is typed after the slash, in the language of the page. */
  command: string;
  label: string;
  prompt: string;
}

/** The commands of one specialist, with their words. */
export function slashItems(copy: Copy['chat']['slash'], specialist: Specialist): SlashItem[] {
  return SLASH_COMMANDS.filter(
    (c) => c.specialists === null || (c.specialists as readonly Specialist[]).includes(specialist),
  ).map((c) => ({ id: c.id, ...copy.items[c.id] }));
}

const SLASH_OPEN = /^\/([\p{L}\p{N}_-]*)$/u;
const SLASH_TYPED = /^\/([\p{L}\p{N}_-]+)\s+([\s\S]*)$/u;

/** The menu is open while the whole draft is `/` plus a word being typed. */
export function parseSlash(draft: string): { query: string } | null {
  const match = SLASH_OPEN.exec(draft);
  return match ? { query: match[1] as string } : null;
}

const fold = (value: string): string => value.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();

/** Commands whose name starts with the query first, then those that contain it in name or label. */
export function filterSlash(items: SlashItem[], query: string): SlashItem[] {
  const q = fold(query);
  if (!q) return items;
  const starts = items.filter((i) => fold(i.command).startsWith(q));
  const contains = items.filter(
    (i) => !starts.includes(i) && (fold(i.command).includes(q) || fold(i.label).includes(q)),
  );
  return [...starts, ...contains];
}

/** The prompt of a command followed by what was typed after it, never past the server's limit. */
export function expandSlash(item: SlashItem, rest = ''): string {
  const extra = rest.trim();
  const text = extra ? `${item.prompt}\n\n${extra}` : item.prompt;
  return text.slice(0, MAX_TEXT_CHARS);
}

/** `/revisar la luz` typed in full (the menu was dismissed): the expanded prompt, else the draft. */
export function expandTypedSlash(draft: string, items: SlashItem[]): string {
  const alone = SLASH_OPEN.exec(draft);
  const typed = SLASH_TYPED.exec(draft);
  const word = alone ? (alone[1] as string) : typed ? (typed[1] as string) : null;
  if (!word) return draft;
  const item = items.find((i) => fold(i.command) === fold(word));
  return item ? expandSlash(item, typed ? (typed[2] as string) : '') : draft;
}

// ---------------------------------------------------------------------------------------------
// @-mentions
// ---------------------------------------------------------------------------------------------

export interface MentionOption {
  kind: MentionKind;
  /** What is sent: a code, a name or an id. 1..80 characters. */
  ref: string;
  label: string;
  /** A second, quieter line (the shot's description, a person's role). */
  hint: string | null;
}

/** The `@query` the caret is in the middle of, or null. */
export interface MentionTrigger {
  start: number;
  end: number;
  query: string;
}

/** `@` opens the menu at the start of the text or after a space; the query has no spaces. */
export function parseMentionTrigger(draft: string, caret: number): MentionTrigger | null {
  const before = draft.slice(0, caret);
  const match = /(^|\s)@([^\s@]{0,40})$/u.exec(before);
  if (!match) return null;
  const query = match[2] as string;
  return { start: caret - query.length - 1, end: caret, query };
}

/** The draft without the `@query` the user was typing (the chip carries it now). */
export function removeMentionTrigger(
  draft: string,
  trigger: MentionTrigger,
): { text: string; caret: number } {
  const text = `${draft.slice(0, trigger.start)}${draft.slice(trigger.end)}`.replace(/ {2,}/g, ' ');
  return { text, caret: Math.min(trigger.start, text.length) };
}

const clip = (value: string, max: number): string =>
  value.length > max ? `${value.slice(0, max - 1)}…` : value;

/** The ref of a mention, or null when it does not fit 80 characters and there is no shorter id. */
function refOf(primary: string, fallback?: string): string | null {
  if (primary.length >= 1 && primary.length <= MAX_MENTION_REF) return primary;
  if (fallback && fallback.length <= MAX_MENTION_REF) return fallback;
  return null;
}

/** Everything `@` can offer, in the order the kinds are listed. Anything that cannot be a valid ref is left out. */
export function buildMentionOptions(sources: MentionSources): MentionOption[] {
  const out: MentionOption[] = [];
  const add = (kind: MentionKind, ref: string | null, label: string, hint: string | null) => {
    if (ref) out.push({ kind, ref, label: clip(label, 60), hint: hint ? clip(hint, 70) : null });
  };
  for (const s of sources.shots) add('shot', refOf(s.code), s.code, s.what);
  for (const p of sources.parts) add('part', refOf(String(p.order)), p.name, String(p.order));
  for (const s of sources.sites) add('site', refOf(s.name), s.name, null);
  for (const p of sources.permits) add('permit', refOf(p.entity), p.entity, null);
  for (const v of sources.voiceBlocks) add('voice_block', refOf(v.code), v.code, v.text);
  for (const p of sources.people) add('person', refOf(p.name), p.name, p.role);
  for (const r of sources.references) add('reference', refOf(r.title, r.id), r.title, null);
  for (const g of sources.gear) add('gear', refOf(g.name, g.id), g.name, null);
  return out;
}

/** Options matching the query: label or hint starting with it first, then containing it. */
export function filterMentions(
  options: MentionOption[],
  query: string,
  limit = 8,
): MentionOption[] {
  const q = fold(query);
  if (!q) return options.slice(0, limit);
  const starts: MentionOption[] = [];
  const contains: MentionOption[] = [];
  for (const o of options) {
    const label = fold(o.label);
    if (label.startsWith(q)) starts.push(o);
    else if (label.includes(q) || fold(o.hint ?? '').includes(q) || fold(o.kind).includes(q)) {
      contains.push(o);
    }
    if (starts.length >= limit) break;
  }
  return [...starts, ...contains].slice(0, limit);
}

export const sameMention = (a: Pick<Mention, 'kind' | 'ref'>, b: Pick<Mention, 'kind' | 'ref'>) =>
  a.kind === b.kind && a.ref.toLowerCase() === b.ref.toLowerCase();

/** Adds a chip unless it is a duplicate or there are already ten. */
export function addMention(chips: Mention[], option: MentionOption): Mention[] {
  const chip: Mention = { kind: option.kind, ref: option.ref, label: option.label };
  if (chips.length >= MAX_MENTIONS || chips.some((c) => sameMention(c, chip))) return chips;
  return [...chips, chip];
}

export const removeMention = (chips: Mention[], chip: Mention): Mention[] =>
  chips.filter((c) => !sameMention(c, chip));

// ---------------------------------------------------------------------------------------------
// Keys, counter and size
// ---------------------------------------------------------------------------------------------

export interface EnterLike {
  key: string;
  shiftKey: boolean;
  altKey?: boolean;
  isComposing?: boolean;
}

/** Enter sends, Shift+Enter is a new line; ⌘/Ctrl+Enter also sends. Never while composing (IME). */
export function isSendKey(event: EnterLike): boolean {
  return event.key === 'Enter' && !event.isComposing && !event.shiftKey && !event.altKey;
}

export type MenuKeyResult =
  | { type: 'move'; index: number }
  | { type: 'accept' }
  | { type: 'close' }
  | null;

/** Up and Down move through the open menu (wrapping), Enter and Tab accept, Escape closes. */
export function menuKey(key: string, index: number, length: number): MenuKeyResult {
  if (length <= 0) return key === 'Escape' ? { type: 'close' } : null;
  switch (key) {
    case 'ArrowDown':
      return { type: 'move', index: (index + 1) % length };
    case 'ArrowUp':
      return { type: 'move', index: (index - 1 + length) % length };
    case 'Enter':
    case 'Tab':
      return { type: 'accept' };
    case 'Escape':
      return { type: 'close' };
    default:
      return null;
  }
}

export type CounterState = 'ok' | 'near' | 'over';

/** The character counter turns to a warning at 90 % and to an error at the limit. */
export function counterState(length: number): CounterState {
  if (length > MAX_TEXT_CHARS) return 'over';
  return length >= MAX_TEXT_CHARS * 0.9 ? 'near' : 'ok';
}

export const COMPOSER_MIN_HEIGHT = 44;

/** The box grows with its text up to 40 % of the panel, then scrolls. */
export function composerHeight(contentHeight: number, panelHeight: number): number {
  const max = Math.max(COMPOSER_MIN_HEIGHT, Math.floor(panelHeight * 0.4));
  return Math.min(max, Math.max(COMPOSER_MIN_HEIGHT, Math.ceil(contentHeight)));
}
