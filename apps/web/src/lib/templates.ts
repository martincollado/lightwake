// SPDX-License-Identifier: AGPL-3.0-or-later
// Project templates (ADR-043, DESIGN.md §6j): the gallery's pure rules. `structure` (the parts with
// their times, shot counts and a colour key) draws the real bars; an API without it falls back to
// an even row of bars drawn from the counts.
import type { ProjectKind } from './types.ts';

export const BLANK_ID = 'blank';

/** One part of a template, as `GET /v1/templates` lists it. Times are null on photo templates. */
export interface TemplatePart {
  order: number;
  name: string;
  start_s: number | null;
  end_s: number | null;
  shots: number;
  tone: string;
}

/** One entry of `GET /v1/templates`. */
export interface TemplateEntry {
  id: string;
  kind: ProjectKind;
  name: string;
  description: string;
  language: string;
  parts: number;
  shots: number;
  duration_hint_s: number | null;
  structure?: TemplatePart[];
}

/** The body of `POST /v1/projects/from-template` options (`TemplateOptions` in the domain). */
export interface TemplateOptionsBody {
  example_shots: boolean;
  voice_texts: boolean;
  checklists: boolean;
  brief: boolean;
  criteria: boolean;
}

export type TemplateFilter = 'all' | 'video' | 'photo';
export const TEMPLATE_FILTERS: readonly TemplateFilter[] = ['all', 'video', 'photo'];

/** The «what it brings» boxes. The canvas layout is always applied, so it has no box state. */
export interface TemplateChoices {
  brief: boolean;
  examples: boolean;
  criteria: boolean;
  checklists: boolean;
  voice: boolean;
}

/** Voice texts are off by default (E93b); everything else comes on. */
export const DEFAULT_CHOICES: TemplateChoices = {
  brief: true,
  examples: true,
  criteria: true,
  checklists: true,
  voice: false,
};

/** The backend defaults voice texts ON, so every flag is always sent explicitly. */
export function toOptions(choices: TemplateChoices): TemplateOptionsBody {
  return {
    example_shots: choices.examples,
    // The backend drops the voice blocks together with the example shots.
    voice_texts: choices.examples && choices.voice,
    checklists: choices.checklists,
    brief: choices.brief,
    criteria: choices.criteria,
  };
}

/** The gallery tiles (the blank entry is its own tile) and the blank entry. */
export function splitCatalogue(list: readonly TemplateEntry[]): {
  blank: TemplateEntry | null;
  templates: TemplateEntry[];
} {
  return {
    blank: list.find((entry) => entry.id === BLANK_ID) ?? null,
    templates: list.filter((entry) => entry.id !== BLANK_ID),
  };
}

export function filterTemplates(
  templates: readonly TemplateEntry[],
  filter: TemplateFilter,
): TemplateEntry[] {
  return filter === 'all' ? [...templates] : templates.filter((entry) => entry.kind === filter);
}

/** The id to keep selected after a filter: the current one while visible, else the first. */
export function selectionAfterFilter(
  visible: readonly TemplateEntry[],
  current: string | null,
): string | null {
  if (current && visible.some((entry) => entry.id === current)) return current;
  return visible[0]?.id ?? null;
}

export type BarTone = 'soft' | 'fg' | 'warn' | 'muted';
export interface Bar {
  /** Relative width: the part's running time (its shots on a photo template). */
  grow: number;
  /** Height as a percentage of the tile (always 34 to 100). */
  height: number;
  tone: BarTone;
}

const TONES: readonly BarTone[] = ['soft', 'fg', 'soft', 'warn', 'muted'];
const MAX_BARS = 8;

export const toneOf = (key: string | undefined, index = 0): BarTone =>
  key === 'soft' || key === 'fg' || key === 'warn' || key === 'muted'
    ? key
    : (TONES[index % TONES.length] as BarTone);

/** How long a part runs, in seconds, or null when the template has no times. */
export function partSeconds(part: Pick<TemplatePart, 'start_s' | 'end_s'>): number | null {
  if (part.start_s == null || part.end_s == null || part.end_s < part.start_s) return null;
  return part.end_s - part.start_s;
}

/**
 * One bar per part: as wide as it runs (as its shots on a photo template) and as tall as its share
 * of the shots. Without `structure` the bars are an even row, one per part, from the counts.
 */
export function structureBars(
  entry: Pick<TemplateEntry, 'id' | 'parts' | 'shots' | 'structure'>,
): Bar[] {
  const parts = entry.structure ?? [];
  if (parts.length === 0) {
    const count = Math.min(Math.max(entry.parts, 0), MAX_BARS);
    return Array.from({ length: count }, (_, index) => ({
      grow: 1,
      height: 60,
      tone: toneOf(undefined, index),
    }));
  }
  const tallest = Math.max(...parts.map((p) => p.shots), 1);
  return parts.map((part, index) => ({
    grow: Math.max(partSeconds(part) ?? part.shots, 1),
    height: Math.round(34 + 66 * (part.shots / tallest)),
    tone: toneOf(part.tone, index),
  }));
}

/** Where the sentence of «Desde una frase» waits while the project is created (never in the URL). */
export const pendingSentenceKey = (slug: string): string => `lw.pendingSentence:${slug}`;

/** A project title from a sentence: its first words, at most 60 characters. */
export function titleFromSentence(sentence: string, fallback: string): string {
  const words = sentence.trim().split(/\s+/).filter(Boolean).slice(0, 6).join(' ');
  const title = words
    .replace(/[.,;:!?…]+$/u, '')
    .slice(0, 60)
    .trim();
  if (!title) return fallback;
  return title.charAt(0).toLocaleUpperCase() + title.slice(1);
}

/** Whether the name is acceptable to send: trimmed, 1 to 300 characters. */
export function validName(name: string): boolean {
  const n = name.trim();
  return n.length > 0 && n.length <= 300;
}

/** A sentence worth sending: some words, at most 2000 characters. */
export function validSentence(text: string): boolean {
  const t = text.trim();
  return t.length >= 3 && t.length <= 2000;
}
