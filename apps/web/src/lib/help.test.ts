// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { articleHref, excerpt, helpEntries, normalize, searchHelp } from './help.ts';
import { CATALOGUE, LOCALES } from './i18n/index.ts';

const entries = helpEntries(CATALOGUE.es.help.sections);

test('normalize drops accents, case and punctuation', () => {
  assert.equal(normalize('  Lápiz, GOMA… '), 'lapiz goma');
});

test('every locale indexes the same articles under the same ids', () => {
  const ids = (locale: (typeof LOCALES)[number]) =>
    helpEntries(CATALOGUE[locale].help.sections).map((e) => `${e.section}/${e.id}`);
  for (const locale of LOCALES) assert.deepEqual(ids(locale), ids('es'), locale);
});

test('every section has a title, a summary and no empty article', () => {
  for (const locale of LOCALES) {
    for (const [id, section] of Object.entries(CATALOGUE[locale].help.sections)) {
      assert.ok(section.title && section.summary, `${locale}:${id}`);
      for (const [articleId, article] of Object.entries(section.articles)) {
        assert.ok(article.title && article.body.length > 0, `${locale}:${id}/${articleId}`);
      }
    }
  }
});

test('search ignores accents and case and ranks a title hit first', () => {
  const found = searchHelp(entries, 'BOCETO');
  assert.ok(found.length >= 1);
  assert.equal(found[0]?.id, 'dibujar-un-boceto');
  assert.deepEqual(
    searchHelp(entries, 'lapiz').map((e) => e.id),
    searchHelp(entries, 'lápiz').map((e) => e.id),
  );
});

test('search needs every word, and a nonsense query finds nothing', () => {
  assert.deepEqual(searchHelp(entries, 'tinta dorada'), []);
  assert.ok(searchHelp(entries, 'tinta ámbar').length >= 1);
  assert.deepEqual(searchHelp(entries, 'b'), []);
  assert.deepEqual(searchHelp(entries, '   '), []);
});

test('search works in English over the English catalogue', () => {
  const en = helpEntries(CATALOGUE.en.help.sections);
  assert.equal(searchHelp(en, 'sketch')[0]?.id, 'dibujar-un-boceto');
});

test('excerpt picks the sentence with the word and stays short', () => {
  const text = 'Primera frase. Aquí sale el lápiz y nada más. Tercera.';
  assert.equal(excerpt(text, 'lapiz'), 'Aquí sale el lápiz y nada más.');
  assert.ok(excerpt('a'.repeat(400), 'zzz').length <= 150);
});

test('article links point at the section page, anchored', () => {
  assert.equal(
    articleHref({ section: 'lienzo', id: 'atajos-de-teclado' }),
    '/ayuda/lienzo#atajos-de-teclado',
  );
});
