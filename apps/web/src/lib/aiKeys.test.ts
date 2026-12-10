// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  groupProviders,
  keyProblem,
  managedVia,
  missingKeys,
  modeOf,
  primaryAddId,
  testView,
} from './aiKeys.ts';
import type { AiBackend } from './types.ts';

const litellm: AiBackend = {
  backend: 'vertex',
  gateway: 'litellm',
  vertex: { project: 'p', location: 'global' },
  providers: { gemini: 'vertex', anthropic: 'not_used' },
};
const vertex: AiBackend = { ...litellm, gateway: null };
const keys: AiBackend = { backend: 'keys', vertex: null, providers: {} };

test('managedVia tells LiteLLM from plain Vertex from workspace keys', () => {
  assert.equal(managedVia(litellm), 'litellm');
  assert.equal(managedVia(vertex), 'vertex');
  assert.equal(managedVia(keys), null);
  assert.equal(managedVia(null), null);
});

test('on a managed instance Gemini goes first and Claude is not used', () => {
  assert.equal(modeOf(litellm, 'gemini'), 'managed');
  assert.equal(modeOf(litellm, 'anthropic'), 'not_used');
  assert.deepEqual(groupProviders(litellm), {
    instance: ['gemini', 'anthropic'],
    keyed: ['elevenlabs', 'pexels', 'unsplash'],
  });
});

test('with workspace keys every provider is keyed and nothing is managed', () => {
  const groups = groupProviders(keys);
  assert.deepEqual(groups.instance, []);
  assert.equal(groups.keyed.length, 5);
});

test('missing keys ignore managed providers', () => {
  assert.deepEqual(
    missingKeys(litellm, (id) => id === 'elevenlabs'),
    ['pexels', 'unsplash'],
  );
  assert.equal(missingKeys(keys, () => true).length, 0);
});

test('only the owner gets a primary Add button, on the first missing key', () => {
  assert.equal(primaryAddId(['pexels', 'unsplash'], true), 'pexels');
  assert.equal(primaryAddId(['pexels'], false), null);
  assert.equal(primaryAddId([], true), null);
});

test('every failed test explains itself in words, not colour alone', () => {
  for (const state of [
    'invalid',
    'unreachable',
    'network_off',
    'vertex_permission',
    'vertex_quota',
    'vertex_model_unavailable',
  ] as const) {
    const view = testView(state, true);
    assert.ok(view.message, state);
    assert.equal(view.problem, true, state);
  }
  assert.equal(testView('ok', true).message, 'testVertexOk');
  assert.equal(testView('ok', false).message, 'testOk');
  assert.equal(testView('testing', false).tone, 'busy');
});

test('a key shorter than 16 characters is refused before any call', () => {
  assert.equal(keyProblem('sk_...'), 'tooShort');
  assert.equal(keyProblem('  sk_1234567890123  '), null);
});
