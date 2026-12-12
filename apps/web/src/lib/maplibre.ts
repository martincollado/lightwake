// SPDX-License-Identifier: AGPL-3.0-or-later
// The one place that imports MapLibre. Islands only (never imported by the server render or by
// `node --test`): it imports the stylesheet and a Vite worker URL.
//
// Approach reused from Aerset, adapted:
//  - MapLibre v6 builds its worker URL at runtime with `new URL(..., import.meta.url)`, which
//    no bundler can rewrite, so under Vite the worker 404s and the map hangs with the style
//    loaded and NO error. `?worker&url` makes Vite bundle the worker and return a servable URL.
//  - The base style is fetched by hand (cached per theme/language) so labels can be put in Spanish.
//  - The PNOA orthophoto is a raster layer under the first label layer; its attribution shows only
//    while the layer is on.
//  - Pin images are rasterised once per theme (colours come from the design tokens) and re-added
//    from `styleimagemissing`, because a style swap drops them.
//
// CSP, for when the app ships one: `worker-src 'self'`, `connect-src 'self'
// https://tiles.openfreemap.org`, `img-src 'self' data: blob: https://tiles.openfreemap.org
// https://www.ign.es`. The worker is a same-origin file, so no `blob:` worker is needed. With Turnstile on
// (lib/turnstile.ts), `script-src` and `frame-src` also need https://challenges.cloudflare.com.
import {
  Map as LibreMap,
  Marker,
  NavigationControl,
  type StyleSpecification,
  setWorkerUrl,
} from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import maplibreWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import type { Bounds } from './mapGeo.ts';
import {
  allPinImageIds,
  PIN_HEIGHT,
  PIN_TIP,
  PIN_WIDTH,
  pinDataUri,
  pinStyleFor,
  pinSvg,
} from './mapPins.ts';
import {
  type MapTheme,
  mapTheme,
  OPENFREEMAP_STYLE_URL,
  PNOA_ID,
  pnoaSource,
  type StyleJson,
  spanishLabels,
} from './mapStyle.ts';

setWorkerUrl(maplibreWorkerUrl);

export { LibreMap };
export type MapLanguage = 'es' | 'en';

/** Iberian peninsula, the default view when there is nothing to fit (the owner shoots in Spain). */
export const IBERIA_BOUNDS: Bounds = [
  [-9.6, 35.9],
  [3.5, 43.9],
];

const TRANSPARENT_PIXEL = { width: 1, height: 1, data: new Uint8Array(4) };

export interface MapLibreLabels {
  mapTitle: string;
  markerTitle: string;
  popupClose: string;
  zoomIn: string;
  zoomOut: string;
  attributionToggle: string;
}

/** Pixel density the pins are rasterised at: sharp on retina, cheap elsewhere. */
export const PIN_PIXEL_RATIO = 2;

export const currentTheme = (): MapTheme => mapTheme(document.documentElement.dataset.theme);

/** Calls back whenever `<html data-theme>` changes (the preferences switcher flips it live). */
export function watchTheme(onChange: (theme: MapTheme) => void): () => void {
  const observer = new MutationObserver(() => onChange(currentTheme()));
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  return () => observer.disconnect();
}

const styleCache = new Map<string, Promise<StyleJson>>();

/** The base style for a theme, fetched once and with Spanish labels when the UI is Spanish. */
export function loadStyle(theme: MapTheme, language: MapLanguage): Promise<StyleJson> {
  const key = `${theme}:${language}`;
  let cached = styleCache.get(key);
  if (!cached) {
    cached = fetch(OPENFREEMAP_STYLE_URL[theme])
      .then((response) => {
        if (!response.ok) throw new Error(String(response.status));
        return response.json() as Promise<StyleJson>;
      })
      .then((style) => (language === 'es' ? spanishLabels(style) : style))
      .catch((error) => {
        styleCache.delete(key); // a failure is not left cached: the next map tries again
        throw error;
      });
    styleCache.set(key, cached);
  }
  return cached;
}

/** A design token resolved to the value the style spec reads (all tokens are hex). */
export function token(name: string, fallback: string): string {
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value || fallback;
}

