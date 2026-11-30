// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { test } from 'node:test';
import { EXAMPLE_PROJECT } from './exampleProject.ts';
import { countExamples, showExampleBanner } from './examples.ts';

test('counts the shots still marked as examples', () => {
  const count = countExamples([
    { is_example: true },
    { is_example: true },
    { is_example: false },
    {},
  ]);
  assert.deepEqual(count, { examples: 2, total: 4 });
});

test('the banner needs examples left and someone who can delete', () => {
  assert.equal(showExampleBanner({ examples: 3, total: 5 }, true), true);
  assert.equal(showExampleBanner({ examples: 3, total: 5 }, false), false);
  assert.equal(showExampleBanner({ examples: 0, total: 5 }, true), false);
});

test('the bundled «Marea baja» is the fixture, and invented', () => {
  const fixture = new URL('../../../../fixtures/example/planos.json', import.meta.url);
  // The web image is built without `fixtures/`, so the check only runs inside the repository.
  if (existsSync(fixture)) {
    assert.deepEqual(EXAMPLE_PROJECT, JSON.parse(readFileSync(fixture, 'utf8')));
  }
  assert.equal(Array.isArray(EXAMPLE_PROJECT.partes) && EXAMPLE_PROJECT.partes.length, 2);
  assert.equal(Array.isArray(EXAMPLE_PROJECT.planos) && EXAMPLE_PROJECT.planos.length, 5);
});
