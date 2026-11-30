// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { CATALOGUE } from './i18n/index.ts';
import {
  BLANK_ID,
  DEFAULT_CHOICES,
  filterTemplates,
  partSeconds,
  pendingSentenceKey,
  selectionAfterFilter,
  splitCatalogue,
  structureBars,
  type TemplateEntry,
  titleFromSentence,
  toOptions,
  validName,
  validSentence,
} from './templates.ts';

const entry = (
  id: string,
  kind: 'video' | 'photo',
  parts: number,
  shots: number,
): TemplateEntry => ({
  id,
  kind,
  name: id,
  description: '',
  language: 'es',
  parts,
  shots,
  duration_hint_s: null,
});

const catalogue = [
  entry(BLANK_ID, 'video', 0, 0),
  entry('cortometraje', 'video', 5, 24),
  entry('pieza-de-marca', 'video', 3, 12),
  entry('sesion-de-foto', 'photo', 3, 15),
];

test('the blank entry is its own tile, not part of the grid', () => {
  const { blank, templates } = splitCatalogue(catalogue);
  assert.equal(blank?.id, BLANK_ID);
  assert.deepEqual(
    templates.map((t) => t.id),
    ['cortometraje', 'pieza-de-marca', 'sesion-de-foto'],
  );
});

test('filters by kind and keeps a valid selection', () => {
  const { templates } = splitCatalogue(catalogue);
  assert.equal(filterTemplates(templates, 'all').length, 3);
  const photo = filterTemplates(templates, 'photo');
  assert.deepEqual(
    photo.map((t) => t.id),
    ['sesion-de-foto'],
  );
  assert.equal(selectionAfterFilter(photo, 'cortometraje'), 'sesion-de-foto');
  assert.equal(selectionAfterFilter(templates, 'pieza-de-marca'), 'pieza-de-marca');
  assert.equal(selectionAfterFilter([], 'x'), null);
});

test('options are always explicit and voice follows the example shots', () => {
  assert.deepEqual(toOptions(DEFAULT_CHOICES), {
    example_shots: true,
    voice_texts: false,
    checklists: true,
    brief: true,
    criteria: true,
  });
  assert.equal(toOptions({ ...DEFAULT_CHOICES, voice: true }).voice_texts, true);
  // no example shots, no voice blocks: the backend would drop them, so never ask for them
  assert.equal(toOptions({ ...DEFAULT_CHOICES, voice: true, examples: false }).voice_texts, false);
});

test('structure bars follow the real parts: wide as they run, tall as their shots', () => {
  const structure = [
    { order: 1, name: 'A', start_s: 0, end_s: 30, shots: 2, tone: 'soft' },
    { order: 2, name: 'B', start_s: 30, end_s: 120, shots: 6, tone: 'warn' },
  ];
  const bars = structureBars({ id: 'x', parts: 2, shots: 8, structure });
  assert.deepEqual(
    bars.map((b) => [b.grow, b.tone]),
    [
      [30, 'soft'],
      [90, 'warn'],
    ],
  );
  assert.equal(bars[1]?.height, 100);
  assert.ok((bars[0]?.height ?? 0) < 100 && (bars[0]?.height ?? 0) >= 34);
});

test('a photo template (no times) sizes the bars by shots; unknown tones fall back', () => {
  const structure = [
    { order: 1, name: 'A', start_s: null, end_s: null, shots: 5, tone: 'zzz' },
    { order: 2, name: 'B', start_s: null, end_s: null, shots: 10, tone: 'fg' },
  ];
  const bars = structureBars({ id: 'p', parts: 2, shots: 15, structure });
  assert.deepEqual(
    bars.map((b) => b.grow),
    [5, 10],
  );
  assert.equal(bars[0]?.tone, 'soft');
  assert.equal(partSeconds(structure[0] as never), null);
  assert.equal(partSeconds({ start_s: 10, end_s: 40 }), 30);
});

test('without structure the bars are an even row of one per part, capped', () => {
  const bars = structureBars({ id: 'x', parts: 20, shots: 40 });
  assert.equal(bars.length, 8);
  assert.ok(bars.every((b) => b.grow === 1));
  assert.deepEqual(structureBars({ id: BLANK_ID, parts: 0, shots: 0 }), []);
});

test('a sentence becomes a short title, and must be worth sending', () => {
  assert.equal(
    titleFromSentence('un corto de tres minutos sobre un faro que no se apaga.', 'x'),
    'Un corto de tres minutos sobre',
  );
  assert.equal(titleFromSentence('   ', 'Proyecto nuevo'), 'Proyecto nuevo');
  assert.equal(validSentence('ab'), false);
  assert.equal(validSentence('un faro'), true);
  assert.equal(validSentence('x'.repeat(2001)), false);
  assert.notEqual(pendingSentenceKey('a'), pendingSentenceKey('b'));
});

test('the name must be 1 to 300 characters once trimmed', () => {
  assert.equal(validName('  '), false);
  assert.equal(validName(' Faro '), true);
  assert.equal(validName('x'.repeat(301)), false);
});

test('every shipped template has a name and a line in both languages', () => {
  const ids = [
    'cortometraje',
    'documental-corto',
    'pieza-de-marca',
    'viaje-o-familia',
    'videoclip',
    'sesion-de-foto',
  ];
  for (const locale of ['es', 'en'] as const) {
    for (const id of ids) {
      const t = CATALOGUE[locale].onboarding.gallery.templates[id];
      assert.ok(t?.name && t.description, `${locale}/${id}`);
    }
  }
});