interface PinRaster {
  width: number;
  height: number;
  data: Uint8ClampedArray;
}

async function rasterizePins(): Promise<Record<string, PinRaster>> {
  const ring = token('--accent', '#4fb6bf');
  const width = PIN_WIDTH * PIN_PIXEL_RATIO;
  const height = PIN_HEIGHT * PIN_PIXEL_RATIO;
  const out: Record<string, PinRaster> = {};
  for (const { id, status, state } of allPinImageIds()) {
    const style = pinStyleFor(status);
    const svg = pinSvg({ color: token(style.token, '#a1a1a1'), glyph: style.glyph, state, ring });
    const img = new Image(width, height);
    img.src = pinDataUri(svg);
    await img.decode();
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext('2d');
    if (!context) continue;
    context.drawImage(img, 0, 0, width, height);
    out[id] = { width, height, data: context.getImageData(0, 0, width, height).data };
  }
  return out;
}

/** Registers every pin image and keeps them there (a missing style image draws nothing, silently). */
async function installPins(map: LibreMap, holder: { images: Record<string, PinRaster> }) {
  holder.images = await rasterizePins();
  const add = (id: string) => {
    const image = holder.images[id];
    if (image && !map.hasImage(id)) map.addImage(id, image, { pixelRatio: PIN_PIXEL_RATIO });
  };
  for (const id of Object.keys(holder.images)) add(id);
  return add;
}

/** Puts the orthophoto into a loaded map, under the first label so place names stay on top. */
export function addOrthophoto(map: LibreMap, visible: boolean): void {
  if (!map.getSource(PNOA_ID)) map.addSource(PNOA_ID, pnoaSource());
  if (map.getLayer(PNOA_ID)) return;
  const firstLabel = map.getStyle().layers.find((layer) => layer.type === 'symbol')?.id;
  map.addLayer(
    {
      id: PNOA_ID,
      type: 'raster',
      source: PNOA_ID,
      layout: { visibility: visible ? 'visible' : 'none' },
    },
    firstLabel,
  );
}

export function setOrthophoto(map: LibreMap, visible: boolean): void {
  if (map.getLayer(PNOA_ID)) {
    map.setLayoutProperty(PNOA_ID, 'visibility', visible ? 'visible' : 'none');
  }
}

export interface PlacementMarker {
  setPoint: (point: { lat: number; lon: number }) => void;
  remove: () => void;
}

/**
 * A draggable pin to place or move a site: the pin of the reality set (to-check colours) at a
 * point, `onMove` called with every new position (a drag end counts). It is a DOM marker, so it
 * sits above the map layers and survives a style swap.
 */
export function addPlacementMarker(
  map: LibreMap,
  point: { lat: number; lon: number },
  options: { label: string; onMove: (point: { lat: number; lon: number }) => void },
): PlacementMarker {
  const width = 30;
  const height = (width * PIN_HEIGHT) / PIN_WIDTH;
  const style = pinStyleFor('to_check');
  const svg = pinSvg({
    color: token(style.token, '#d4a017'),
    glyph: style.glyph,
    state: 'focus',
    ring: token('--accent', '#4fb6bf'),
  });
  const element = document.createElement('img');
  element.src = pinDataUri(svg);
  element.width = width;
  element.height = height;
  element.alt = options.label;
  element.title = options.label;
  element.draggable = false;
  element.style.cursor = 'grab';
  const marker = new Marker({
    element,
    draggable: true,
    anchor: 'bottom',
    offset: [0, (PIN_TIP * height) / PIN_HEIGHT],
  })
    .setLngLat([point.lon, point.lat])
    .addTo(map);
  marker.on('dragend', () => {
    const at = marker.getLngLat();
    options.onMove({ lat: at.lat, lon: at.lng });
  });
  return {
    setPoint: (next) => marker.setLngLat([next.lon, next.lat]),
    remove: () => marker.remove(),
  };
}

