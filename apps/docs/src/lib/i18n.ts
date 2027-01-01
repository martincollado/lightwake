export type Locale = 'es' | 'en';

/** Locale of the current page, from the URL (`/es/...`, `/en/...`). Spanish is the default. */
export function localeOf(url: URL): Locale {
  const first = url.pathname.split('/').filter(Boolean)[0];
  return first === 'en' ? 'en' : 'es';
}

const escapeHtml = (s: string): string =>
  s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

/** Escapes text and turns `code` spans into <code> elements. For trusted, curated strings only. */
export function inline(text: string): string {
  return escapeHtml(text).replace(/`([^`]+)`/g, '<code>$1</code>');
}
