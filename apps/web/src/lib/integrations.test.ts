// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  cardMode,
  forecastAware,
  groupIntegrations,
  groupIsInstance,
  HEALTH_BADGE,
  healthOf,
  instanceParts,
  isFailure,
  missingKeyIds,
  noneSwitchedOn,
  primaryAddId,
  replaceIntegration,
  switchable,
  testedWhen,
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
    last_test: null,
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

test('a stored key never tested is «sin probar»; each result has its own badge and glyph', () => {
  assert.equal(healthOf(null), 'untested');
  assert.equal(healthOf({ result: 'ok' }), 'connected');
  assert.equal(healthOf({ result: 'invalid' }), 'rejected');
  assert.equal(healthOf({ result: 'unreachable' }), 'no_answer');
  assert.equal(healthOf({ result: 'vertex_model_unavailable' }), 'vertex_model');
  assert.deepEqual(HEALTH_BADGE.rejected, { tone: 'danger', glyph: 'circle-x', word: 'error' });
  assert.equal(HEALTH_BADGE.no_answer.tone, 'warn');
  const glyphs = new Set(Object.values(HEALTH_BADGE).map((b) => b.glyph));
  assert.ok(glyphs.size >= 5); // state is never colour alone
});

test('only a failed test opens the strip that says why', () => {
  assert.ok(!isFailure('untested') && !isFailure('connected'));
  assert.ok(isFailure('rejected') && isFailure('no_answer') && isFailure('vertex_quota'));
});

test('«probada hoy» on the same calendar day, the date otherwise', () => {
  const now = new Date(2026, 11, 2, 18, 0);
  assert.equal(testedWhen(new Date(2026, 11, 2, 12, 41).toISOString(), now), 'today');
  assert.equal(testedWhen(new Date(2026, 11, 1, 23, 59).toISOString(), now), 'day');
});

test('the empty state shows while none of the workspace’s own is on', () => {
  const off = registry.map((i) =>
    i.origin === 'instance' ? i : { ...i, enabled: false, configured: false },
  );
  assert.ok(noneSwitchedOn(off, backend));
  assert.ok(!noneSwitchedOn(registry, backend));
});

test('the forecast gets its own «Tiempo» group, after drones, and needs no key', () => {
  const om = info('openmeteo', 'weather', {
    origin: 'instance',
    enabled: true,
    configured: true,
    active: true,
    capabilities: ['weather.forecast'],
    plan: 'free',
  });
  const groups = groupIntegrations([om, info('aerset', 'drones')]);
  assert.deepEqual(
    groups.map((g) => g.id),
    ['drones', 'weather'],
  );
  assert.equal(cardMode(om, null), 'instance');
  assert.equal(switchable(cardMode(om, null)), false);
  assert.deepEqual(missingKeyIds([om], null), []);
  const weather = groups.find((g) => g.id === 'weather');
  assert.ok(weather);
  assert.equal(groupIsInstance(weather, null), true);
  assert.equal(noneSwitchedOn([om], null), true);
});

test('only the forecast the instance asks is served; the other one reads «No se usa»', () => {
  const forecast = { origin: 'instance', enabled: true, configured: true, active: true } as const;
  const met = info('metno', 'weather', {
    ...forecast,
    capabilities: ['weather.forecast'],
    plan: 'free_any_use',
    in_use: true,
  });
  const om = info('openmeteo', 'weather', {
    ...forecast,
    enabled: false,
    active: false,
    capabilities: ['weather.forecast'],
    plan: 'free',
    in_use: false,
  });
  assert.equal(cardMode(met, null), 'instance');
  assert.equal(cardMode(om, null), 'not_used');
  assert.equal(switchable(cardMode(om, null)), false);
  const weather = groupIntegrations([om, met]).find((g) => g.id === 'weather');
  assert.deepEqual(
    weather?.items.map((i) => i.id),
    ['metno', 'openmeteo'],
  );
});

test('the forecast card has its own paused and failure lines: no AI network, no key to copy', () => {
  assert.deepEqual(forecastAware({ capabilities: ['weather.forecast'] }), {
    pausedSuffix: 'weatherPausedSuffix',
    pausedLine: 'weatherPausedLine',
    rejectedBody: 'weatherRejectedBody',
    noAnswerKept: 'weatherNoAnswer',
  });
  assert.deepEqual(forecastAware({ capabilities: ['tts'] }), {
    pausedSuffix: 'pausedSuffix',
    pausedLine: 'pausedLine',
    rejectedBody: 'rejectedBody',
    noAnswerKept: 'noAnswerKept',
  });
});

test('a card the instance serves in part keeps the key for the rest (ElevenLabs voice)', () => {
  const voice = info('elevenlabs', 'voice', { enabled: true, instance_capabilities: ['tts'] });
  assert.deepEqual(instanceParts(voice), ['tts']);
  // the key is still asked: music and effects need it
  assert.equal(cardMode(voice, backend), 'needs_key');
  assert.deepEqual(instanceParts(info('elevenlabs', 'voice')), []);
  const served = info('gemini', 'image', { origin: 'instance', instance_capabilities: ['tts'] });
  assert.deepEqual(instanceParts(served), []);
});
