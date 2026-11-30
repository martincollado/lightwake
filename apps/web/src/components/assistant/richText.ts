// SPDX-License-Identifier: AGPL-3.0-or-later
// Own rich-text subset for assistant replies (ADR-025 §6, extended for the chat): paragraphs, line
// breaks, headings, **bold**, *italic* / _italic_, `inline code` (shot codes such as `1.3`),
// fenced code blocks, one-level lists, tables, quotes and rules. No links, images or HTML: a
// `[text](url)`, a `![alt](url)` or a `<tag>` stays literal text, never an anchor, an <img> or an
// element. The tree is rendered with React elements only (never innerHTML), so markup in a reply
// is escaped by React, and the input is capped so a huge reply cannot stall the page.
// The parser is pure and linear: every unclosed mark is discovered once (`failed`) and closed
// spans are consumed once. Adapted from the owner's Hovercue studio parser.
import { createElement, type ReactNode } from 'react';

export type Inline =
  | { t: 'text'; v: string }
  | { t: 'br' }
  | { t: 'code'; v: string }
  /** What the gateway's guardrail put where it hid a value: `[EMAIL_REDACTED]` is `EMAIL`. */
  | { t: 'mask'; name: string }
  | { t: 'b'; c: Inline[] }
  | { t: 'i'; c: Inline[] };

export type Align = 'left' | 'center' | 'right' | null;

export type Block =
  | { t: 'p'; c: Inline[] }
  | { t: 'h'; level: number; c: Inline[] }
  | { t: 'ul'; items: Inline[][] }
  | { t: 'ol'; start: number; items: Inline[][] }
  | { t: 'code'; lang: string | null; v: string }
  | { t: 'table'; head: Inline[][]; align: Align[]; rows: Inline[][][] }
  | { t: 'quote'; blocks: Block[] }
  | { t: 'hr' };

/** A reply is cut here before it is parsed: the parser is linear, this bounds the work and the DOM. */
export const MAX_RICH_CHARS = 60_000;
const MAX_TABLE_COLS = 12;
const MAX_TABLE_ROWS = 200;

