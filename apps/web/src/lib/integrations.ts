// SPDX-License-Identifier: AGPL-3.0-or-later
// Ajustes → Integraciones (E96a, ADR-047): what each card of the registry shows. Pure, so every
// state of a card (served by the instance, not used, unavailable, off, needs a key, ready,
// paused) and the grouping are decided and tested here; the island only paints them. The API
// (`GET /v1/integrations`) says what exists and what this workspace has; `ai_backend` from the
// settings says how the instance serves AI (LiteLLM or Vertex) and what it leaves unused.
import type { AiBackend, IntegrationInfo } from './types.ts';

/** Site (mono, under the name) and whether the provider's key costs nothing. */
export const INTEGRATION_META: Record<string, { site: string; free: boolean }> = {
  gemini: { site: 'ai.google.dev', free: false },
  anthropic: { site: 'anthropic.com', free: false },
  elevenlabs: { site: 'elevenlabs.io', free: false },
  pexels: { site: 'pexels.com', free: true },
  unsplash: { site: 'unsplash.com', free: true },
  aerset: { site: 'aerset.app', free: false },
};

/** Groups of the screen, in order; each holds registry categories. */
export const GROUPS = [
  { id: 'ai', categories: ['image', 'ai_text'] },
  { id: 'voice', categories: ['voice', 'music'] },
  { id: 'references', categories: ['references'] },
  { id: 'drones', categories: ['drones'] },
] as const;
export type GroupId = (typeof GROUPS)[number]['id'];

/** Order inside a group when the registry's own order does not read well (Gemini before Claude). */
const ORDER = ['gemini', 'anthropic', 'elevenlabs', 'pexels', 'unsplash', 'aerset'];

export type CardMode =
  /** Served by the instance (Vertex or LiteLLM): nothing to put, nothing to switch. */
  | 'instance'
  /** The instance leaves it unused (Claude on Vertex). */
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
  if (info.origin === 'instance') return 'instance';
  if (backend?.providers[info.id] === 'not_used') return 'not_used';
  if (!info.enabled) return 'off';
  return info.configured ? 'ready' : 'needs_key';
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
