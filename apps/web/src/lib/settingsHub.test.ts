// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { CATALOGUE } from './i18n/index.ts';
import { SUN_DEFAULTS } from './settings.ts';
import { type HubInput, hubLines } from './settingsHub.ts';

const base: HubInput = {
  checklists: { before_leaving: ['a'], sounds: ['b'], permits: [] },
  sun: SUN_DEFAULTS,
  tidesOn: true,
  assistantEnabled: true,
  missingKeys: 1,
  spend: { committed: 38.4, cap: 120 },
  tokenCount: 3,
  people: 6,
  invitations: 3,
};
const es = CATALOGUE.es.settings.hub;
const en = CATALOGUE.en.settings.hub;

test('counts the lists that have lines, with the right plural', () => {
  assert.equal(hubLines(base, es, 'es').checklists?.text, '2 listas');
  const one = { ...base, checklists: { before_leaving: ['a'], sounds: [], permits: [] } };
  assert.equal(hubLines(one, es, 'es').checklists?.text, '1 lista');
});

test('a missing key warns, none missing is all set', () => {
  assert.deepEqual(hubLines(base, es, 'es').keys, { text: '1 sin clave', tone: 'warn' });
  assert.deepEqual(hubLines({ ...base, missingKeys: 0 }, es, 'es').keys, { text: 'Todo en orden' });
  assert.equal(hubLines({ ...base, missingKeys: null }, es, 'es').keys, null);
});

test('spend reads month spend against the cap, or says there is no cap', () => {
  assert.match(hubLines(base, es, 'es').spend?.text ?? '', /38,40.*de.*120,00/);
  assert.match(
    hubLines({ ...base, spend: { committed: 1, cap: null } }, es, 'es').spend?.text ?? '',
    /sin tope/,
  );
  assert.equal(hubLines({ ...base, spend: null }, es, 'es').spend, null);
});

test('sun says whether the bands are the defaults', () => {
  assert.equal(hubLines(base, en, 'en').sun?.text, 'Default bands');
  assert.equal(
    hubLines({ ...base, sun: { ...SUN_DEFAULTS, blue: -3 } }, en, 'en').sun?.text,
    'Custom bands',
  );
});

test('team joins people and invitations, and drops invitations at zero', () => {
  assert.equal(hubLines(base, es, 'es').team?.text, '6 personas, 3 invitaciones');
  assert.equal(hubLines({ ...base, invitations: 0 }, es, 'es').team?.text, '6 personas');
  assert.equal(hubLines({ ...base, people: null }, es, 'es').team, null);
});

test('tokens count and tides state', () => {
  assert.equal(hubLines(base, es, 'es').tokens?.text, '3 activos');
  assert.equal(hubLines({ ...base, tidesOn: false }, es, 'es').tides?.text, 'Apagadas');
});
