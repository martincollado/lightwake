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

/**
 * Runs INSIDE the page, like `readPage`: fetches the page's preview image from the page itself, so
 * an image on the site's own origin can be read without asking for a host permission. Returns a
 * data URL, or null when the image cannot be read (another origin without CORS, the page's CSP, a
 * failed request) or is larger than `maxBytes`.
 */
export async function readImageInPage(src: string, maxBytes: number): Promise<string | null> {
  try {
    const response = await fetch(src, { credentials: 'omit' });
    if (!response.ok) return null;
    const blob = await response.blob();
    if (!blob.type.startsWith('image/') || blob.size > maxBytes) return null;
    return await new Promise<string | null>((resolve) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.onerror = () => resolve(null);
      reader.readAsDataURL(blob);
    });
  } catch {
    return null;
  }
}
