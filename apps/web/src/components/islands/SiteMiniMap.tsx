// SPDX-License-Identifier: AGPL-3.0-or-later
// E11 · Mini map of one location: the same OpenFreeMap style (theme-aware), an orthophoto toggle
// and a single pin coloured and glyphed by its status. Client-only island.
import { Layers, MapPin } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { Locale, Messages } from '../../lib/i18n/index.ts';
import { ensureSpan } from '../../lib/mapGeo.ts';
import { createSiteMap, type SiteMap, setOrthophoto } from '../../lib/maplibre.ts';
import { PIN_HEIGHT, PIN_TIP, pinImageId } from '../../lib/mapPins.ts';
import { pinCollection } from '../../lib/mapStyle.ts';
import type { RealityStatus } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';

export type SiteMiniMapCopy = Pick<Messages, 'siteSheet' | 'sitesMap'>;

interface Props {
  id: string;
  name: string;
  lat: number;
  lon: number;
  status: RealityStatus;
  locale: Locale;
  copy: SiteMiniMapCopy;
}

const SOURCE = 'site';
const LAYER = 'site-pin';

export default function SiteMiniMap({ id, name, lat, lon, status, locale, copy }: Props) {
  const holder = useRef<HTMLElement>(null);
  const siteMap = useRef<SiteMap | null>(null);
  const [ortho, setOrtho] = useState(false);
  const [failed, setFailed] = useState(false);
  const orthoRef = useRef(false);
  orthoRef.current = ortho;

  useEffect(() => {
    const container = holder.current;
    if (!container) return;
    let cancelled = false;
    createSiteMap({
      container,
      language: locale,
      labels: copy.sitesMap.maplibre,
      bounds: ensureSpan([
        [lon, lat],
        [lon, lat],
      ]),
      maxZoom: 15,
      orthophoto: () => orthoRef.current,
      onStyle: (map) => {
        map.addSource(SOURCE, {
          type: 'geojson',
          data: pinCollection([{ id, name, lat, lon, icon: pinImageId(status, 'normal') }]),
        });
        map.addLayer({
          id: LAYER,
          type: 'symbol',
          source: SOURCE,
          layout: {
            'icon-image': ['get', 'icon'],
            'icon-size': 38 / PIN_HEIGHT,
            'icon-anchor': 'bottom',
            'icon-offset': [0, PIN_TIP],
            'icon-allow-overlap': true,
            'icon-ignore-placement': true,
          },
        });
      },
    })
      .then((created) => {
        if (cancelled) created.destroy();
        else siteMap.current = created;
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
      siteMap.current?.destroy();
      siteMap.current = null;
    };
  }, [id, name, lat, lon, status, locale, copy.sitesMap.maplibre]);

  useEffect(() => {
    const map = siteMap.current?.map;
    if (map) setOrthophoto(map, ortho);
  }, [ortho]);

  const t = copy.sitesMap;
  return (
    <div className="border-border bg-surface relative h-72 overflow-hidden rounded-lg border">
      {/* MapLibre makes its container `position: relative`: a wrapper fills the panel instead. */}
      <div className="absolute inset-0">
        <section ref={holder} className="size-full" aria-label={copy.siteSheet.miniMapLabel} />
      </div>
      {failed ? (
        <p role="alert" className="text-warn absolute inset-x-4 top-4 text-sm">
          {t.mapFailed}
        </p>
      ) : null}
      <fieldset className="absolute top-3 left-3 flex gap-1 border-0 p-0">
        <legend className="sr-only">{t.layerLabel}</legend>
        {[
          { value: false, label: t.layerSchematic, icon: MapPin },
          { value: true, label: t.layerOrtho, icon: Layers },
        ].map(({ value, label, icon: Icon }) => (
          <button
            key={label}
            type="button"
            aria-pressed={ortho === value}
            onClick={() => setOrtho(value)}
            className={cn(
              'inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 font-mono text-[0.6875rem] tracking-[1.5px] uppercase outline-none focus-visible:ring-2 focus-visible:ring-accent',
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
  );
}
