// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  cardMode,
  groupIntegrations,
  groupIsInstance,
  missingKeyIds,
  primaryAddId,
  replaceIntegration,
  switchable,
} from './integrations.ts';
import type { AiBackend, IntegrationInfo } from './types.ts';

function info(
  id: string,
  category: IntegrationInfo['category'],
  over: Partial<IntegrationInfo> = {},
) {
  return {
    id,
    category,
    capabilities: [],
    fields: [],
    origin: 'workspace',
    available: true,
    enabled: false,
    configured: false,
    active: false,
    network_allowed: true,
    config: {},
    last4: null,
    updated_at: null,
    ...over,
  } as IntegrationInfo;
}

const backend: AiBackend = {
  backend: 'vertex',
  gateway: 'litellm',
  vertex: { project: 'p', location: 'global' },
  providers: { gemini: 'vertex', anthropic: 'not_used' },
};

const registry = [
  info('anthropic', 'ai_text'),
  info('gemini', 'image', { origin: 'instance', enabled: true, configured: true, active: true }),
  info('elevenlabs', 'voice', { enabled: true, configured: true, active: true, last4: '4e1c' }),
  info('pexels', 'references', { enabled: true }),
  info('unsplash', 'references', { configured: true, last4: '0c3f' }),
  info('aerset', 'drones', { available: false }),
];

test('a card is exactly one mode, decided from the API and the instance backend', () => {
  const mode = (id: string) =>
    cardMode(registry.find((i) => i.id === id) as IntegrationInfo, backend);
  assert.equal(mode('gemini'), 'instance');
  assert.equal(mode('anthropic'), 'not_used');
  assert.equal(mode('elevenlabs'), 'ready');
  assert.equal(mode('pexels'), 'needs_key');
  assert.equal(mode('unsplash'), 'off');
  assert.equal(mode('aerset'), 'unavailable');
});

test('without a managed backend an unused-looking integration follows its own switch', () => {
  assert.equal(cardMode(info('anthropic', 'ai_text'), null), 'off');
  assert.equal(cardMode(info('anthropic', 'ai_text', { enabled: true }), null), 'needs_key');
});

test('an unavailable integration is unavailable even if a row says it is on', () => {
  assert.equal(
    cardMode(info('aerset', 'drones', { available: false, enabled: true, configured: true }), null),
    'unavailable',
  );
});

test('only the workspace decides the switch', () => {
  assert.deepEqual(
    (['instance', 'not_used', 'unavailable', 'off', 'needs_key', 'ready'] as const).filter(
      switchable,
    ),
    ['off', 'needs_key', 'ready'],
  );
});

test('groups follow the screen order, Gemini before Claude, empty groups dropped', () => {
  const groups = groupIntegrations(registry);
  assert.deepEqual(
    groups.map((g) => [g.id, g.items.map((i) => i.id)]),
    [
      ['ai', ['gemini', 'anthropic']],
      ['voice', ['elevenlabs']],
      ['references', ['pexels', 'unsplash']],
      ['drones', ['aerset']],
    ],
  );
  assert.deepEqual(
    groupIntegrations([info('pexels', 'references')]).map((g) => g.id),
    ['references'],
  );
});

test('a group with only the instance’s cards says so; a keyed one does not', () => {
  const [ai, voice] = groupIntegrations(registry);
  assert.equal(groupIsInstance(ai as never, backend), true);
  assert.equal(groupIsInstance(voice as never, backend), false);
  assert.equal(groupIsInstance(ai as never, null), false);
});

test('the one primary button goes to the first switched-on card with no key, owner only', () => {
  const missing = missingKeyIds(registry, backend);
  assert.deepEqual(missing, ['pexels']);
  assert.equal(primaryAddId(missing, true), 'pexels');
  assert.equal(primaryAddId(missing, false), null);
  assert.equal(primaryAddId([], true), null);
});

test('an answer from the API replaces its card and keeps the others', () => {
  const next = info('pexels', 'references', { enabled: true, configured: true, last4: '91aa' });
  const list = replaceIntegration(registry, next);
  assert.equal(list.length, registry.length);
  assert.equal(list.find((i) => i.id === 'pexels')?.last4, '91aa');
  assert.equal(list.find((i) => i.id === 'unsplash')?.last4, '0c3f');
});
