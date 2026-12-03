// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { safeHref, toHtml, toText } from './portableText.ts';

const block = (text: string, extra: Record<string, unknown> = {}) => ({
  _type: 'block',
  style: 'normal',
  children: [{ _type: 'span', text, marks: [] }],
  markDefs: [],
  ...extra,
});

test('paragraphs, headings and quotes', () => {
  const html = toHtml([
    block('Hola'),
    block('Luz', { style: 'h2' }),
    block('Cita', { style: 'blockquote' }),
  ]);
  assert.equal(html, '<p>Hola</p>\n<h2>Luz</h2>\n<blockquote><p>Cita</p></blockquote>');
});

test('everything is escaped, nothing passes through', () => {
  assert.equal(
    toHtml([block('<script>alert(1)</script> & "x"')]),
    '<p>&lt;script&gt;alert(1)&lt;/script&gt; &amp; &quot;x&quot;</p>',
  );
});

test('marks and safe links', () => {
  const html = toHtml([
    {
      _type: 'block',
      style: 'normal',
      markDefs: [
        { _key: 'a', _type: 'link', href: 'https://lightwake.app/x' },
        { _key: 'b', _type: 'link', href: 'javascript:alert(1)' },
      ],
      children: [
        { _type: 'span', text: 'fuerte', marks: ['strong'] },
        { _type: 'span', text: ' enlace', marks: ['a'] },
        { _type: 'span', text: ' malo', marks: ['b'] },
      ],
    },
  ]);
  assert.equal(
    html,
    '<p><strong>fuerte</strong><a href="https://lightwake.app/x" rel="noopener"> enlace</a> malo</p>',
  );
});

test('consecutive list items share one list; a new kind opens another', () => {
  const html = toHtml([
    block('uno', { listItem: 'bullet' }),
    block('dos', { listItem: 'bullet' }),
    block('tres', { listItem: 'number' }),
    block('fin'),
  ]);
  assert.equal(
    html,
    '<ul>\n<li>uno</li>\n<li>dos</li>\n</ul>\n<ol>\n<li>tres</li>\n</ol>\n<p>fin</p>',
  );
});

test('unknown blocks are dropped and empty paragraphs skipped', () => {
  assert.equal(toHtml([{ _type: 'image' }, block('  '), block('ok')]), '<p>ok</p>');
  assert.equal(toHtml('nope'), '');
});

test('safeHref keeps http(s) and mailto only', () => {
  assert.equal(safeHref('mailto:a@b.es'), 'mailto:a@b.es');
  assert.equal(safeHref('data:text/html,x'), null);
  assert.equal(safeHref('/relative'), null);
});

test('toText flattens the body', () => {
  assert.equal(toText([block('Hola'), block('  mundo ')]), 'Hola mundo');
});
