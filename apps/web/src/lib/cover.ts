// SPDX-License-Identifier: AGPL-3.0-or-later
// A project's cover (portada): the served image of the projects list and the pure rules the
// «use as cover» actions share.

import type { ProjectCover } from './types.ts';

/**
 * `<img src>` of the cover through the same-origin proxy. The API gives `/v1/assets/<id>?w=<n>`
 * (a rendition when one exists, else the original), the browser reaches it under `/api`.
 */
export function coverSrc(cover: ProjectCover | null | undefined, width: 320 | 640): string | null {
  if (!cover) return null;
  const path = width === 320 ? cover.w320 : cover.w640;
  return path.startsWith('/') ? `/api${path}` : null;
}

export type CoverState = 'current' | 'available' | 'unavailable';

/** What the action next to an image should show: it is the cover already, it can become it, or it
 * has no stored file to use (a hotlink the project does not own, a result not yet in the library). */
export function coverState(coverAssetId: string | null, assetId: string | null): CoverState {
  if (!assetId) return 'unavailable';
  return coverAssetId === assetId ? 'current' : 'available';
}
