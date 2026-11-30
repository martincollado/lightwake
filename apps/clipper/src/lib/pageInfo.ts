// SPDX-License-Identifier: AGPL-3.0-or-later

export interface PageInfo {
  selection: string;
  image: string | null;
  author: string | null;
}

/**
 * Runs INSIDE the page (`scripting.executeScript` serialises it), so it must not reference
 * anything outside its own body. Reads the selected text and the page's own preview image and
 * author. Nothing is modified and nothing leaves the page from here.
 */
export function readPage(): PageInfo {
  const meta = (selector: string): string | null =>
    document.querySelector<HTMLMetaElement>(selector)?.content?.trim() || null;
  const image = meta('meta[property="og:image"]') ?? meta('meta[name="twitter:image"]');
  let absolute: string | null = null;
  if (image) {
    try {
      absolute = new URL(image, document.baseURI).toString();
    } catch {
      absolute = null;
    }
  }
  return {
    selection: String(window.getSelection() ?? '').trim(),
    image: absolute,
    author: meta('meta[name="author"]') ?? meta('meta[property="article:author"]'),
  };
}
