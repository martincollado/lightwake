// SPDX-License-Identifier: AGPL-3.0-or-later
// The official marks of the integrations, in their owners' colours (Pen E99a/E99b/M99a). Each file
// is a 64×64 tile with the mark on its own background, so it reads the same in light and dark. The
// files, their owners, sources and terms are in `src/assets/integrations/README.md`; they are
// trademarks outside the AGPL. A provider without a file keeps the letter. The island shows each
// file as an <img>, so no markup is ever injected into the page.
const files = import.meta.glob<string>('../assets/integrations/*.svg', {
  query: '?url',
  import: 'default',
  eager: true,
});

/** Integration id → the URL of its mark. */
export const INTEGRATION_LOGOS: Readonly<Record<string, string>> = Object.fromEntries(
  Object.entries(files).map(([path, url]) => [path.replace(/^.*\/|\.svg$/g, ''), url]),
);

/** The URL of an integration's mark, or null to keep the letter. */
export function logoOf(id: string): string | null {
  return INTEGRATION_LOGOS[id] ?? null;
}
