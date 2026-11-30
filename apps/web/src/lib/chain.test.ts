// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  type Chain,
  cardFacts,
  ITEM_KEYS,
  itemText,
  parseStage,
  promptText,
  STAGES,
  STAT_KEYS,
  type StageState,
  statsLine,
  summaryLine,
} from './chain.ts';
import { CATALOGUE, LOCALES } from './i18n/index.ts';

const state = (patch: Partial<StageState>): StageState => ({
  stage: 'reality',
  number: 6,
  status: 'in_progress',
  missing_count: 2,
  items: [
    {
      key: 'reality_shot_to_check',
      params: { code: '1.4' },
      link: 'planos/1.4',
      blocking: true,
    },
    {
      key: 'reality_shot_to_check',
      params: { code: '2.6' },
      link: 'planos/2.6',
      blocking: true,
    },
  ],
  stats: [
    { key: 'reality_safe', value: 13, total: null },
    { key: 'locations_with_coords', value: 0, total: 34 },
  ],
  prompt: { key: 'prompt_reality', params: { title: 'T', n: 2, codes: '1.4, 2.6' } },
  ...patch,
});

test('the catalogue has a message for every item, stat, stage and prompt, in every locale', () => {
  for (const locale of LOCALES) {
    const chain = CATALOGUE[locale].chain;
    for (const key of ITEM_KEYS) assert.ok(chain.items[key], `${locale}: item ${key}`);
    for (const key of STAT_KEYS) assert.ok(chain.stats[key], `${locale}: stat ${key}`);
    for (const stage of STAGES) {
      assert.ok(chain.stages[stage].description, `${locale}: stage ${stage}`);
      assert.ok(CATALOGUE[locale].enums.stage[stage], `${locale}: enum ${stage}`);
      const prompts = chain.prompts as Record<string, string>;
      assert.ok(prompts[`prompt_${stage}`], `${locale}: prompt ${stage}`);
    }
  }
});

test('parseStage accepts the eleven stages and nothing else', () => {
  assert.equal(parseStage('reality'), 'reality');
  assert.equal(parseStage('nope'), null);
  assert.equal(parseStage(undefined), null);
  assert.equal(STAGES.length, 11);
});

test('items, stats and prompts render from the catalogue', () => {
  const t = CATALOGUE.es;
  const s = state({});
  assert.equal(itemText(t, s.items[0] as never), 'El plano 1.4 está por comprobar.');
  assert.equal(statsLine(t, 'es', s.stats), '13 seguros · 0 / 34 con coordenadas');
  assert.match(
    promptText(t, s) ?? '',
    /Comprueba los 2 planos por comprobar de «T» \(1\.4, 2\.6\)/,
  );
  assert.match(promptText(CATALOGUE.en, s) ?? '', /Check the 2 shots to check in “T”/);
});

test('summary line names the first missing item and how many more; done says so', () => {
  const t = CATALOGUE.es;
  assert.equal(summaryLine(t, 'es', state({})), 'El plano 1.4 está por comprobar. (y 1 más)');
  const done = state({ status: 'done', missing_count: 0, items: [] });
  assert.equal(summaryLine(t, 'es', done), 'Ningún plano por comprobar');
  assert.equal(promptText(t, done), null);
});

test('chain type matches what the API sends', () => {
  const chain: Chain = {
    kind: 'video',
    stages: [state({})],
    current: 'reality',
    done_count: 0,
    total: 1,
  };
  assert.equal(chain.stages[0]?.stage, 'reality');
});

test('cardFacts reads the stage number and the reality warnings of a chain', () => {
  const reality = state({
    stats: [
      { key: 'reality_to_check', value: 6, total: null },
      { key: 'locations_with_coords', value: 0, total: 34 },
    ],
  });
  const chain = {
    kind: 'video',
    stages: [reality],
    current: 'reality',
    done_count: 5,
    total: 11,
  } as Chain;
  assert.deepEqual(cardFacts(chain), { number: 6, toCheck: 6, noCoords: 34 });
  assert.deepEqual(cardFacts({ ...chain, current: null }), {
    number: null,
    toCheck: 6,
    noCoords: 34,
  });
  assert.deepEqual(cardFacts(null), { number: null, toCheck: 0, noCoords: 0 });
});
