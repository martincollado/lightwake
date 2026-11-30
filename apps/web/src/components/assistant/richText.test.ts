// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MAX_RICH_CHARS, parseInline, parseRichText, renderRichText } from './richText.ts';

const html = (text: string) => renderToStaticMarkup(renderRichText(text));

test('paragraphs, bold, italic and inline code', () => {
  const out = html('Hola **negrita** y *cursiva* con `1.3`.\n\nOtro párrafo');
  assert.match(out, /<strong>negrita<\/strong>/);
  assert.match(out, /<em>cursiva<\/em>/);
  assert.match(out, /<code[^>]*>1\.3<\/code>/);
  assert.equal((out.match(/<p /g) ?? []).length, 2);
});

test('one-level lists, ordered and unordered', () => {
  const blocks = parseRichText('- uno\n- dos\n\n1. a\n2. b');
  assert.deepEqual(
    blocks.map((b) => b.t),
    ['ul', 'ol'],
  );
  const out = html('- uno\n- dos');
  assert.equal((out.match(/<li>/g) ?? []).length, 2);
});

test('HTML in a reply is escaped, never injected', () => {
  const out = html('<img src=x onerror=alert(1)> <script>alert(1)</script> **<b>x</b>**');
  assert.ok(!out.includes('<img'));
  assert.ok(!out.includes('<script'));
  assert.match(out, /&lt;img src=x onerror=alert\(1\)&gt;/);
  assert.ok(!/<b>/.test(out));
});

test('links and images stay literal text, never anchors or <img>', () => {
  const out = html('[a](http://x.test) ![i](http://x.test/i.png)');
  assert.ok(!out.includes('<a '));
  assert.ok(!out.includes('<img'));
  assert.match(out, /\[a\]\(http:\/\/x\.test\)/);
});

test('snake_case and a year at the start are not formatting', () => {
  assert.deepEqual(parseInline('mi_variable_x'), [{ t: 'text', v: 'mi_variable_x' }]);
  assert.equal(parseRichText('2026. Un año')[0]?.t, 'p');
});

test('unclosed marks are literal', () => {
  assert.deepEqual(parseInline('a **b'), [{ t: 'text', v: 'a **b' }]);
  assert.deepEqual(parseInline('a `b'), [{ t: 'text', v: 'a `b' }]);
});

test('parsing is linear on adversarial input', () => {
  const sizes = [20_000, 40_000];
  const times = sizes.map((n) => {
    const text = `${'*a _b `c '.repeat(n / 9)}`;
    const start = performance.now();
    parseRichText(text);
    return performance.now() - start;
  });
  // Doubling the input must not come near quadrupling the time (generous bound for CI noise).
  assert.ok(times[1] !== undefined && times[0] !== undefined);
  assert.ok((times[1] as number) < (times[0] as number) * 3 + 50, `times: ${times.join(', ')}`);
  const long = 'x'.repeat(200_000);
  const start = performance.now();
  parseRichText(`${'**'.repeat(50_000)}${long}`);
  assert.ok(performance.now() - start < 1000);
});

// --- the chat subset: headings, fences, tables, quotes -----------------------------------------

test('headings become h4-h6 elements (never h1-h3, which belong to the page)', () => {
  const out = html('# Uno\n\n## Dos\n\n### Tres\n\n###### Seis');
  assert.equal((out.match(/<h4/g) ?? []).length, 2);
  assert.equal((out.match(/<h5/g) ?? []).length, 1);
  assert.equal((out.match(/<h6/g) ?? []).length, 1);
  assert.ok(!/<h[123]/.test(out));
  assert.deepEqual(parseRichText('#nospace')[0]?.t, 'p');
  assert.deepEqual(parseRichText('####### siete')[0]?.t, 'p');
  assert.match(html('## con **negrita**'), /<strong>negrita<\/strong>/);
});

