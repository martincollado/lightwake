// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Public help (/ayuda): the entries the page indexes and the search over them. Pure and free of
 * imports, so the browser bundle that powers the search box and the node test runner load the same
 * file. The content lives in the catalogue (i18n/help.*.ts); nothing here talks to a service.
 */

export interface HelpEntry {
  section: string;
  sectionTitle: string;
  id: string;
  title: string;
  /** The article's paragraphs joined, kept to search and to show a short excerpt. */
  text: string;
}

/** The shape of the catalogue block this module reads (a subset of `Messages['help']`). */
export interface HelpSections {
  [section: string]: {
    title: string;
    summary: string;
    articles: { [article: string]: { title: string; body: string[] } };
  };
}

/** The id of the section that is only the contact page (it has no articles). */
export const CONTACT_SECTION = 'contacto';

export const helpEntries = (sections: HelpSections): HelpEntry[] =>
  Object.entries(sections).flatMap(([section, s]) =>
    Object.entries(s.articles).map(([id, article]) => ({
      section,
      sectionTitle: s.title,
      id,
      title: article.title,
      text: article.body.join(' '),
    })),
  );

/** Lowercase, no accents, punctuation as spaces: «Lápiz» and «lapiz» are the same word. */
export const normalize = (value: string): string =>
  value
    .toLowerCase()
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim();

const tokens = (value: string): string[] => normalize(value).split(' ').filter(Boolean);

/** A word starts with the term (or equals it): «bocet» finds «boceto», «ceto» does not. */
const hasWordStart = (words: string[], term: string): boolean =>
  words.some((word) => word.startsWith(term));

/**
 * Entries that contain EVERY word of the query, best first. A word in the title weighs most, then
 * the section's name, then the body; a word that starts a word beats one found inside it. A query
 * shorter than two letters finds nothing (it would match the whole text).
 */
export function searchHelp(entries: HelpEntry[], query: string): HelpEntry[] {
  const terms = tokens(query);
  if (terms.length === 0 || normalize(query).length < 2) return [];
  const scored: { entry: HelpEntry; score: number; index: number }[] = [];
  entries.forEach((entry, index) => {
    const title = normalize(entry.title);
    const section = normalize(entry.sectionTitle);
    const body = normalize(entry.text);
    const titleWords = title.split(' ');
    const sectionWords = section.split(' ');
    const bodyWords = body.split(' ');
    let score = 0;
    for (const term of terms) {
      let found = 0;
      if (title.includes(term)) found += 10 + (hasWordStart(titleWords, term) ? 4 : 0);
      if (section.includes(term)) found += 3 + (hasWordStart(sectionWords, term) ? 1 : 0);
      if (body.includes(term)) found += 1 + (hasWordStart(bodyWords, term) ? 1 : 0);
      if (found === 0) return;
      score += found;
    }
    scored.push({ entry, score, index });
  });
  return scored.sort((a, b) => b.score - a.score || a.index - b.index).map((s) => s.entry);
}

/** The first sentence of the text that holds a query word, cut to a readable length. */
export function excerpt(text: string, query: string, max = 150): string {
  const terms = tokens(query);
  const sentences = text.split(/(?<=[.!?])\s+/);
  const hit = sentences.find((sentence) => {
    const normalized = normalize(sentence);
    return terms.some((term) => normalized.includes(term));
  });
  const chosen = (hit ?? sentences[0] ?? '').trim();
  if (chosen.length <= max) return chosen;
  return `${chosen.slice(0, max - 1).trimEnd()}…`;
}

/** The URL of an article: the section page, anchored at the article. */
export const articleHref = (entry: Pick<HelpEntry, 'section' | 'id'>): string =>
  `/ayuda/${entry.section}#${entry.id}`;
