// SPDX-License-Identifier: AGPL-3.0-or-later
// E10/E11 · The map inside the site dialog: tap to drop the pin, drag it to adjust, so placing a site
// works from every place the dialog opens (the map screen, the site sheet, a shot) and the dialog
// never has to hide. The text field stays the keyboard path. Client-only; the dialog loads it lazily
// so MapLibre is not in the bundle of a page that never opens the form.
import { Layers, MapPin } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { type LatLon, round6 } from '../../lib/mapGeo.ts';
import {
  addPlacementMarker,
  createSiteMap,
  type MapLibreLabels,
  type PlacementMarker,
  type SiteMap,
  setOrthophoto,
} from '../../lib/maplibre.ts';
import { cn } from '../../lib/utils.ts';

export interface SitePointMapCopy {
  mapLabel: string;
  mapHint: string;
  layerSchematic: string;
  layerOrtho: string;
  layerLabel: string;
  mapFailed: string;
  pinLabel: string;
  maplibre: MapLibreLabels;
}

interface Props {
  /** The pin, or null when the site has no point yet. */
  point: LatLon | null;
  /** Where to look while there is no pin (the project's sites): the map starts there. */
  near: LatLon | null;
  locale: 'es' | 'en';
  copy: SitePointMapCopy;
  onChange: (point: LatLon) => void;
}

const FIND_ZOOM = 15;

export default function SitePointMap({ point, near, locale, copy, onChange }: Props) {
  const holder = useRef<HTMLElement>(null);
  const siteMap = useRef<SiteMap | null>(null);
  const marker = useRef<PlacementMarker | null>(null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const [ortho, setOrtho] = useState(false);
  const orthoRef = useRef(false);
  orthoRef.current = ortho;
  // The map is created once; what changes later reaches it through these refs and effects.
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;
  const start = useRef({ point, near });

  useEffect(() => {
    const container = holder.current;
    if (!container) return;
    let cancelled = false;
    const { point: first, near: around } = start.current;
    const centre = first ?? around;
    createSiteMap({
      container,
      language: locale,
      labels: copy.maplibre,
      ...(centre
        ? { center: [centre.lon, centre.lat] as [number, number], zoom: first ? FIND_ZOOM : 10 }
        : {}),
      orthophoto: () => orthoRef.current,
      onStyle: () => {},
    })
      .then((created) => {
        if (cancelled) {
          created.destroy();
          return;
        }
        siteMap.current = created;
        created.map.getCanvas().style.cursor = 'crosshair';
        created.map.on('click', (event) =>
          onChangeRef.current({ lat: round6(event.lngLat.lat), lon: round6(event.lngLat.lng) }),
        );
        setReady(true);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
      marker.current?.remove();
      marker.current = null;
      siteMap.current?.destroy();
      siteMap.current = null;
      setReady(false);
    };
  }, [locale, copy.maplibre]);

  // The point (typed, searched, clicked or dragged) → the pin, and the view follows a new one.
  const lat = point?.lat;
  const lon = point?.lon;
  // biome-ignore lint/correctness/useExhaustiveDependencies: `copy.pinLabel` only labels a new pin.
  useEffect(() => {
    const map = siteMap.current?.map;
    if (!ready || !map) return;
    if (lat === undefined || lon === undefined) {
      marker.current?.remove();
      marker.current = null;
      return;
    }
    if (marker.current) marker.current.setPoint({ lat, lon });
    else {
      marker.current = addPlacementMarker(
        map,
        { lat, lon },
        {
          label: copy.pinLabel,
          onMove: (at) => onChangeRef.current({ lat: round6(at.lat), lon: round6(at.lon) }),
        },
      );
    }
    const bounds = map.getBounds();
    const inView = bounds.contains([lon, lat]);
    // A click or a drag lands inside the view and the map stays put; a far point (a search hit,
    // pasted coordinates) takes the view there.
    if (!inView || map.getZoom() < 12) {
      map.easeTo({ center: [lon, lat], zoom: Math.max(map.getZoom(), FIND_ZOOM) });
    }
  }, [ready, lat, lon]);

  useEffect(() => {
    const map = siteMap.current?.map;
    if (map) setOrthophoto(map, ortho);
  }, [ortho]);

  return (
    <div>
      <div className="border-border bg-surface relative h-56 overflow-hidden rounded-lg border sm:h-64">
        {/* MapLibre makes its container `position: relative`: a wrapper fills the panel instead. */}
        <div className="absolute inset-0">
          <section ref={holder} className="size-full" aria-label={copy.mapLabel} />
        </div>
        {failed ? (
          <p role="alert" className="text-warn bg-surface/90 absolute inset-x-3 top-3 text-sm">
            {copy.mapFailed}
          </p>
        ) : null}
        <fieldset className="absolute top-2 left-2 flex gap-1 border-0 p-0">
          <legend className="sr-only">{copy.layerLabel}</legend>
          {[
            { value: false, label: copy.layerSchematic, icon: MapPin },
            { value: true, label: copy.layerOrtho, icon: Layers },
          ].map(({ value, label, icon: Icon }) => (
            <button
              key={label}
              type="button"
              aria-pressed={ortho === value}
              onClick={() => setOrtho(value)}
              className={cn(
                'inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 font-mono text-[0.6875rem] tracking-[1.5px] uppercase outline-none focus-visible:ring-2 focus-visible:ring-accent pointer-coarse:h-11',
                ortho === value
                  ? 'border-accent bg-accent-soft text-fg'
                  : 'border-control-border bg-surface/90 text-fg-muted hover:text-fg',
              )}
            >
              <Icon className="size-3.5" aria-hidden="true" />
              {label}
            </button>
          ))}
        </fieldset>
      </div>
      <p className="text-fg-muted mt-1.5 text-xs">{copy.mapHint}</p>
    </div>
  );
}
