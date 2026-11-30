// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { CATALOGUE } from '../../lib/i18n/index.ts';
import { EMPTY_MENTION_SOURCES, type MentionSources } from './assistantClient.ts';
import { MAX_MENTION_REF, MAX_MENTIONS, MAX_TEXT_CHARS, SPECIALISTS } from './assistantModel.ts';
import {
  addMention,
  buildMentionOptions,
  COMPOSER_MIN_HEIGHT,
  composerHeight,
  counterState,
  expandSlash,
  expandTypedSlash,
  filterMentions,
  filterSlash,
  isSendKey,
  menuKey,
  parseMentionTrigger,
  parseSlash,
  removeMention,
  removeMentionTrigger,
  SLASH_COMMANDS,
  slashItems,
} from './composer.ts';

const es = CATALOGUE.es.assistant;
const en = CATALOGUE.en.assistant;

// --- slash commands ---------------------------------------------------------------------------

test('every command has words in both languages and its prompt fits the 2000 characters', () => {
  for (const copy of [es, en]) {
    for (const { id } of SLASH_COMMANDS) {
      const item = copy.chat.slash.items[id];
      assert.ok(item.command && /^[\p{L}\p{N}_-]+$/u.test(item.command), `${id} command`);
      assert.ok(item.label.length > 0, `${id} label`);
      assert.ok(item.prompt.length > 20 && item.prompt.length <= 600, `${id} prompt length`);
    }
  }
});

test('every specialist has commands, and the names are unique among its commands', () => {
  for (const specialist of SPECIALISTS) {
    for (const copy of [es, en]) {
      const items = slashItems(copy.chat.slash, specialist);
      assert.ok(items.length >= 3, `${specialist}: ${items.length}`);
      assert.equal(new Set(items.map((i) => i.command)).size, items.length);
    }
  }
  const director = slashItems(es.chat.slash, 'director').map((i) => i.command);
  assert.ok(director.includes('revisar') && director.includes('proponer-planos'));
  assert.ok(!director.includes('gasto'));
  assert.ok(slashItems(es.chat.slash, 'art_director').some((i) => i.command === 'gasto'));
  assert.ok(slashItems(en.chat.slash, 'first_ad').some((i) => i.command === 'order-light'));
});

test('the menu is open while the whole draft is a slash and a word', () => {
  assert.deepEqual(parseSlash('/'), { query: '' });
  assert.deepEqual(parseSlash('/rev'), { query: 'rev' });
  assert.deepEqual(parseSlash('/proponer-planos'), { query: 'proponer-planos' });
  assert.deepEqual(parseSlash('/ó'), { query: 'ó' });
  for (const closed of ['', 'hola', ' /rev', '/rev ', '/rev algo', 'a /rev', '//x', '/a/b']) {
    assert.equal(parseSlash(closed), null, JSON.stringify(closed));
  }
});

test('filtering: names that start with the query first, then labels, accents ignored', () => {
  const items = slashItems(es.chat.slash, 'director');
  assert.equal(filterSlash(items, '').length, items.length);
  assert.equal(filterSlash(items, 'rev')[0]?.command, 'revisar');
  assert.equal(filterSlash(items, 'REV')[0]?.command, 'revisar');
  assert.equal(filterSlash(items, 'luz')[0]?.command, 'ordenar-luz'); // by label
  assert.deepEqual(filterSlash(items, 'zzz'), []);
  const starts = filterSlash(items, 'p').map((i) => i.command);
  assert.ok(
    starts.indexOf('pendientes') < starts.indexOf('revisar') || !starts.includes('revisar'),
  );
});

test('choosing a command expands to its prompt; text after it is appended, never past 2000', () => {
  const item = slashItems(es.chat.slash, 'director')[0];
  assert.ok(item);
  assert.equal(expandSlash(item), item.prompt);
  assert.equal(
    expandSlash(item, '  la luz del atardecer '),
    `${item.prompt}\n\nla luz del atardecer`,
  );
  assert.equal(expandSlash(item, 'x'.repeat(5000)).length, MAX_TEXT_CHARS);
  for (const copy of [es, en]) {
    for (const specialist of SPECIALISTS) {
      for (const i of slashItems(copy.chat.slash, specialist)) {
        assert.ok(expandSlash(i, 'y'.repeat(3000)).length <= MAX_TEXT_CHARS);
      }
    }
  }
});