export interface SiteMapOptions {
  container: HTMLElement;
  language: MapLanguage;
  labels: MapLibreLabels;
  /** Starting view; `bounds` wins over `center`/`zoom` when present. */
  bounds?: Bounds | null;
  center?: [number, number];
  zoom?: number;
  maxZoom?: number;
  interactive?: boolean;
  /** Read at every style load, so a theme change keeps the layer the user chose. */
  orthophoto: () => boolean;
  /** Runs after every style load (first one and theme changes): add sources and layers here. */
  onStyle: (map: LibreMap) => void;
}

export interface SiteMap {
  map: LibreMap;
  destroy: () => void;
}

/**
 * A map with the OpenFreeMap style of the current theme, the PNOA layer (hidden unless asked) and
 * the pin images. It follows the theme live: the style is swapped and `onStyle` runs again.
 */
export async function createSiteMap(options: SiteMapOptions): Promise<SiteMap> {
  const style = await loadStyle(currentTheme(), options.language);
  const { labels } = options;
  // Fit to the given bounds; with neither bounds nor a centre, show Iberia rather than the world.
  const bounds = options.bounds ?? (options.center ? null : IBERIA_BOUNDS);
  const map = new LibreMap({
    container: options.container,
    style: style as StyleSpecification,
    ...(bounds
      ? {
          bounds,
          // Pins are drawn upwards from their point and the layer toggle sits on top: more room above.
          fitBoundsOptions: {
            padding: options.bounds ? { top: 110, bottom: 50, left: 50, right: 50 } : 20,
            maxZoom: options.maxZoom ?? 16,
          },
        }
      : { center: options.center, zoom: options.zoom ?? 5 }),
    maxZoom: 19,
    interactive: options.interactive ?? true,
    // North stays up: a rotated map has to be reoriented before it can be read.
    dragRotate: false,
    pitchWithRotate: false,
    // OpenFreeMap/OSM and PNOA attribution is a licence condition: painted whole, never behind an "i".
    attributionControl: { compact: false },
    locale: {
      'Map.Title': labels.mapTitle,
      'Marker.Title': labels.markerTitle,
      'Popup.Close': labels.popupClose,
      'NavigationControl.ZoomIn': labels.zoomIn,
      'NavigationControl.ZoomOut': labels.zoomOut,
      'AttributionControl.ToggleAttribution': labels.attributionToggle,
    },
  });
  map.touchZoomRotate.disableRotation();
  if (options.interactive ?? true) {
    map.addControl(new NavigationControl({ showCompass: false }), 'bottom-right');
  }

  const holder: { images: Record<string, PinRaster> } = { images: {} };
  let addPin: ((id: string) => void) | null = null;
  const pinIds = new Set(allPinImageIds().map(({ id }) => id));
  map.on('styleimagemissing', (event) => {
    if (pinIds.has(event.id)) addPin?.(event.id);
    // The OpenFreeMap style references sprite icons that are not in its sprite (e.g. "circle-11"):
    // a transparent pixel keeps MapLibre from warning about each one.
    else if (!map.hasImage(event.id)) map.addImage(event.id, TRANSPARENT_PIXEL);
  });

  // The container can still be settling when the map is created (islands hydrate before the
  // layout is final): without a resize the canvas keeps a stale size and nothing paints until
  // the user interacts. Resize on every container change, and force one paint when loaded.
  const resizeObserver = new ResizeObserver(() => map.resize());
  resizeObserver.observe(options.container);
  map.once('load', () => {
    map.resize();
    map.triggerRepaint();
  });

  let generation = 0;
  map.on('style.load', async () => {
    const mine = ++generation;
    addPin = await installPins(map, holder);
    if (mine !== generation) return; // a newer style load took over
    addOrthophoto(map, options.orthophoto());
    options.onStyle(map);
  });

  const stopTheme = watchTheme((theme) => {
    loadStyle(theme, options.language)
      .then((next) => map.setStyle(next as StyleSpecification, { diff: false }))
      .catch(() => {
        // The old style stays: a map in the wrong theme is better than no map.
      });
  });

  return {
    map,
    destroy: () => {
      stopTheme();
      resizeObserver.disconnect();
      map.remove();
    },
  };
}
