// SPDX-License-Identifier: AGPL-3.0-or-later
// Portable Text → HTML for the blog's body. Only what the operator console writes
// (aerset_domain.blog.to_portable_text): paragraphs, h2/h3, quotes, bullet and numbered lists,
// bold, italic, code and links. Everything is escaped; an unknown block or mark is dropped, never
// passed through. Links keep only http(s) and mailto, and leave with `rel="noopener"`.

type Span = { _type?: string; text?: string; marks?: string[] };
type MarkDef = { _key?: string; _type?: string; href?: string };
type Block = {
  _type?: string;
  style?: string;
  listItem?: string;
  children?: Span[];
  markDefs?: MarkDef[];
};

const escapeHtml = (text: string): string =>
  text.replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c] as string,
  );

/** An href that may go in a link, or null. */
export function safeHref(href: unknown): string | null {
  if (typeof href !== 'string') return null;
  try {
    const url = new URL(href);
    return ['http:', 'https:', 'mailto:'].includes(url.protocol) ? url.href : null;
  } catch {
    return null;
  }
}

const DECORATORS: Record<string, string> = { strong: 'strong', em: 'em', code: 'code' };

function spans(block: Block): string {
  const defs = new Map((block.markDefs ?? []).map((d) => [d._key, d]));
  return (block.children ?? [])
    .filter((s) => s._type === undefined || s._type === 'span')
    .map((span) => {
      let html = escapeHtml(span.text ?? '').replace(/\n/g, '<br>');
      for (const mark of span.marks ?? []) {
        const tag = DECORATORS[mark];
        if (tag) {
          html = `<${tag}>${html}</${tag}>`;
          continue;
        }
        const def = defs.get(mark);
        const href = def?._type === 'link' ? safeHref(def.href) : null;
        if (href) html = `<a href="${escapeHtml(href)}" rel="noopener">${html}</a>`;
      }
      return html;
    })
    .join('');
}

const STYLES: Record<string, string> = {
  normal: 'p',
  h2: 'h2',
  h3: 'h3',
  h4: 'h3',
  blockquote: 'blockquote',
};
const LISTS: Record<string, string> = { bullet: 'ul', number: 'ol' };

/** The body as HTML, and the `h2` headings in order (for nothing more than counting today). */
export function toHtml(blocks: unknown): string {
  if (!Array.isArray(blocks)) return '';
  const out: string[] = [];
  let openList: string | null = null;
  const closeList = () => {
    if (openList) out.push(`</${openList}>`);
    openList = null;
  };
  for (const raw of blocks as Block[]) {
    if (raw?._type !== 'block') {
      closeList();
      continue;
    }
    const inner = spans(raw);
    const list = raw.listItem ? LISTS[raw.listItem] : undefined;
    if (list) {
      if (openList !== list) {
        closeList();
        out.push(`<${list}>`);
        openList = list;
      }
      out.push(`<li>${inner}</li>`);
      continue;
    }
    closeList();
    const tag = STYLES[raw.style ?? 'normal'] ?? 'p';
    if (!inner.trim()) continue;
    out.push(
      tag === 'blockquote'
        ? `<blockquote><p>${inner}</p></blockquote>`
        : `<${tag}>${inner}</${tag}>`,
    );
  }
  closeList();
  return out.join('\n');
}

/** Plain text of the body (for a description when there is no excerpt). */
export function toText(blocks: unknown): string {
  if (!Array.isArray(blocks)) return '';
  return (blocks as Block[])
    .filter((b) => b?._type === 'block')
    .map((b) => (b.children ?? []).map((s) => s.text ?? '').join(''))
    .join(' ')
    .replace(/\s+/g, ' ')
    .trim();
}
