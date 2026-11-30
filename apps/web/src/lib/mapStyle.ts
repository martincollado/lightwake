// SPDX-License-Identifier: AGPL-3.0-or-later
// Tile sources and style helpers of the maps. Pure data and functions: no map library import, so
// `node --test` can load it. The island (lib/maplibre.ts) is the only place that imports MapLibre.
//
// Tiles (CLAUDE.md: free tiles, NO MapTiler):
//  - OpenFreeMap vector styles `positron` (light) and `dark`: free for commercial use, no key.
//  - PNOA orthophoto from the IGN WMTS (KVP form, the only one that answers), attribution shown.

export type MapTheme = 'light' | 'dark';

export const OPENFREEMAP_STYLE_URL: Record<MapTheme, string> = {
  light: 'https://tiles.openfreemap.org/styles/positron',
  dark: 'https://tiles.openfreemap.org/styles/dark',
};

/** Attribution the IGN asks for its orthophotos; MapLibre shows it only while the layer is on. */
export const PNOA_ATTRIBUTION =
  'PNOA cedido por © <a href="https://www.ign.es/" target="_blank" rel="noopener noreferrer">Instituto Geográfico Nacional de España</a>';

export const PNOA_ID = 'pnoa';

/** WMTS `GetTile` by parameters (the RESTful path is not offered by the service). */
export const PNOA_TILES_URL =
  'https://www.ign.es/wmts/pnoa-ma?service=WMTS&request=GetTile&version=1.0.0' +
  '&layer=OI.OrthoimageCoverage&style=default&format=image/jpeg' +
  '&tilematrixset=GoogleMapsCompatible&TileMatrix={z}&TileRow={y}&TileCol={x}';

export function pnoaSource() {
  return {
    type: 'raster' as const,
    tiles: [PNOA_TILES_URL],
    tileSize: 256,
    maxzoom: 20,
    attribution: PNOA_ATTRIBUTION,
  };
}

// biome-ignore lint/suspicious/noExplicitAny: a style JSON has no useful type here.
export type StyleJson = any;

/**
 * OpenMapTiles carries `name:es`: put it first so the labels read in Spanish; in any other
 * language the style's own chain stays untouched.
 */
export function spanishLabels(style: StyleJson): StyleJson {
  return {
    ...style,
    layers: (style.layers ?? []).map((layer: StyleJson) => {
      const field = layer.layout?.['text-field'];
      if (!field || !JSON.stringify(field).includes('name')) return layer;
      return {
        ...layer,
        layout: {
          ...layer.layout,
          'text-field': ['coalesce', ['get', 'name:es'], ['get', 'name:latin'], ['get', 'name']],
        },
      };
    }),
  };
}

/**
 * The font stack for cluster counts, read from the loaded style (the glyph server only publishes
 * the stacks its own style uses). A bold one if there is one.
 */
export function labelFont(
  layers: readonly { type?: string; layout?: Record<string, unknown> }[] | null | undefined,
): string[] {
  const stacks: string[][] = [];
  for (const layer of layers ?? []) {
    const font = layer.layout?.['text-font'];
    if (
      layer.type === 'symbol' &&
      Array.isArray(font) &&
      font.length > 0 &&
      font.every((f) => typeof f === 'string')
    ) {
      stacks.push(font as string[]);
    }
  }
  return (
    stacks.find((stack) => stack.some((f) => /bold/i.test(f))) ?? stacks[0] ?? ['Noto Sans Regular']
  );
}

/** The theme a map follows: what `<html data-theme>` says, dark when it says nothing. */
export const mapTheme = (value: string | null | undefined): MapTheme =>
  value === 'light' ? 'light' : 'dark';

/** GeoJSON point collection for the clustered source. Locations without coordinates are left out. */
export interface PinFeatureInput {
  id: string;
  name: string;
  lat: number | null;
  lon: number | null;
  icon: string;
}

export function pinCollection(items: readonly PinFeatureInput[]) {
  return {
    type: 'FeatureCollection' as const,
    features: items
      .filter(
        (i) =>
          typeof i.lat === 'number' &&
          typeof i.lon === 'number' &&
          Number.isFinite(i.lat) &&
          Number.isFinite(i.lon),
      )
      .map((i) => ({
        type: 'Feature' as const,
        geometry: { type: 'Point' as const, coordinates: [i.lon as number, i.lat as number] },
        properties: { id: i.id, name: i.name, icon: i.icon },
      })),
  };
}