/** The gateway's placeholder for a hidden value (`[EMAIL_REDACTED]`, `[IBAN_EU_REDACTED]`). */
const MASK = /\[([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*?)_REDACTED\]/y;

const WS = /\s/;
const ALNUM = /[\p{L}\p{N}]/u;
const isWs = (ch: string | undefined) => ch === undefined || WS.test(ch);
const isAlnum = (ch: string | undefined) => ch !== undefined && ALNUM.test(ch);

interface Failed {
  triple: boolean;
  code: boolean;
  bold: boolean;
  star: boolean;
  under: boolean;
}

/** Closing `**`: the first `**` after the content that is not preceded by whitespace. */
function findBold(s: string, from: number): number {
  let k = from;
  for (;;) {
    const j = s.indexOf('**', k);
    if (j === -1) return -1;
    if (j > from && !isWs(s[j - 1])) return j;
    k = j + 1;
  }
}

/** Closing `*`: a lone `*` (not part of `**`) not preceded by whitespace. */
function findStar(s: string, from: number): number {
  let k = from;
  for (;;) {
    const j = s.indexOf('*', k);
    if (j === -1) return -1;
    if (s[j + 1] === '*') {
      k = j + 2;
      continue;
    }
    if (j > from && !isWs(s[j - 1]) && s[j - 1] !== '*') return j;
    k = j + 1;
  }
}

/** Closing `_`: not preceded by whitespace and not followed by a letter or digit (snake_case). */
function findUnder(s: string, from: number): number {
  let k = from;
  for (;;) {
    const j = s.indexOf('_', k);
    if (j === -1) return -1;
    if (j > from && !isWs(s[j - 1]) && !isAlnum(s[j + 1])) return j;
    k = j + 1;
  }
}

export function parseInline(s: string, allowBold = true, allowItalic = true): Inline[] {
  const out: Inline[] = [];
  const failed: Failed = { triple: false, code: false, bold: false, star: false, under: false };
  let buf = '';
  const flush = () => {
    if (buf) out.push({ t: 'text', v: buf });
    buf = '';
  };
  let i = 0;
  while (i < s.length) {
    const c = s[i] as string;
    if (c === '[') {
      MASK.lastIndex = i;
      const m = MASK.exec(s);
      if (m) {
        flush();
        out.push({ t: 'mask', name: m[1] as string });
        i += m[0].length;
        continue;
      }
    }
    if (c === '`' && !failed.code) {
      const j = s.indexOf('`', i + 1);
      if (j > i + 1) {
        flush();
        out.push({ t: 'code', v: s.slice(i + 1, j) });
        i = j + 1;
        continue;
      }
      if (j === -1) failed.code = true;
    } else if (
      c === '*' &&
      s[i + 1] === '*' &&
      s[i + 2] === '*' &&
      allowBold &&
      allowItalic &&
      !failed.triple &&
      !isWs(s[i + 3])
    ) {
      // ***bold italic***: closing `***` not preceded by whitespace.
      let k = i + 3;
      let j = -1;
      for (;;) {
        const f = s.indexOf('***', k);
        if (f === -1) break;
        if (f > i + 3 && !isWs(s[f - 1])) {
          j = f;
          break;
        }
        k = f + 1;
      }
      if (j !== -1) {
        flush();
        out.push({ t: 'b', c: [{ t: 'i', c: parseInline(s.slice(i + 3, j), false, false) }] });
        i = j + 3;
        continue;
      }
      failed.triple = true;
      continue;
    } else if (c === '*' && s[i + 1] === '*') {
      if (allowBold && !failed.bold && !isWs(s[i + 2]) && s[i + 2] !== '*') {
        const j = findBold(s, i + 2);
        if (j !== -1) {
          flush();
          out.push({ t: 'b', c: parseInline(s.slice(i + 2, j), false, allowItalic) });
          i = j + 2;
          continue;
        }
        failed.bold = true;
      }
      // A `**` that opens nothing is literal, and its second `*` does not go through italic.
      buf += '**';
      i += 2;
      continue;
    } else if (c === '*' && allowItalic && !failed.star) {
      if (!isWs(s[i + 1])) {
        const j = findStar(s, i + 1);
        if (j !== -1) {
          flush();
          out.push({ t: 'i', c: parseInline(s.slice(i + 1, j), allowBold, false) });
          i = j + 1;
          continue;
        }
        failed.star = true;
      }
    } else if (c === '_' && allowItalic && !failed.under) {
      if (!isAlnum(s[i - 1]) && !isWs(s[i + 1]) && s[i + 1] !== '_') {
        const j = findUnder(s, i + 1);
        if (j !== -1) {
          flush();
          out.push({ t: 'i', c: parseInline(s.slice(i + 1, j), allowBold, false) });
          i = j + 1;
          continue;
        }
        failed.under = true;
      }
    }
    buf += c;
    i += 1;
  }
  flush();
  return out;
}

/** The lines of a paragraph joined with line breaks. */
function lines(ls: string[]): Inline[] {
  const out: Inline[] = [];
  ls.forEach((line, n) => {
    if (n > 0) out.push({ t: 'br' });
    out.push(...parseInline(line));
  });
  return out;
}

// Ordered markers of 1-2 digits: "2026. A year" is a paragraph, not a list starting at 2026.
const OL = /^\s*(\d{1,2})[.)]\s+(\S.*)$/;
const UL = /^\s*[-*•]\s+(\S.*)$/;
// `* * *` and `- - -` are separators, not empty items.
const RULE_ONLY = /^[-*_\s]+$/;
const FENCE = /^\s{0,3}(`{3,}|~{3,})\s*([\w+#.-]{0,24})\s*$/;
const HEADING = /^\s{0,3}(#{1,6})\s+(\S.*?)\s*#*\s*$/;
const HR = /^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/;
const QUOTE = /^\s{0,3}>\s?(.*)$/;
const TABLE_RULE = /^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$/;

type ListBlock = Extract<Block, { t: 'ul' | 'ol' }>;

/** Splits a table row on unescaped pipes outside code spans. */
export function splitRow(line: string): string[] {
  const cells: string[] = [];
  let cell = '';
  let inCode = false;
  const text = line.trim();
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i] as string;
    if (ch === '\\' && text[i + 1] === '|') {
      cell += '|';
      i += 1;
    } else if (ch === '`') {
      inCode = !inCode;
      cell += ch;
    } else if (ch === '|' && !inCode) {
      cells.push(cell);
      cell = '';
    } else {
      cell += ch;
    }
  }
  cells.push(cell);
  if (text.startsWith('|')) cells.shift();
  if (text.endsWith('|') && !text.endsWith('\\|')) cells.pop();
  return cells.map((c) => c.trim());
}