test('a command typed in full is expanded on send; anything else is left alone', () => {
  const items = slashItems(es.chat.slash, 'director');
  const review = items.find((i) => i.command === 'revisar');
  assert.ok(review);
  assert.equal(expandTypedSlash('/revisar', items), review.prompt);
  assert.equal(expandTypedSlash('/REVISAR la luz', items), `${review.prompt}\n\nla luz`);
  assert.equal(expandTypedSlash('/desconocido algo', items), '/desconocido algo');
  assert.equal(expandTypedSlash('hola /revisar', items), 'hola /revisar');
  assert.equal(expandTypedSlash('', items), '');
});

// --- mentions ---------------------------------------------------------------------------------

test('@ opens the menu at the start or after a space, with a query without spaces', () => {
  assert.deepEqual(parseMentionTrigger('@', 1), { start: 0, end: 1, query: '' });
  assert.deepEqual(parseMentionTrigger('mira @1.', 8), { start: 5, end: 8, query: '1.' });
  assert.deepEqual(parseMentionTrigger('mira @faro y más', 10), {
    start: 5,
    end: 10,
    query: 'faro',
  });
  assert.equal(parseMentionTrigger('mira @faro y más', 16), null); // the caret moved on
  assert.equal(parseMentionTrigger('correo@dominio', 14), null); // not after a space
  assert.equal(parseMentionTrigger('hola', 4), null);
  assert.equal(parseMentionTrigger('@@', 2), null);
});

test('removing the trigger leaves the rest of the text and puts the caret where it was', () => {
  const trigger = parseMentionTrigger('mira @fa ahora', 8);
  assert.ok(trigger);
  assert.deepEqual(removeMentionTrigger('mira @fa ahora', trigger), {
    text: 'mira ahora',
    caret: 5,
  });
  const first = parseMentionTrigger('@1', 2);
  assert.ok(first);
  assert.deepEqual(removeMentionTrigger('@1', first), { text: '', caret: 0 });
});

const SOURCES: MentionSources = {
  shots: [
    { code: '1.1', what: 'Faro al amanecer' },
    { code: '2.3', what: null },
  ],
  parts: [{ order: 1, name: 'Antes del día' }],
  sites: [{ name: 'Faro de Cabo Mayor' }, { name: 'x'.repeat(200) }],
  permits: [{ entity: 'Capitanía' }],
  voiceBlocks: [{ code: 'V1', text: 'Esta casa mía' }],
  people: [{ name: 'Ana', role: 'actriz' }],
  references: [
    { id: 'r-1', title: 'Ref corta' },
    { id: 'r-2', title: 'z'.repeat(120) },
  ],
  gear: [{ id: 'g-1', name: 'Mavic 4 Pro' }],
};

test('options come from every kind; a ref over 80 characters is dropped unless there is a short id', () => {
  const options = buildMentionOptions(SOURCES);
  const kinds = new Set(options.map((o) => o.kind));
  for (const k of [
    'shot',
    'part',
    'site',
    'permit',
    'voice_block',
    'person',
    'reference',
    'gear',
  ]) {
    assert.ok(kinds.has(k as never), k);
  }
  assert.ok(options.every((o) => o.ref.length >= 1 && o.ref.length <= MAX_MENTION_REF));
  // The 200-character site cannot be a ref; the long reference falls back to its id.
  assert.ok(!options.some((o) => o.kind === 'site' && o.label.startsWith('xxxx')));
  assert.equal(options.find((o) => o.kind === 'reference' && o.ref === 'r-2')?.ref, 'r-2');
  assert.equal(options.find((o) => o.kind === 'part')?.ref, '1'); // the part's order
  assert.ok(options.every((o) => o.label.length <= 60));
  assert.deepEqual(buildMentionOptions(EMPTY_MENTION_SOURCES), []);
});