test('fenced code keeps its text verbatim, with its language, and is never parsed inside', () => {
  const blocks = parseRichText(
    'antes\n```ts\nconst a = **b**; <b>x</b>\n\n  indentado\n```\ndespués',
  );
  assert.deepEqual(
    blocks.map((b) => b.t),
    ['p', 'code', 'p'],
  );
  const code = blocks[1];
  assert.ok(code?.t === 'code');
  assert.equal(code.lang, 'ts');
  assert.equal(code.v, 'const a = **b**; <b>x</b>\n\n  indentado');
  const out = html('```\n<script>alert(1)</script>\n```');
  assert.ok(!out.includes('<script'));
  assert.match(out, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
  assert.match(out, /<pre/);
});

test('a fence still being streamed (no closing line) renders as code; ~~~ and longer fences work', () => {
  const open = parseRichText('```py\nprint(1)');
  assert.ok(open[0]?.t === 'code' && open[0].v === 'print(1)');
  const tilde = parseRichText('~~~\na\n~~~\nfin');
  assert.deepEqual(
    tilde.map((b) => b.t),
    ['code', 'p'],
  );
  // A shorter fence inside a longer one does not close it.
  const nested = parseRichText('````\n```\ndentro\n```\n````');
  assert.ok(nested[0]?.t === 'code' && nested[0].v === '```\ndentro\n```');
});

test('a code block can be drawn by the caller (the panel adds a copy button)', () => {
  const seen: string[] = [];
  const out = renderToStaticMarkup(
    renderRichText('```js\nx\n```', {
      renderCode: (code, lang, key) => {
        seen.push(`${lang}:${code}`);
        return createElement('figure', { key, 'data-custom': 'yes' }, code);
      },
    }),
  );
  assert.deepEqual(seen, ['js:x']);
  assert.match(out, /data-custom="yes"/);
});

test('tables: header, alignment, ragged rows, escaped pipes and code with pipes', () => {
  const md =
    '| Plano | Luz | Nota |\n|:--|:-:|--:|\n| 1.1 | `a|b` | uno \\| dos |\n| 1.2 | solo dos |';
  const [table] = parseRichText(md);
  assert.ok(table?.t === 'table');
  assert.deepEqual(table.align, ['left', 'center', 'right']);
  assert.equal(table.head.length, 3);
  assert.equal(table.rows.length, 2);
  assert.equal(table.rows[1]?.length, 3); // padded
  const out = html(md);
  assert.match(out, /<table/);
  assert.equal((out.match(/<th[ >]/g) ?? []).length, 3);
  assert.match(out, /<code[^>]*>a\|b<\/code>/);
  assert.match(out, /uno \| dos/);
  assert.match(out, /text-align:center/);
  // The scroll region can be reached by keyboard.
  assert.match(out, /tabindex="0"/);
});

test('things that look a bit like tables are paragraphs', () => {
  for (const text of ['a | b', 'a | b\n---', 'a | b\n|--|--|--|', 'solo texto\n|---|']) {
    assert.ok(!parseRichText(text).some((b) => b.t === 'table'), JSON.stringify(text));
  }
});

test('quotes and rules', () => {
  const [quote, rule] = parseRichText('> una **cita**\n> sigue\n\n---');
  assert.ok(quote?.t === 'quote');
  assert.equal(rule?.t, 'hr');
  assert.match(html('> hola'), /<blockquote/);
  // A quote inside a quote does not nest further.
  const deep = parseRichText('> a\n> > b');
  assert.ok(deep[0]?.t === 'quote');
  assert.ok(parseRichText('* * *')[0]?.t === 'hr');
  assert.ok(parseRichText('- a\n- b')[0]?.t === 'ul');
});

// --- the sanitizer ----------------------------------------------------------------------------

const DANGEROUS = [
  '<script>alert(1)</script>',
  '<img src=x onerror=alert(1)>',
  '<iframe src="javascript:alert(1)"></iframe>',
  '<a href="javascript:alert(1)">x</a>',
  '<svg onload=alert(1)>',
  '<style>*{display:none}</style>',
  '<div style="position:fixed">',
];

test("raw HTML of any kind is text: no element but the renderer's own is ever produced", () => {
  for (const evil of DANGEROUS) {
    for (const wrap of [
      evil,
      `# ${evil}`,
      `- ${evil}`,
      `| ${evil} | b |\n|---|---|\n| ${evil} | c |`,
      `**${evil}**`,
      `> ${evil}`,
    ]) {
      const out = html(wrap);
      assert.ok(
        !/<(script|img|iframe|a|svg|style|div style)\b/i.test(
          out.replace(/<div data-testid="rich-text"[^>]*>/, ''),
        ),
        `${wrap} -> ${out}`,
      );
      // An event handler would be an attribute of a real tag; typed text is escaped (&lt;...).
      assert.ok(!/<[^>]* on\w+=/i.test(out), wrap);
    }
  }
});

test('links never become anchors, whatever the scheme; images never become <img>', () => {
  for (const text of [
    '[x](javascript:alert(1))',
    '[x](JaVaScRiPt:alert(1))',
    '[x](data:text/html;base64,PHNjcmlwdD4=)',
    '[x](http://evil.test)',
    '<http://evil.test>',
    'https://evil.test/auto',
    '![alt](http://evil.test/p.png)',
    '![alt](javascript:alert(1))',
    '[![nested](http://e/i.png)](http://e)',
    '[ref]: http://evil.test\n\n[ref]',
  ]) {
    const out = html(text);
    assert.ok(!/<a[\s>]/.test(out), `${text} -> ${out}`);
    assert.ok(!/<img/.test(out), text);
    assert.ok(!/href=|src=/i.test(out), text);
  }
  // The text stays visible to the reader.
  assert.match(html('[x](javascript:alert(1))'), /\[x\]\(javascript:alert\(1\)\)/);
});

test('HTML entities are shown as typed, not decoded into markup', () => {
  const out = html('&lt;script&gt;alert(1)&lt;/script&gt; &amp; &#60;b&#62; <b>');
  assert.ok(!out.includes('<script'));
  assert.ok(!out.includes('<b>'));
  // React escapes the ampersand of the literal text, so what was typed is what shows.
  assert.match(out, /&amp;lt;script&amp;gt;/);
  assert.match(out, /&amp;#60;b&amp;#62;/);
});

test('control characters and odd unicode do not break the renderer', () => {
  const nasty = '\u0000\u001b[31m‮ RTL ​ zero width 😀 \ud800 lone';
  assert.doesNotThrow(() => html(nasty));
  assert.doesNotThrow(() => html(`\`\`\`\n${nasty}\n\`\`\``));
  assert.doesNotThrow(() => html(`| ${nasty} |\n|---|\n| ${nasty} |`));
});

test('a huge reply is cut and parsed in bounded time', () => {
  const big = `${'párrafo **negrita** y `código` con | pipes\n\n'.repeat(200_000)}fin`;
  assert.ok(big.length > 6_000_000);
  const started = performance.now();
  const blocks = parseRichText(big);
  const out = html(big);
  const took = performance.now() - started;
  assert.ok(took < 3000, `took ${took} ms`);
  assert.ok(blocks.length <= MAX_RICH_CHARS / 2);
  assert.ok(!out.includes('fin</p>'), 'the tail beyond the cap is not rendered');
  // One giant unbroken line, one giant table and one giant fence.
  const line = 'a'.repeat(5_000_000);
  assert.doesNotThrow(() => html(line));
  const rows = `| a | b |\n|---|---|\n${'| 1 | 2 |\n'.repeat(50_000)}`;
  const [table] = parseRichText(rows);
  assert.ok(table?.t === 'table' && table.rows.length <= 200);
  assert.doesNotThrow(() => html(`\`\`\`\n${'x\n'.repeat(500_000)}`));
});

test('adversarial inline marks stay linear', () => {
  const started = performance.now();
  for (const s of [
    '*'.repeat(40_000),
    '_a'.repeat(30_000),
    '**a '.repeat(20_000),
    '`'.repeat(40_000),
    '[]('.repeat(20_000),
  ]) {
    parseRichText(s);
  }
  assert.ok(performance.now() - started < 3000);
});