const alignOf = (cell: string): Align => {
  const left = cell.startsWith(':');
  const right = cell.endsWith(':');
  return left && right ? 'center' : right ? 'right' : left ? 'left' : null;
};

/** A table starts at a row with pipes whose next line is a rule with the same number of cells. */
function tableAt(ls: string[], i: number): { cols: number; align: Align[] } | null {
  const head = ls[i] as string;
  const rule = ls[i + 1];
  if (rule === undefined || !head.includes('|') || !rule.includes('-')) return null;
  if (!TABLE_RULE.test(rule) || (!rule.includes('|') && !head.trim().startsWith('|'))) return null;
  const heads = splitRow(head);
  const rules = splitRow(rule);
  if (heads.length !== rules.length || heads.length < 1 || heads.length > MAX_TABLE_COLS)
    return null;
  return { cols: heads.length, align: rules.map(alignOf) };
}

export function parseRichText(input: string, depth = 0): Block[] {
  const text = input.length > MAX_RICH_CHARS ? input.slice(0, MAX_RICH_CHARS) : input;
  const blocks: Block[] = [];
  let para: string[] = [];
  let list: ListBlock | null = null;
  let itemLines: string[] = [];
  let blankSince = false;

  const closeItem = () => {
    if (list && itemLines.length > 0) list.items.push(lines(itemLines));
    itemLines = [];
  };
  const closePara = () => {
    if (para.length > 0) blocks.push({ t: 'p', c: lines(para) });
    para = [];
  };
  const closeList = () => {
    closeItem();
    list = null;
  };
  const closeAll = () => {
    closePara();
    closeList();
  };

  const all = text.replace(/\r\n?/g, '\n').split('\n');
  for (let i = 0; i < all.length; i += 1) {
    const raw = all[i] as string;
    const line = raw.replace(/\s+$/, '');
    if (line === '') {
      closePara();
      closeItem();
      blankSince = true;
      continue;
    }

    // Fenced code: everything up to the closing fence (or the end: a reply still streaming).
    const fence = FENCE.exec(line);
    if (fence) {
      closeAll();
      const mark = fence[1] as string;
      const body: string[] = [];
      let j = i + 1;
      for (; j < all.length; j += 1) {
        const inner = (all[j] as string).replace(/\s+$/, '');
        const closing = /^\s{0,3}(`{3,}|~{3,})\s*$/.exec(inner);
        if (
          closing &&
          (closing[1] as string)[0] === mark[0] &&
          (closing[1] as string).length >= mark.length
        ) {
          break;
        }
        body.push(all[j] as string);
      }
      blocks.push({ t: 'code', lang: (fence[2] as string) || null, v: body.join('\n') });
      i = j;
      blankSince = false;
      continue;
    }

    const heading = HEADING.exec(line);
    if (heading) {
      closeAll();
      blocks.push({
        t: 'h',
        level: (heading[1] as string).length,
        c: parseInline(heading[2] as string),
      });
      blankSince = false;
      continue;
    }

    if (HR.test(line)) {
      closeAll();
      blocks.push({ t: 'hr' });
      blankSince = false;
      continue;
    }

    const table = tableAt(all, i);
    if (table) {
      closeAll();
      const head = splitRow(line)
        .slice(0, table.cols)
        .map((cell) => parseInline(cell));
      const rows: Inline[][][] = [];
      let j = i + 2;
      for (; j < all.length && rows.length < MAX_TABLE_ROWS; j += 1) {
        const row = (all[j] as string).replace(/\s+$/, '');
        if (row === '' || !row.includes('|')) break;
        const cells = splitRow(row).slice(0, table.cols);
        while (cells.length < table.cols) cells.push('');
        rows.push(cells.map((cell) => parseInline(cell)));
      }
      blocks.push({ t: 'table', head, align: table.align, rows });
      i = j - 1;
      blankSince = false;
      continue;
    }

    if (QUOTE.test(line)) {
      closeAll();
      const inner: string[] = [];
      let j = i;
      for (; j < all.length; j += 1) {
        const q = QUOTE.exec((all[j] as string).replace(/\s+$/, ''));
        if (!q) break;
        inner.push(q[1] as string);
      }
      // One level of quote: a quote inside a quote stays as text.
      blocks.push({
        t: 'quote',
        blocks:
          depth >= 1 ? [{ t: 'p', c: lines(inner) }] : parseRichText(inner.join('\n'), depth + 1),
      });
      i = j - 1;
      blankSince = false;
      continue;
    }

    const ol = OL.exec(line);
    let ul = ol ? null : UL.exec(line);
    if (ul && RULE_ONLY.test(ul[1] as string)) ul = null;
    if (ol || ul) {
      closePara();
      const kind = ol ? 'ol' : 'ul';
      // A list goes on across blank lines between items of the same kind.
      if (!list || (list as ListBlock).t !== kind) {
        closeList();
        const fresh: ListBlock = ol
          ? { t: 'ol', start: Number(ol[1]), items: [] }
          : { t: 'ul', items: [] };
        list = fresh;
        blocks.push(fresh);
      } else {
        closeItem();
      }
      itemLines = [(ol ? ol[2] : ul?.[1]) as string];
      blankSince = false;
      continue;
    }
    // Continuation of an item: indented and with no blank line in between.
    if (list && itemLines.length > 0 && !blankSince && /^\s/.test(line)) {
      itemLines.push(line.trim());
      continue;
    }
    closeList();
    blankSince = false;
    para.push(line);
  }
  closeAll();
  return blocks;
}

const CODE_CLASS =
  'rounded-sm border border-border bg-surface-2 px-1 font-mono text-[0.875em] [overflow-wrap:anywhere]';

// The tree comes from already parsed text and is never reordered: a counter is a safe key.
function inline(nodes: Inline[], mask?: RenderOptions['renderMask']): ReactNode[] {
  const out: ReactNode[] = [];
  let key = 0;
  for (const node of nodes) {
    key += 1;
    if (node.t === 'text') out.push(node.v);
    else if (node.t === 'mask') out.push(mask ? mask(node.name, key) : `[${node.name}_REDACTED]`);
    else if (node.t === 'br') out.push(createElement('br', { key }));
    else if (node.t === 'code')
      out.push(createElement('code', { key, className: CODE_CLASS }, node.v));
    else if (node.t === 'b') out.push(createElement('strong', { key }, inline(node.c, mask)));
    else out.push(createElement('em', { key }, inline(node.c, mask)));
  }
  return out;
}

export interface RenderOptions {
  className?: string;
  /** Draws a fenced block; the panel passes one with a copy button. Default: a plain `<pre>`. */
  renderCode?: (code: string, lang: string | null, key: number) => ReactNode;
  /** The accessible name of a table's scroll region. */
  tableLabel?: string;
  /** Draws a value the guardrail hid (`name` is `EMAIL` for `[EMAIL_REDACTED]`). Default: the text. */
  renderMask?: (name: string, key: number) => ReactNode;
}

const HEADING_CLASS: Record<number, string> = {
  1: 'm-0 text-base font-semibold',
  2: 'm-0 text-base font-semibold',
  3: 'm-0 text-sm font-semibold',
  4: 'm-0 text-sm font-semibold',
  5: 'm-0 text-sm font-medium text-fg-muted',
  6: 'm-0 text-sm font-medium text-fg-muted',
};
const HEADING_TAG: Record<number, string> = {
  1: 'h4',
  2: 'h4',
  3: 'h5',
  4: 'h5',
  5: 'h6',
  6: 'h6',
};

function plainCode(code: string, lang: string | null, key: number): ReactNode {
  return createElement(
    'pre',
    {
      key,
      ...(lang ? { 'data-lang': lang } : {}),
      className:
        'm-0 overflow-x-auto rounded-md border border-border bg-surface-2 p-3 font-mono text-[0.8125rem] leading-relaxed',
    },
    createElement('code', null, code),
  );
}

function renderBlocks(blocks: Block[], options: RenderOptions, base: number): ReactNode[] {
  const out: ReactNode[] = [];
  let key = base;
  for (const block of blocks) {
    key += 1;
    if (block.t === 'p') {
      out.push(createElement('p', { key, className: 'm-0' }, inline(block.c, options.renderMask)));
    } else if (block.t === 'h') {
      out.push(
        createElement(
          HEADING_TAG[block.level] ?? 'h6',
          { key, className: HEADING_CLASS[block.level] },
          inline(block.c, options.renderMask),
        ),
      );
    } else if (block.t === 'code') {
      out.push((options.renderCode ?? plainCode)(block.v, block.lang, key));
    } else if (block.t === 'hr') {
      out.push(createElement('hr', { key, className: 'border-border m-0 border-t' }));
    } else if (block.t === 'quote') {
      out.push(
        createElement(
          'blockquote',
          { key, className: 'border-border text-fg-muted m-0 flex flex-col gap-2 border-l-2 pl-3' },
          renderBlocks(block.blocks, options, key * 1000),
        ),
      );
    } else if (block.t === 'table') {
      const cell = (tag: 'th' | 'td', content: Inline[], col: number, n: number) =>
        createElement(
          tag,
          {
            key: n,
            scope: tag === 'th' ? 'col' : undefined,
            style: block.align[col] ? { textAlign: block.align[col] } : undefined,
            className:
              tag === 'th'
                ? 'border-border border-b px-2 py-1 text-left font-medium'
                : 'border-border border-b px-2 py-1 align-top',
          },
          inline(content, options.renderMask),
        );
      out.push(
        createElement(
          'div',
          {
            key,
            // Focusable so the keyboard can scroll a wide table.
            tabIndex: 0,
            role: 'region',
            'aria-label': options.tableLabel,
            className:
              'focus-visible:ring-accent max-w-full overflow-x-auto rounded-md border border-border focus-visible:ring-2 focus-visible:outline-none',
          },
          createElement(
            'table',
            { className: 'w-max min-w-full border-collapse text-[0.8125rem]' },
            createElement(
              'thead',
              null,
              createElement(
                'tr',
                null,
                block.head.map((c, col) => cell('th', c, col, col)),
              ),
            ),
            createElement(
              'tbody',
              null,
              block.rows.map((row, r) =>
                createElement(
                  'tr',
                  { key: r },
                  row.map((c, col) => cell('td', c, col, col)),
                ),
              ),
            ),
          ),
        ),
      );
    } else {
      let n = 0;
      const items = block.items.map((item) => {
        n += 1;
        return createElement('li', { key: n }, inline(item, options.renderMask));
      });
      out.push(
        block.t === 'ol'
          ? createElement(
              'ol',
              { key, start: block.start, className: 'm-0 list-decimal space-y-1 pl-5' },
              items,
            )
          : createElement('ul', { key, className: 'm-0 list-disc space-y-1 pl-5' }, items),
      );
    }
  }
  return out;
}

/** Renders a model reply with the allowed subset. React elements only: never HTML. */
export function renderRichText(text: string, options: RenderOptions | string = {}): ReactNode {
  const opts: RenderOptions = typeof options === 'string' ? { className: options } : options;
  return createElement(
    'div',
    {
      'data-testid': 'rich-text',
      className: `flex flex-col gap-2 [overflow-wrap:anywhere] ${opts.className ?? ''}`.trim(),
    },
    renderBlocks(parseRichText(text), opts, 0),
  );
}
