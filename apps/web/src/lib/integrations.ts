// SPDX-License-Identifier: AGPL-3.0-or-later
// Ajustes → Integraciones (E96a, ADR-047): what each card of the registry shows. Pure, so every
// state of a card (served by the instance, not used, unavailable, off, needs a key, ready,
// paused) and the grouping are decided and tested here; the island only paints them. The API
// (`GET /v1/integrations`) says what exists and what this workspace has; `ai_backend` from the
// settings says how the instance serves AI (LiteLLM or Vertex) and what it leaves unused.
import type { BadgeGlyph, BadgeTone } from './statusBadge.ts';
import type {
  AiBackend,
  IntegrationInfo,
  IntegrationTest,
  IntegrationTestResult,
} from './types.ts';

/** Site (mono, under the name) and whether the provider's key costs nothing. */
export const INTEGRATION_META: Record<string, { site: string; free: boolean }> = {
  gemini: { site: 'ai.google.dev', free: false },
  anthropic: { site: 'anthropic.com', free: false },
  elevenlabs: { site: 'elevenlabs.io', free: false },
  pexels: { site: 'pexels.com', free: true },
  unsplash: { site: 'unsplash.com', free: true },
  aerset: { site: 'aerset.com', free: false },
  metno: { site: 'api.met.no', free: true },
  openmeteo: { site: 'open-meteo.com', free: true },
};

/** Groups of the screen, in order; each holds registry categories. */
export const GROUPS = [
  { id: 'ai', categories: ['image', 'ai_text'] },
  { id: 'voice', categories: ['voice', 'music'] },
  { id: 'references', categories: ['references'] },
  { id: 'drones', categories: ['drones'] },
  { id: 'weather', categories: ['weather'] },
] as const;
export type GroupId = (typeof GROUPS)[number]['id'];

/** Order inside a group when the registry's own order does not read well (Gemini before Claude). */
const ORDER = [
  'gemini',
  'anthropic',
  'elevenlabs',
  'pexels',
  'unsplash',
  'aerset',
  'metno',
  'openmeteo',
];

export type CardMode =
  /** Served by the instance (Vertex or LiteLLM): nothing to put, nothing to switch. */
  | 'instance'
  /** The instance leaves it unused (Claude on Vertex, the forecast provider it does not ask). */
  | 'not_used'
  /** No client exists yet: listed, cannot be switched on. */
  | 'unavailable'
  /** Switched off in this workspace (a stored key stays, idle). */
  | 'off'
  /** Switched on, no credential yet. */
  | 'needs_key'
  /** Switched on with its credential. */
  | 'ready';

export function cardMode(info: IntegrationInfo, backend: AiBackend | null): CardMode {
  if (!info.available) return 'unavailable';
  if (info.origin === 'instance') return info.in_use === false ? 'not_used' : 'instance';
  if (backend?.providers[info.id] === 'not_used') return 'not_used';
  if (!info.enabled) return 'off';
  return info.configured ? 'ready' : 'needs_key';
}

/** The capabilities the instance serves on a card the workspace keeps its key for (ElevenLabs
 *  voice through LiteLLM): the card says «Lo pone tu instancia» for them and still takes the key. */
export function instanceParts(info: IntegrationInfo): string[] {
  return info.origin === 'workspace' ? (info.instance_capabilities ?? []) : [];
}

/** The switch exists only where the workspace decides: not for the instance's, not for the unused. */
export function switchable(mode: CardMode): boolean {
  return mode === 'off' || mode === 'needs_key' || mode === 'ready';
}

export interface IntegrationGroup {
  id: GroupId;
  items: IntegrationInfo[];
}

export function groupIntegrations(list: IntegrationInfo[]): IntegrationGroup[] {
  const rank = (id: string) => {
    const at = ORDER.indexOf(id);
    return at === -1 ? ORDER.length : at;
  };
  return GROUPS.map((g) => ({
    id: g.id,
    items: list
      .filter((i) => (g.categories as readonly string[]).includes(i.category))
      .sort((a, b) => rank(a.id) - rank(b.id)),
  })).filter((g) => g.items.length > 0);
}

/** True when every card of the group is served by the instance or unused: no key to put there. */
export function groupIsInstance(group: IntegrationGroup, backend: AiBackend | null): boolean {
  return group.items.every((i) => {
    const mode = cardMode(i, backend);
    return mode === 'instance' || mode === 'not_used';
  });
}

