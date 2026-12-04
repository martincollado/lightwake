// SPDX-License-Identifier: AGPL-3.0-or-later
// The official one-colour marks of the integrations (Pen E98a/E98b/M98a). The files, their owners,
// sources and terms are in `src/assets/integrations/README.md`; they are trademarks outside the
// AGPL. A provider without a file keeps the letter. The island paints each file as a CSS mask over
// `currentColor`, so the mark takes the theme's ink (and the muted ink when the card is off) and no
// markup is ever injected.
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
