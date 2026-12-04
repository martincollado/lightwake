// SPDX-License-Identifier: AGPL-3.0-or-later
// The marks of Ajustes → Integraciones (E98a): one-colour, sourced, and only for the providers
// whose terms allow it. Read from disk: the island loads them with Vite's glob, which plain Node
// has not got.
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { INTEGRATION_META } from './integrations.ts';

const dir = fileURLToPath(new URL('../assets/integrations/', import.meta.url));
const ids = readdirSync(dir)
  .filter((f) => f.endsWith('.svg'))
  .map((f) => f.replace(/\.svg$/, ''))
  .sort();
const readme = readFileSync(`${dir}README.md`, 'utf8');

test('the cleared marks are there, and Gemini and Pexels keep the letter', () => {
  assert.deepEqual(ids, ['aerset', 'anthropic', 'elevenlabs', 'openmeteo', 'unsplash']);
  for (const id of ids) assert.ok(id in INTEGRATION_META, `${id} is a known integration`);
  assert.ok(!ids.includes('gemini') && !ids.includes('pexels'));
});

test('every mark draws in currentColor with a view box, so it follows light and dark', () => {
  for (const id of ids) {
    const svg = readFileSync(`${dir}${id}.svg`, 'utf8');
    assert.match(svg, /^<svg [^>]*viewBox="[\d.\s-]+"/, `${id}: viewBox`);
    assert.match(svg, /currentColor/, `${id}: currentColor`);
    assert.doesNotMatch(svg, /#[0-9a-f]{3,8}\b|rgb\(/i, `${id}: no fixed colour`);
    assert.doesNotMatch(svg, /<script|on\w+=|href=/i, `${id}: plain shapes only`);
    assert.match(svg, /aria-hidden="true"/, `${id}: decorative, the name is beside it`);
  }
});

test('the README names the source of every mark and why the others are left out', () => {
  for (const id of ids) assert.ok(readme.includes(`\`${id}.svg\``), `${id} listed`);
  assert.match(readme, /not covered by the AGPL/);
  assert.match(readme, /Google Gemini/);
  assert.match(readme, /Pexels/);
});
