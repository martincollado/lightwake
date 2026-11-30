// SPDX-License-Identifier: AGPL-3.0-or-later

import { LIMITS, UPLOAD_MIMES } from './config';

export function isUploadable(mime: string): boolean {
  return (UPLOAD_MIMES as readonly string[]).includes(mime);
}

/** `data:image/png;base64,...` -> Blob. Runtime messages are JSON, so images cross them as text. */
export function dataUrlToBlob(dataUrl: string): Blob {
  const match = /^data:([^;,]+)?(;base64)?,(.*)$/s.exec(dataUrl);
  if (!match) throw new Error('not a data URL');
  const [, mime = 'application/octet-stream', base64, payload = ''] = match;
  const binary = base64 ? atob(payload) : decodeURIComponent(payload);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return new Blob([bytes], { type: mime });
}

export function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}

export class ImageError extends Error {
  constructor(readonly code: 'unreadable' | 'too_large') {
    super(code);
    this.name = 'ImageError';
  }
}

/**
 * The bytes of an image the person right-clicked, as something the server accepts. A page's image
 * can be GIF, AVIF or SVG, which the server refuses, so those are redrawn as PNG. Reading a
 * cross-origin image needs either CORS or a host permission: the caller asks for the latter.
 */
export async function loadImage(src: string, fetchFn: typeof fetch = fetch): Promise<Blob> {
  let blob: Blob;
  try {
    blob = src.startsWith('data:')
      ? dataUrlToBlob(src)
      : await fetchFn(src, { credentials: 'omit', cache: 'force-cache' }).then((r) => {
          if (!r.ok) throw new Error(String(r.status));
          return r.blob();
        });
  } catch {
    throw new ImageError('unreadable');
  }
  if (!blob.type.startsWith('image/')) throw new ImageError('unreadable');
  if (!isUploadable(blob.type)) blob = await toPng(blob);
  if (blob.size > LIMITS.imageBytes) throw new ImageError('too_large');
  return blob;
}

async function toPng(blob: Blob): Promise<Blob> {
  try {
    const bitmap = await createImageBitmap(blob);
    const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
    const context = canvas.getContext('2d');
    if (!context) throw new Error('no 2d context');
    context.drawImage(bitmap, 0, 0);
    bitmap.close();
    return await canvas.convertToBlob({ type: 'image/png' });
  } catch {
    throw new ImageError('unreadable');
  }
}
