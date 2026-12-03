// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Public legal documents (terms, privacy, cookies, legal notice). The base ships NO text and no data
 * about whoever runs the instance: the operator mounts a directory and points `LEGAL_DIR` at it
 * (docs/configuration.md). Layout: `<LEGAL_DIR>/<doc>.<locale>.md`, `doc` in lowercase with hyphens,
 * `locale` `es` or `en`. Without the directory, or without the file, there is nothing to show: no
 * page and no links.
 *
 * The files come from the operator, not from users, but they are still not trusted blindly: `doc`
 * is validated against a strict pattern before it touches the file system, the Markdown is rendered
 * without raw HTML and links are checked by the renderer (no `javascript:` and the like).
 * Relative imports carry the `.ts` extension so the node test runner can load this file.
 */
import { readdir, readFile, stat } from 'node:fs/promises';
import { join } from 'node:path';
import MarkdownIt from 'markdown-it';
import { env } from './config.ts';
import { LOCALES, type Locale } from './i18n/index.ts';

/** Lowercase letters and digits in groups joined by single hyphens: `aviso-legal`, `terminos`. */
const DOC_NAME = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const MAX_DOC_NAME = 64;
/** A legal text is read whole on each request: refuse anything absurd. */
const MAX_BYTES = 512 * 1024;

export interface LegalDoc {
  doc: string;
  /** Locale of the file that was found (may be the other one when the user's is missing). */
  locale: Locale;
  title: string;
  html: string;
}

export interface LegalLink {
  doc: string;
  title: string;
}

export const legalDir = (): string | null => env('LEGAL_DIR') ?? null;

export const isLegalDocName = (value: string): boolean =>
  value.length <= MAX_DOC_NAME && DOC_NAME.test(value);

const md = new MarkdownIt({ html: false, linkify: false, typographer: true });
// External links leave the instance: no opener, no referrer.
const defaultLinkOpen =
  md.renderer.rules.link_open ??
  ((tokens, idx, options, _env, self) => self.renderToken(tokens, idx, options));
md.renderer.rules.link_open = (tokens, idx, options, environment, self) => {
  const token = tokens[idx];
  const href = String(token?.attrGet('href') ?? '');
  if (token && /^[a-z][a-z0-9+.-]*:/i.test(href) && !href.toLowerCase().startsWith('mailto:')) {
    token.attrSet('rel', 'noopener noreferrer');
  }
  return defaultLinkOpen(tokens, idx, options, environment, self);
};

/** The locales to try, the user's first. */
export const localeOrder = (locale: Locale): Locale[] => [
  locale,
  ...LOCALES.filter((other) => other !== locale),
];

/** Splits an optional `---` front matter (only `title:` is read) from the Markdown body. */
export function parseLegal(source: string, fallbackTitle: string): { title: string; body: string } {
  let body = source.replace(/^﻿/, '');
  let title: string | null = null;
  const front = /^---[ \t]*\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n|$)/.exec(body);
  if (front) {
    body = body.slice(front[0].length);
    const line = /^title:[ \t]*(.+?)[ \t]*$/m.exec(front[1] ?? '')?.[1];
    if (line) title = line.replace(/^(['"])(.*)\1$/, '$2').trim() || null;
  }
  if (title === null) {
    const heading = /^[ \t]*#[ \t]+(.+?)[ \t#]*$/m.exec(body);
    const first = body.split(/\r?\n/).find((l) => l.trim() !== '');
    // Only a first-line `# Title` counts: a later h1 is just content.
    if (heading && first !== undefined && first === heading[0]) {
      title = heading[1]?.trim() || null;
      body = body.slice(body.indexOf(first) + first.length).replace(/^\r?\n/, '');
    }
  }
  return { title: title ?? fallbackTitle, body };
}

export const renderLegalMarkdown = (body: string): string => md.render(body);

/** `aviso-legal` becomes "aviso legal": the title of a file with neither front matter nor heading. */
const humanize = (doc: string): string => doc.replace(/-/g, ' ');

async function readText(dir: string, doc: string, locale: Locale): Promise<string | null> {
  const file = join(dir, `${doc}.${locale}.md`);
  try {
    const info = await stat(file);
    if (!info.isFile() || info.size > MAX_BYTES) return null;
    return await readFile(file, 'utf8');
  } catch {
    return null;
  }
}

/** The document in the user's language, or in the other one; null if there is none (a real 404). */
export async function readLegalDoc(
  dir: string | null,
  doc: string,
  locale: Locale,
): Promise<LegalDoc | null> {
  if (!dir || !isLegalDocName(doc)) return null;
  for (const candidate of localeOrder(locale)) {
    const source = await readText(dir, doc, candidate);
    if (source === null) continue;
    const { title, body } = parseLegal(source, humanize(doc));
    return { doc, locale: candidate, title, html: renderLegalMarkdown(body) };
  }
  return null;
}

/**
 * The documents that exist, in name order, with their title in the user's language (or the other
 * one). An unreadable or missing directory is an empty list: no links are drawn.
 */
export async function listLegalDocs(dir: string | null, locale: Locale): Promise<LegalLink[]> {
  if (!dir) return [];
  let names: string[];
  try {
    names = await readdir(dir);
  } catch {
    return [];
  }
  const docs = new Set<string>();
  for (const name of names) {
    const match = /^(.+)\.(es|en)\.md$/.exec(name);
    const doc = match?.[1];
    if (doc && isLegalDocName(doc)) docs.add(doc);
  }
  const links: LegalLink[] = [];
  for (const doc of [...docs].sort()) {
    for (const candidate of localeOrder(locale)) {
      const source = await readText(dir, doc, candidate);
      if (source === null) continue;
      links.push({ doc, title: parseLegal(source, humanize(doc)).title });
      break;
    }
  }
  return links;
}

/** The operator's privacy document: the name the mobile app's short `/privacidad` link points at. */
export const PRIVACY_DOC = 'privacidad';

/**
 * Where the short `/privacidad` link goes (#65): the operator's privacy document when it exists, in
 * either language, or null (a 404) when the instance has none. Never a sign-in page.
 */
export async function privacyLocation(dir: string | null, locale: Locale): Promise<string | null> {
  return (await readLegalDoc(dir, PRIVACY_DOC, locale)) ? `/legal/${PRIVACY_DOC}` : null;
}

/** Links for the footers of the public pages: reads `LEGAL_DIR` itself. */
export const legalLinks = (locale: Locale): Promise<LegalLink[]> =>
  listLegalDocs(legalDir(), locale);