test('filtering mentions: label start, then label/hint/kind containing, accents ignored, limited', () => {
  const options = buildMentionOptions(SOURCES);
  assert.equal(filterMentions(options, 'faro')[0]?.ref, 'Faro de Cabo Mayor');
  assert.ok(filterMentions(options, 'amanecer').some((o) => o.ref === '1.1')); // by hint
  assert.ok(filterMentions(options, 'antes').some((o) => o.kind === 'part'));
  assert.ok(filterMentions(options, 'MAVIC').some((o) => o.kind === 'gear'));
  assert.deepEqual(filterMentions(options, 'qqqq'), []);
  assert.equal(filterMentions(options, '', 3).length, 3);
});

test('chips: no duplicates (case blind), at most ten, removable', () => {
  const options = buildMentionOptions(SOURCES);
  const shot = options.find((o) => o.kind === 'shot');
  assert.ok(shot);
  let chips = addMention([], shot);
  assert.equal(chips.length, 1);
  assert.equal(addMention(chips, { ...shot, ref: shot.ref.toUpperCase() }).length, 1);
  chips = addMention(chips, options.find((o) => o.kind === 'gear') ?? shot);
  assert.equal(chips.length, 2);
  assert.equal(removeMention(chips, chips[0] ?? shot).length, 1);
  let many = [] as typeof chips;
  for (let i = 0; i < 25; i += 1) {
    many = addMention(many, { kind: 'shot', ref: `9.${i}`, label: `9.${i}`, hint: null });
  }
  assert.equal(many.length, MAX_MENTIONS);
});

// --- keys, counter and size -------------------------------------------------------------------

test('Enter sends, Shift+Enter is a new line, ⌘/Ctrl+Enter sends, IME composition never sends', () => {
  assert.equal(isSendKey({ key: 'Enter', shiftKey: false }), true);
  assert.equal(isSendKey({ key: 'Enter', shiftKey: true }), false);
  assert.equal(isSendKey({ key: 'Enter', shiftKey: false, isComposing: true }), false);
  assert.equal(isSendKey({ key: 'Enter', shiftKey: false, altKey: true }), false);
  assert.equal(isSendKey({ key: 'a', shiftKey: false }), false);
});

test('an open menu: arrows wrap, Enter and Tab accept, Escape closes, other keys pass', () => {
  assert.deepEqual(menuKey('ArrowDown', 0, 3), { type: 'move', index: 1 });
  assert.deepEqual(menuKey('ArrowDown', 2, 3), { type: 'move', index: 0 });
  assert.deepEqual(menuKey('ArrowUp', 0, 3), { type: 'move', index: 2 });
  assert.deepEqual(menuKey('Enter', 1, 3), { type: 'accept' });
  assert.deepEqual(menuKey('Tab', 1, 3), { type: 'accept' });
  assert.deepEqual(menuKey('Escape', 1, 3), { type: 'close' });
  assert.equal(menuKey('a', 0, 3), null);
  // An empty menu only answers Escape: Enter must still send.
  assert.equal(menuKey('Enter', 0, 0), null);
  assert.deepEqual(menuKey('Escape', 0, 0), { type: 'close' });
});

test('the counter warns at 90 % and errors past the limit', () => {
  assert.equal(counterState(0), 'ok');
  assert.equal(counterState(1799), 'ok');
  assert.equal(counterState(1800), 'near');
  assert.equal(counterState(2000), 'near');
  assert.equal(counterState(2001), 'over');
});

test('the box grows with its text up to 40 % of the panel, never below its minimum', () => {
  assert.equal(composerHeight(10, 800), COMPOSER_MIN_HEIGHT);
  assert.equal(composerHeight(100, 800), 100);
  assert.equal(composerHeight(900, 800), 320);
  assert.equal(composerHeight(900, 100), COMPOSER_MIN_HEIGHT);
  assert.equal(composerHeight(100.2, 800), 101);
});
