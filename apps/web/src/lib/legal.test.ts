// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { mkdir, mkdtemp, rm, symlink, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { after, before, test } from 'node:test';
import {
  isLegalDocName,
  listLegalDocs,
  localeOrder,
  parseLegal,
  privacyLocation,
  readLegalDoc,
  renderLegalMarkdown,
} from './legal.ts';

let dir = '';

before(async () => {
  dir = await mkdtemp(join(tmpdir(), 'lw-legal-'));
  await writeFile(join(dir, 'terminos.es.md'), '# Términos\n\nTexto **uno**.\n');
  await writeFile(join(dir, 'terminos.en.md'), '---\ntitle: "Terms"\n---\n\nBody one.\n');
  // Only in Spanish: English users fall back to it.
  await writeFile(join(dir, 'aviso-legal.es.md'), '# Aviso legal\n\nTitular.\n');
  // Not documents: wrong locale, wrong case, wrong shape.
  await writeFile(join(dir, 'x.fr.md'), '# no\n');
  await writeFile(join(dir, 'Cookies.es.md'), '# no\n');
  await writeFile(join(dir, 'notes.txt'), 'no');
  await writeFile(join(dir, 'secreto.es.md'), '# Secreto\n');
  // A file outside the directory must stay unreachable by name.
  await writeFile(join(dir, '..', 'lw-legal-outside.es.md'), '# Fuera\n');
  // A ConfigMap mount exposes files as symlinks into a hidden directory: they must work.
  await mkdir(join(dir, '..data'));
  await writeFile(join(dir, '..data', 'privacidad.es.md'), '# Privacidad\n');
  await symlink(join('..data', 'privacidad.es.md'), join(dir, 'privacidad.es.md'));
});

after(async () => {
  await rm(dir, { recursive: true, force: true });
  await rm(join(dir, '..', 'lw-legal-outside.es.md'), { force: true });
});

test('doc names: strict lowercase with single hyphens', () => {
  for (const ok of ['terminos', 'aviso-legal', 'a1', 'cookies-v2'])
    assert.ok(isLegalDocName(ok), ok);
  for (const bad of [
    '',
    '..',
    '../x',
    '..%2fx',
    'a/b',
    'a\\b',
    'Terminos',
    '-a',
    'a-',
    'a--b',
    'a.b',
    'a b',
    'a\0b',
    'x'.repeat(65),
  ])
    assert.equal(isLegalDocName(bad), false, JSON.stringify(bad));
});

test('a valid document renders in the user language', async () => {
  const es = await readLegalDoc(dir, 'terminos', 'es');
  assert.ok(es);
  assert.equal(es.locale, 'es');
  assert.equal(es.title, 'Términos');
  assert.match(es.html, /<strong>uno<\/strong>/);
  // The leading "# Title" is the page title, not repeated in the body.
  assert.doesNotMatch(es.html, /<h1/);
  const en = await readLegalDoc(dir, 'terminos', 'en');
  assert.equal(en?.locale, 'en');
  assert.equal(en?.title, 'Terms');
});

test('a missing language falls back to the other one', async () => {
  const doc = await readLegalDoc(dir, 'aviso-legal', 'en');
  assert.equal(doc?.locale, 'es');
  assert.equal(doc?.title, 'Aviso legal');
  assert.deepEqual(localeOrder('en'), ['en', 'es']);
});

test('nonexistent and malicious names give null (the page answers 404)', async () => {
  assert.equal(await readLegalDoc(dir, 'no-existe', 'es'), null);
  assert.equal(await readLegalDoc(dir, '../lw-legal-outside', 'es'), null);
  assert.equal(await readLegalDoc(dir, '..%2flw-legal-outside', 'es'), null);
  assert.equal(await readLegalDoc(dir, 'Cookies', 'es'), null);
  assert.equal(await readLegalDoc(dir, 'x', 'es'), null);
});

test('without LEGAL_DIR there is nothing: no document and no links', async () => {
  assert.equal(await readLegalDoc(null, 'terminos', 'es'), null);
  assert.deepEqual(await listLegalDocs(null, 'es'), []);
  assert.deepEqual(await listLegalDocs(join(dir, 'no-such-dir'), 'es'), []);
});

test('the index lists existing documents with their title in the user language', async () => {
  assert.deepEqual(await listLegalDocs(dir, 'es'), [
    { doc: 'aviso-legal', title: 'Aviso legal' },
    { doc: 'privacidad', title: 'Privacidad' },
    { doc: 'secreto', title: 'Secreto' },
    { doc: 'terminos', title: 'Términos' },
  ]);
  const en = await listLegalDocs(dir, 'en');
  assert.equal(en.find((l) => l.doc === 'terminos')?.title, 'Terms');
});

test('symlinked files (ConfigMap mounts) are read', async () => {
  assert.equal((await readLegalDoc(dir, 'privacidad', 'es'))?.title, 'Privacidad');
});

test('title: front matter wins, then a first-line heading, then the file name', () => {
  assert.deepEqual(parseLegal('---\ntitle: A\n---\n# B\n\ntext', 'x'), {
    title: 'A',
    body: '# B\n\ntext',
  });
  assert.equal(parseLegal('# B\n\ntext', 'x').title, 'B');
  assert.equal(parseLegal('text\n\n# later heading', 'fallback').title, 'fallback');
  assert.equal(parseLegal('﻿# Con BOM\r\n\r\ntext', 'x').title, 'Con BOM');
});

test('the renderer drops raw HTML and unsafe links', () => {
  const html = renderLegalMarkdown(
    '<script>alert(1)</script>\n\n<img src=x onerror=alert(1)>\n\n[mal](javascript:alert(1)) [bien](/legal/x) [fuera](https://example.com) [mail](mailto:a@b.c)',
  );
  assert.doesNotMatch(html, /<script/i);
  assert.doesNotMatch(html, /<img/i);
  assert.doesNotMatch(html, /href="javascript:/i);
  assert.match(html, /href="\/legal\/x"/);
  assert.match(html, /href="https:\/\/example\.com" rel="noopener noreferrer"/);
  assert.doesNotMatch(html, /mailto:a@b\.c" rel/);
});

test('the short privacy link goes to the operator document, or nowhere', async () => {
  assert.equal(await privacyLocation(dir, 'es'), '/legal/privacidad');
  // Only in Spanish: the English link still finds it.
  assert.equal(await privacyLocation(dir, 'en'), '/legal/privacidad');
  assert.equal(await privacyLocation(null, 'es'), null);
  const empty = await mkdtemp(join(tmpdir(), 'lw-legal-empty-'));
  try {
    assert.equal(await privacyLocation(empty, 'es'), null);
  } finally {
    await rm(empty, { recursive: true, force: true });
  }
});
