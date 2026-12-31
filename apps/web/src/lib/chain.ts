// SPDX-License-Identifier: AGPL-3.0-or-later
// The guided chain (spec §6.2). The API answers in keys and params; the words live in the
// catalogue (ADR-021), so a locale that is short a message does not compile.

import type { Locale } from './i18n/index.ts';
import { fmt, type Messages, plural } from './i18n/index.ts';

export const STAGES = [
  'vision',
  'style',
  'texts',
  'parts',
  'shots',
  'reality',
  'frames',
  'sound',
  'animatic',
  'guide',
  'shoot',
] as const;
export type Stage = (typeof STAGES)[number];

export const STAGE_STATUSES = ['not_started', 'in_progress', 'done'] as const;
export type StageStatus = (typeof STAGE_STATUSES)[number];

/** Mirrors `ItemKey` in lightwake_domain.services.chain: one message per value. */
export const ITEM_KEYS = [
  'vision_no_angle',
  'vision_no_contrasts',
  'style_no_frame_style',
  'style_no_visual_bible',
  'texts_no_voice_blocks',
  'texts_voice_block_incomplete',
  'texts_voice_block_without_author',
  'parts_no_parts',
  'parts_part_without_start',
  'parts_no_target_duration',
  'parts_over_target',
  'shots_no_shots',
  'shots_part_without_shots',
  'shots_shot_without_what',
  'shots_shot_without_times',
  'reality_no_shots',
  'reality_shot_to_check',
  'reality_location_without_coords',
  'reality_permit_not_requested',
  'frames_no_shots',
  'frames_shot_without_frame',
  'sound_no_voice_blocks',
  'sound_voice_block_without_take',
  'sound_no_cues',
  'animatic_no_package',
  'animatic_package_pending',
  'guide_no_export',
  'guide_export_pending',
  'shoot_no_shots',
  'shoot_shot_pending',
] as const;
export type ItemKey = (typeof ITEM_KEYS)[number];

/** Mirrors `StatKey`. */
export const STAT_KEYS = [
  'contrasts',
  'voice_blocks',
  'parts',
  'shots',
  'reality_safe',
  'reality_permit',
  'reality_to_check',
  'reality_changed',
  'locations_with_coords',
  'frames_active',
  'voice_blocks_with_take',
  'sound_cues',
  'shoot_shot',
  'shoot_discarded',
  'shoot_pending',
] as const;
export type StatKey = (typeof STAT_KEYS)[number];

type Param = string | number;

export interface ChainItem {
  key: ItemKey;
  params: Record<string, Param>;
  /** Path under `/p/{slug}/`. */
  link: string;
  blocking: boolean;
}
export interface ChainStat {
  key: StatKey;
  value: number;
  total: number | null;
}
export interface StageState {
  stage: Stage;
  number: number;
  status: StageStatus;
  missing_count: number;
  items: ChainItem[];
  stats: ChainStat[];
  prompt: { key: string; params: Record<string, Param> };
}
export interface Chain {
  kind: 'video' | 'photo';
  stages: StageState[];
  current: Stage | null;
  done_count: number;
  total: number;
}

/** What a project card shows of the chain: the current stage number and the reality warnings. */
export interface CardFacts {
  /** Number of the current stage (1-based), or null when the chain is done or unknown. */
  number: number | null;
  /** Shots still «por comprobar». */
  toCheck: number;
  /** Locations without coordinates. */
  noCoords: number;
}

export function cardFacts(chain: Chain | null | undefined): CardFacts {
  if (!chain) return { number: null, toCheck: 0, noCoords: 0 };
  const current = chain.stages.find((s) => s.stage === chain.current);
  const reality = chain.stages.find((s) => s.stage === 'reality');
  const toCheck = reality?.stats.find((s) => s.key === 'reality_to_check')?.value ?? 0;
  const coords = reality?.stats.find((s) => s.key === 'locations_with_coords');
  const noCoords = coords?.total != null ? Math.max(0, coords.total - coords.value) : 0;
  return { number: current?.number ?? null, toCheck, noCoords };
}

export function parseStage(value: string | undefined): Stage | null {
  return (STAGES as readonly string[]).includes(value ?? '') ? (value as Stage) : null;
}

/** The text of a missing item, from the catalogue. Never blank: falls back to the key. */
export function itemText(t: Messages, item: ChainItem): string {
  return fmt(t.chain.items[item.key] ?? item.key, item.params);
}

export function statLabel(t: Messages, locale: Locale, stat: ChainStat): string {
  return plural(locale, t.chain.stats[stat.key], stat.value);
}

export function statValue(stat: ChainStat): string {
  return stat.total == null ? String(stat.value) : `${stat.value} / ${stat.total}`;
}

/** "13 seguros · 12 con permiso": the mono facts line of the overview. */
export function statsLine(t: Messages, locale: Locale, stats: ChainStat[]): string {
  return stats.map((s) => `${statValue(s)} ${statLabel(t, locale, s)}`).join(' · ');
}

/** The suggested prompt for Claude, or null when the stage has nothing missing. */
export function promptText(t: Messages, state: StageState): string | null {
  if (state.missing_count === 0) return null;
  const template = (t.chain.prompts as Record<string, string>)[state.prompt.key];
  return template ? fmt(template, state.prompt.params) : null;
}

/** One line for the overview row: what is missing (first item and how many more) or ready. */
export function summaryLine(t: Messages, locale: Locale, state: StageState): string {
  const blocking = state.items.filter((i) => i.blocking);
  const first = blocking[0];
  if (!first) return t.chain.stages[state.stage].done;
  const more = blocking.length - 1;
  const text = itemText(t, first);
  return more > 0 ? `${text} ${plural(locale, t.chain.andMore, more)}` : text;
}
