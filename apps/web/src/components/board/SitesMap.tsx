// SPDX-License-Identifier: AGPL-3.0-or-later
// Small map of the Sites panel: the project's pins, the chosen one drawn bigger and ringed.
// Loaded lazily by SitesPanel (it pulls MapLibre), so the canvas does not pay for it up front.
import type { GeoJSONSource } from 'maplibre-gl';
import { useEffect, useRef, useState } from 'react';
import type { BoardCopy, SiteRow } from '../../lib/board.ts';
import { boundsOf, ensureSpan } from '../../lib/mapGeo.ts';
import { createSiteMap, type SiteMap } from '../../lib/maplibre.ts';
import { PIN_HEIGHT, PIN_TIP, pinImageId } from '../../lib/mapPins.ts';
import { pinCollection } from '../../lib/mapStyle.ts';

interface Props {
  rows: readonly SiteRow[];
  selectedId: string | null;
  onPick: (id: string | null) => void;
  locale: 'es' | 'en';
  copy: BoardCopy;
}

const SOURCE = 'board-sites';
const LAYER = 'board-sites-pins';
const PIN_PX = 30;
const PIN_PX_SELECTED = 40;

const dataOf = (rows: readonly SiteRow[], selectedId: string | null) =>
  pinCollection(
    rows.map((r) => ({
      id: r.id,
      name: r.name,
      lat: r.lat,
      lon: r.lon,
      icon: pinImageId(r.reality, r.id === selectedId ? 'focus' : 'normal'),
    })),
  );

export default function SitesMap({ rows, selectedId, onPick, locale, copy }: Props) {
  const holder = useRef<HTMLElement>(null);
  const siteMap = useRef<SiteMap | null>(null);
  const [failed, setFailed] = useState(false);
  const latest = useRef({ rows, selectedId, onPick });
  latest.current = { rows, selectedId, onPick };

  // Frame the pins once per set of points, not on every selection.
  const framingKey = rows.map((r) => `${r.id}:${r.lat}:${r.lon}`).join('|');
  // biome-ignore lint/correctness/useExhaustiveDependencies: the key stands for the rows' points
  useEffect(() => {
    const container = holder.current;
    if (!container) return;
    const points = latest.current.rows.flatMap((r) =>
      r.lat != null && r.lon != null ? [{ lat: r.lat, lon: r.lon }] : [],
    );
    const box = boundsOf(points);
    let cancelled = false;
    createSiteMap({
      container,
      language: locale,
      labels: copy.maplibre,
      bounds: box ? ensureSpan(box) : null,
      maxZoom: 15,
      orthophoto: () => false,
      onStyle: (map) => {
        map.addSource(SOURCE, {
          type: 'geojson',
          data: dataOf(latest.current.rows, latest.current.selectedId),
        });
        map.addLayer({
          id: LAYER,
          type: 'symbol',
          source: SOURCE,
          layout: {
            'icon-image': ['get', 'icon'],
            'icon-size': [
              'case',
              ['==', ['get', 'id'], latest.current.selectedId ?? ''],
              PIN_PX_SELECTED / PIN_HEIGHT,
              PIN_PX / PIN_HEIGHT,
            ],
            'icon-anchor': 'bottom',
            'icon-offset': [0, PIN_TIP],
            'icon-allow-overlap': true,
            'icon-ignore-placement': true,
          },
        });
      },
    })
      .then((created) => {
        if (cancelled) {
          created.destroy();
          return;
        }
        siteMap.current = created;
        const { map } = created;
        const idAt = (point: { x: number; y: number }): string | null => {
          const hit = map.queryRenderedFeatures([point.x, point.y], { layers: [LAYER] })[0];
          const id = hit?.properties?.id;
          return typeof id === 'string' ? id : null;
        };
        map.on('click', (event) => {
          const id = idAt(event.point);
          latest.current.onPick(id === latest.current.selectedId ? null : id);
        });
        map.on('mousemove', (event) => {
          map.getCanvas().style.cursor = idAt(event.point) ? 'pointer' : '';
        });
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
      siteMap.current?.destroy();
      siteMap.current = null;
    };
  }, [locale, copy.maplibre, framingKey]);

  useEffect(() => {
    const map = siteMap.current?.map;
    if (!map) return;
    const source = map.getSource(SOURCE) as GeoJSONSource | undefined;
    source?.setData(dataOf(rows, selectedId));
    if (map.getLayer(LAYER)) {
      map.setLayoutProperty(LAYER, 'icon-size', [
        'case',
        ['==', ['get', 'id'], selectedId ?? ''],
        PIN_PX_SELECTED / PIN_HEIGHT,
        PIN_PX / PIN_HEIGHT,
      ]);
    }
  }, [rows, selectedId]);

  return (
    <div className="border-border bg-surface-2 relative h-44 shrink-0 overflow-hidden rounded-lg border">
      <div className="absolute inset-0">
        <section ref={holder} className="size-full" aria-label={copy.sites.mapLabel} />
      </div>
      {failed ? (
        <p role="alert" className="text-warn absolute inset-x-3 top-3 text-sm">
          {copy.sites.mapFailed}
        </p>
      ) : null}
    </div>
  );
}
