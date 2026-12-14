// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { CATALOGUE } from './i18n/index.ts';
import { SUN_DEFAULTS } from './settings.ts';
import { accountHubLines, type HubInput, hubLines } from './settingsHub.ts';

const base: HubInput = {
  checklists: { before_leaving: ['a'], sounds: ['b'], permits: [] },
  sun: SUN_DEFAULTS,
  tidesOn: true,
  assistantEnabled: true,
  missingKeys: 1,
  spend: { committed: 38.4, cap: 120 },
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

test('Personas counts the people and Invitaciones the pending ones, with no line at zero', () => {
  assert.equal(hubLines(base, es, 'es').members?.text, '6 personas');
  assert.equal(hubLines(base, es, 'es').invitations?.text, '3 invitaciones');
  assert.equal(hubLines({ ...base, invitations: 0 }, es, 'es').invitations, null);
  assert.equal(hubLines({ ...base, people: null }, es, 'es').members, null);
});

test('tides state, and no lines for what moved to Cuenta', () => {
  assert.equal(hubLines({ ...base, tidesOn: false }, es, 'es').tides?.text, 'Apagadas');
  const lines = hubLines(base, es, 'es');
  assert.equal('tokens' in lines, false);
  assert.equal('notifications' in lines, false);
});

test('Cuenta lines: email, language and theme, notifications and the token count', () => {
  const input = {
    email: 'ana@example.com',
    locale: 'es' as const,
    themeLabel: 'Sistema',
    tokenCount: 3,
  };
  const lines = accountHubLines(input, es, 'es');
  assert.equal(lines.profile?.text, 'ana@example.com');
  assert.equal(lines.preferences?.text, 'Español · Sistema');
  assert.equal(lines.notifications?.text, 'Menciones y respuestas');
  assert.equal(lines.mcp?.text, '3 activos');
  assert.equal(lines.plan?.text, 'Tu plan y los créditos de IA');
  assert.equal(accountHubLines({ ...input, tokenCount: null }, es, 'es').mcp, null);
  assert.equal(accountHubLines({ ...input, email: null }, es, 'es').profile, null);
  assert.equal(
    accountHubLines({ ...input, locale: 'en' }, en, 'en').preferences?.text,
    'English · Sistema',
  );
});