/** Cards the owner still has to give a key: switched on, no credential. */
export function missingKeyIds(list: IntegrationInfo[], backend: AiBackend | null): string[] {
  return groupIntegrations(list)
    .flatMap((g) => g.items)
    .filter((i) => cardMode(i, backend) === 'needs_key')
    .map((i) => i.id);
}

/** Where the "first missing key gets the one primary button" rule lands. */
export function primaryAddId(missing: string[], isOwner: boolean): string | null {
  return isOwner ? (missing[0] ?? null) : null;
}

/** After a call the API returns the integration: put it back in the list in its place. */
export function replaceIntegration(
  list: IntegrationInfo[],
  next: IntegrationInfo,
): IntegrationInfo[] {
  return list.map((i) => (i.id === next.id ? next : i));
}

/** How a credential stands after its last test (Pen E96b-f). `untested`: stored (or about to be)
 *  and never tested; the rest come from the test's result code. */
export type Health =
  | 'untested'
  | 'connected'
  | 'rejected'
  | 'no_answer'
  | 'network_off'
  | 'vertex_permission'
  | 'vertex_quota'
  | 'vertex_model';

export function healthOf(test: Pick<IntegrationTest, 'result'> | null | undefined): Health {
  if (!test) return 'untested';
  const map: Record<IntegrationTestResult, Health> = {
    ok: 'connected',
    invalid: 'rejected',
    unreachable: 'no_answer',
    network_off: 'network_off',
    vertex_permission: 'vertex_permission',
    vertex_quota: 'vertex_quota',
    vertex_model_unavailable: 'vertex_model',
  };
  return map[test.result] ?? 'no_answer';
}

/** The badge of each health: a tone, its own glyph and the key of its word in `settings.keys.badge`.
 *  Never colour alone: every state has its glyph. */
export const HEALTH_BADGE: Record<
  Health,
  {
    tone: BadgeTone;
    glyph: BadgeGlyph;
    word: 'untested' | 'connected' | 'error' | 'noAnswer' | 'networkOff' | 'noQuota';
  }
> = {
  untested: { tone: 'neutral', glyph: 'circle-dashed', word: 'untested' },
  connected: { tone: 'ok', glyph: 'circle-check', word: 'connected' },
  rejected: { tone: 'danger', glyph: 'circle-x', word: 'error' },
  no_answer: { tone: 'warn', glyph: 'wifi-off', word: 'noAnswer' },
  network_off: { tone: 'neutral', glyph: 'pause', word: 'networkOff' },
  vertex_permission: { tone: 'danger', glyph: 'circle-x', word: 'error' },
  vertex_quota: { tone: 'warn', glyph: 'wifi-off', word: 'noQuota' },
  vertex_model: { tone: 'danger', glyph: 'circle-x', word: 'error' },
};

/** A failed test says why, in a strip under the card's header; a passed or untested one says nothing. */
export function isFailure(health: Health): boolean {
  return health !== 'untested' && health !== 'connected';
}

/** «probada hoy a las 12:41» or «probada el 1 dic 2026»: same calendar day in the viewer's zone. */
export function testedWhen(iso: string, now: Date = new Date()): 'today' | 'day' {
  const at = new Date(iso);
  return at.toDateString() === now.toDateString() ? 'today' : 'day';
}

/** The keyless forecast the instance serves (MET Norway or Open-Meteo): asked by capability. */
export function isForecast(info: Pick<IntegrationInfo, 'capabilities'>): boolean {
  return info.capabilities.includes('weather.forecast');
}

/** Keys of `settings.keys` for the lines that differ on the forecast card: it has its own network
 *  switch (not the AI one) and no key of the workspace, so a failed test never says «cópiala» or
 *  «la clave sigue guardada»; a refused key is the instance's commercial one. */
export function forecastAware(info: Pick<IntegrationInfo, 'capabilities'>) {
  const forecast = isForecast(info);
  return {
    pausedSuffix: forecast ? 'weatherPausedSuffix' : 'pausedSuffix',
    pausedLine: forecast ? 'weatherPausedLine' : 'pausedLine',
    rejectedBody: forecast ? 'weatherRejectedBody' : 'rejectedBody',
    noAnswerKept: forecast ? 'weatherNoAnswer' : 'noAnswerKept',
  } as const;
}

/** True when no integration of the workspace's own is switched on (the empty state, E96b). */
export function noneSwitchedOn(list: IntegrationInfo[], backend: AiBackend | null): boolean {
  return !list.some((i) => {
    const mode = cardMode(i, backend);
    return mode === 'needs_key' || mode === 'ready';
  });
}
