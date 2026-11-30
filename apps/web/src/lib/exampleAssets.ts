// SPDX-License-Identifier: AGPL-3.0-or-later
// The vignettes of «Marea baja» (the invented example project): one active frame per shot, the
// 1.1 with an earlier version for the versions strip, and the 1.3 (the lighthouse seen from the
// drone) as the project cover. The JPEGs are static files under `public/ejemplo/`, a copy of
// `fixtures/example/vinetas/` (kept in step by exampleAssets.test.ts). They go up through the same
// endpoints any upload uses, so access and RLS apply: no shortcut.

export const EXAMPLE_ASSET_BASE = '/ejemplo';

/** Frames to add per shot, oldest first: the last one is the active version. */
export const EXAMPLE_VIGNETTES: ReadonlyArray<{ code: string; files: readonly string[] }> = [
  { code: '1.1', files: ['1.1-v2.jpg', '1.1.jpg'] },
  { code: '1.2', files: ['1.2.jpg'] },
  { code: '1.3', files: ['1.3.jpg'] },
  { code: '2.1', files: ['2.1.jpg'] },
  { code: '2.2', files: ['2.2.jpg'] },
];

export const EXAMPLE_COVER_CODE = '1.3';

/** The part of the API this needs, so a test can stand in for it. */
export type ExampleAssetsApi = {
  uploadAsset: (ref: string, file: File, kind?: string) => Promise<{ id: string }>;
  addFrame: (ref: string, code: string, assetId: string, activate?: boolean) => Promise<unknown>;
  setCover: (ref: string, assetId: string | null) => Promise<unknown>;
};

/**
 * Uploads the vignettes of a freshly imported example. Best effort: the project already exists, so
 * a failed image never throws (importing again would duplicate the project); it just stays without.
 * Returns how many frames went up.
 */
export async function attachExampleVignettes(
  api: ExampleAssetsApi,
  slug: string,
  fetchFile: (url: string) => Promise<Response> = (url) => fetch(url),
): Promise<number> {
  let added = 0;
  let coverAsset: string | null = null;
  for (const { code, files } of EXAMPLE_VIGNETTES) {
    for (const [index, name] of files.entries()) {
      try {
        const response = await fetchFile(`${EXAMPLE_ASSET_BASE}/${name}`);
        if (!response.ok) continue;
        const blob = await response.blob();
        const file = new File([blob], name, { type: 'image/jpeg' });
        const asset = await api.uploadAsset(slug, file, 'frame');
        // The first version is active by itself; a later one has to ask.
        await api.addFrame(slug, code, asset.id, index === 0 ? undefined : true);
        added += 1;
        if (code === EXAMPLE_COVER_CODE) coverAsset = asset.id;
      } catch {
        /* keep going: a shot without its vignette is better than no example */
      }
    }
  }
  if (coverAsset) {
    try {
      await api.setCover(slug, coverAsset);
    } catch {
      /* the cover is a nicety */
    }
  }
  return added;
}
