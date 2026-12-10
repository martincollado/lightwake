// SPDX-License-Identifier: AGPL-3.0-or-later
// Ajustes → Integraciones (E90a-d): what each provider card shows. Pure, so every state of the
// card (managed by the instance, not used, key saved, no key, a test running or failed) is
// decided and tested here, and the island only paints it. ADR-024 (keys), ADR-033/ADR-040 (AI
// behind the instance: LiteLLM gateway or Vertex).
import type { BadgeTone } from './statusBadge.ts';
import type { AiBackend } from './types.ts';

/** The providers the API accepts (provider_keys.PROVIDERS), in the order the screen lists them. */
export const PROVIDERS = [
  { id: 'gemini', site: 'ai.google.dev', free: false },
  { id: 'anthropic', site: 'anthropic.com', free: false },
  { id: 'elevenlabs', site: 'elevenlabs.io', free: false },
  { id: 'pexels', site: 'pexels.com', free: true },
  { id: 'unsplash', site: 'unsplash.com', free: true },
] as const;
export type ProviderId = (typeof PROVIDERS)[number]['id'];

export type TestState =
  | 'testing'
  | 'ok'
  | 'invalid'
  | 'unreachable'
  | 'network_off'
  | 'vertex_permission'
  | 'vertex_quota'
  | 'vertex_model_unavailable';

/** How the instance serves AI to everyone: through the LiteLLM gateway, Vertex, or workspace keys. */
export type ManagedVia = 'litellm' | 'vertex' | null;

export function managedVia(backend: AiBackend | null): ManagedVia {
  if (!backend || backend.backend !== 'vertex') return null;
  return backend.gateway === 'litellm' ? 'litellm' : 'vertex';
}

export type ProviderMode = 'managed' | 'not_used' | 'keyed';

export function modeOf(backend: AiBackend | null, id: string): ProviderMode {
  const mode = backend?.providers[id];
  if (mode === 'vertex') return 'managed';
  if (mode === 'not_used') return 'not_used';
  return 'keyed';
}

export interface ProviderGroups {
  /** Served by the instance (no key to put) or switched off: managed first, then not used. */
  instance: ProviderId[];
  /** The workspace puts a key. */
  keyed: ProviderId[];
}

export function groupProviders(backend: AiBackend | null): ProviderGroups {
  const instance: ProviderId[] = [];
  const keyed: ProviderId[] = [];
  for (const { id } of PROVIDERS) (modeOf(backend, id) === 'keyed' ? keyed : instance).push(id);
  instance.sort(
    (a, b) => Number(modeOf(backend, a) === 'not_used') - Number(modeOf(backend, b) === 'not_used'),
  );
  return { instance, keyed };
}

/** Providers the owner still has to give a key (not managed, not switched off, none saved). */
export function missingKeys(
  backend: AiBackend | null,
  hasKey: (id: ProviderId) => boolean,
): ProviderId[] {
  return groupProviders(backend).keyed.filter((id) => !hasKey(id));
}

export interface TestView {
  tone: BadgeTone;
  /** Key in `settings.keys.badge` for the pill. */
  badge:
    | 'connected'
    | 'testing'
    | 'rejected'
    | 'noAnswer'
    | 'networkOff'
    | 'noPermission'
    | 'noQuota'
    | 'noModel';
  /** Key in `settings.keys` for the line that explains it; null: the plain footer stays. */
  message:
    | 'testOk'
    | 'testVertexOk'
    | 'testInvalid'
    | 'testUnreachable'
    | 'testNetworkOff'
    | 'testVertexPermission'
    | 'testVertexQuota'
    | 'testVertexModel'
    | null;
  /** The line goes in the red/amber strip of the card (a problem) instead of the footer. */
  problem: boolean;
}

export function testView(state: TestState, managed: boolean): TestView {
  switch (state) {
    case 'testing':
      return { tone: 'busy', badge: 'testing', message: null, problem: false };
    case 'ok':
      return {
        tone: 'ok',
        badge: 'connected',
        message: managed ? 'testVertexOk' : 'testOk',
        problem: false,
      };
    case 'invalid':
      return { tone: 'danger', badge: 'rejected', message: 'testInvalid', problem: true };
    case 'unreachable':
      return { tone: 'warn', badge: 'noAnswer', message: 'testUnreachable', problem: true };
    case 'network_off':
      return { tone: 'neutral', badge: 'networkOff', message: 'testNetworkOff', problem: true };
    case 'vertex_permission':
      return {
        tone: 'danger',
        badge: 'noPermission',
        message: 'testVertexPermission',
        problem: true,
      };
    case 'vertex_quota':
      return { tone: 'warn', badge: 'noQuota', message: 'testVertexQuota', problem: true };
    case 'vertex_model_unavailable':
      return { tone: 'danger', badge: 'noModel', message: 'testVertexModel', problem: true };
  }
}

/** Where the "first missing key gets the one primary button" rule lands. */
export function primaryAddId(missing: ProviderId[], isOwner: boolean): ProviderId | null {
  return isOwner ? (missing[0] ?? null) : null;
}

/** A key is at least this long (the API enforces the same). */
export const MIN_KEY_LENGTH = 16;

export function keyProblem(value: string): 'tooShort' | null {
  return value.trim().length < MIN_KEY_LENGTH ? 'tooShort' : null;
}
