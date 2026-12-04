// SPDX-License-Identifier: AGPL-3.0-or-later
// The marks of Ajustes → Integraciones (E99a): the owners' colours, sourced, and inert. Read from
// disk: the island loads them with Vite's glob, which plain Node has not got.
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

test('every integration with a mark has its file, and only known ones', () => {
  assert.deepEqual(ids, [
    'aerset',
    'anthropic',
    'elevenlabs',
    'gemini',
    'metno',
    'openmeteo',
    'pexels',
    'unsplash',
  ]);
  for (const id of ids) assert.ok(id in INTEGRATION_META, `${id} is a known integration`);
});

test('every mark is a square tile of plain shapes, with nothing that runs or loads', () => {
  for (const id of ids) {
    const svg = readFileSync(`${dir}${id}.svg`, 'utf8');
    const box = svg.match(/^<svg [^>]*viewBox="0 0 (\d+) (\d+)"/);
    assert.ok(box && box[1] === box[2], `${id}: square tile`);
    assert.doesNotMatch(svg, /<script|<foreignObject|\son\w+\s*=/i, `${id}: no script`);
    // Links only to shapes in the same file or to an embedded raster: Pexels' official icon is a
    // PNG and Gemini's official SVG paints its gradient with a JPEG.
    for (const [, , href = ''] of svg.matchAll(/href\s*=\s*(["'])(.*?)\1/g)) {
      assert.ok(
        href.startsWith('#') || /^data:image\/(png|jpeg);base64,/.test(href),
        `${id}: no external href (${href.slice(0, 40)})`,
      );
    }
    assert.match(svg, /aria-hidden="true"/, `${id}: decorative, the name is beside it`);
  }
});

test('the README names the source of every mark', () => {
  for (const id of ids) assert.ok(readme.includes(`\`${id}.svg\``), `${id} listed`);
  assert.match(readme, /not covered by the AGPL/);
  assert.match(readme, /2026-12-04/);
});
