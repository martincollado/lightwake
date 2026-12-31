// SPDX-License-Identifier: AGPL-3.0-or-later
// E10 · Locations map: MapLibre over OpenFreeMap (+ PNOA orthophoto toggle), pins coloured AND
// glyphed by reality status, clustering, a side list synced both ways, `?shots=` highlighting and
// the «sin coordenadas» list with «Resolver coordenadas». Client-only island: the page around it
// is server-rendered Astro.
import {
  ExternalLink,
  Layers,
  MapPin,
  MapPinOff,
  Pencil,
  Plus,
  Search,
  Star,
  X,
} from 'lucide-react';
import type { GeoJSONSource, SymbolLayerSpecification } from 'maplibre-gl';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import { formatCoords } from '../../lib/format.ts';
import { centroidOf } from '../../lib/geocode.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import {
  countByFilter,
  formatLatLon,
  framing,
  hasCoords,
  type ListFilter,
  locationsForShots,
  matchesFilter,
} from '../../lib/mapGeo.ts';
import {
  addPlacementMarker,
  createSiteMap,
  type LibreMap,
  type PlacementMarker,
  type SiteMap,
  setOrthophoto,
  token,
} from '../../lib/maplibre.ts';
import { PIN_HEIGHT, PIN_TIP, pinImageId } from '../../lib/mapPins.ts';
import { labelFont, pinCollection } from '../../lib/mapStyle.ts';
import { draftFromLocation, emptyDraft, parsePlace, type SiteDraft } from '../../lib/siteForm.ts';
import type { RealityStatus, SiteLocation } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import { useEditingPresence, useLiveRefresher } from '../live/useLive.ts';
import { RealityBadge } from '../RealityBadge.tsx';
import { Button } from '../ui/button.tsx';
import EmptyState from '../ui/EmptyState.tsx';
import SiteAutosaveDialog from './SiteAutosaveDialog.tsx';
import { createSite, SiteFormDialog } from './SiteForm.tsx';

export type LocationsMapCopy = Pick<
  Messages,
  'sites' | 'sitesMap' | 'sitesEdit' | 'enums' | 'errors' | 'common' | 'onboarding'
>;

/** The card edge says the state before the badge is read: colour of the reality token. */
const EDGE: Record<RealityStatus, string> = {
  safe: 'border-l-ok',
  permit: 'border-l-info',
  to_check: 'border-l-warn',
  changed: 'border-l-control-border',
};

interface Props {
  slug: string;
  locale: Locale;
  copy: LocationsMapCopy;
  initialLocations: SiteLocation[];
  /** Shot codes from `?shots=`, already parsed. */
  highlightCodes: string[];
  /** Location id from `?sel=` (the sheet's «Abrir en el mapa»). */
  initialSelected: string | null;
  canEdit: boolean;
  /** Cloud only: the workspace the address search asks on behalf of. */
  cloud?: { workspaceId: string } | null;
}

const SOURCE = 'sites';
const FOCUS_SOURCE = 'sites-focus';
const LAYERS = {
  clusters: 'sites-clusters',
  counts: 'sites-cluster-count',
  points: 'sites-points',
  focus: 'sites-focus-points',
} as const;
const PIN_PX = 30;
const FOCUS_PX = 38;

/** The site form in progress: a new site (`id` null) or an existing one, and its pin pick. */
interface Editor {
  id: string | null;
  draft: SiteDraft;
  /** The dialog is hidden while the user clicks the map. */
  picking: boolean;
  error: string | null;
  saving: boolean;
  /** A point chosen on the big map while editing: applied to the self-saving dialog. */
  picked?: { place: string };
}

export default function LocationsMap({
  slug,
  locale,
  copy,
  initialLocations,
  highlightCodes,
  initialSelected,
  canEdit,
  cloud,
}: Props) {
  const t = copy.sitesMap;
  const [locations, setLocations] = useState(initialLocations);
  const [manualIds, setManualIds] = useState<ReadonlySet<string>>(new Set());
  const [filter, setFilter] = useState<ListFilter>('all');
  const [selectedId, setSelectedId] = useState<string | null>(initialSelected);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [ortho, setOrtho] = useState(false);
  const [editor, setEditor] = useState<Editor | null>(null);
  const placement = useRef<PlacementMarker | null>(null);
  const dropPinRef = useRef<(point: { lat: number; lon: number }) => void>(() => undefined);
  const [mapFailed, setMapFailed] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  // The site form is open: say so, and the pill's «Actualizar» does not run under it.
  useEditingPresence(slug, editor ? { kind: 'site', id: editor.id ?? 'new' } : null);
  // The pill's «Actualizar» refetches the sites in place instead of reloading the page.
  useLiveRefresher(slug, ['sitesMap'], async () => {
    setLocations(await browserApi().locations(slug));
  });

  const holder = useRef<HTMLElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const siteMap = useRef<SiteMap | null>(null);
  const ready = useRef(false);

  const highlighted = useMemo(
    () => locationsForShots(locations, highlightCodes),
    [locations, highlightCodes],
  );
  const counts = useMemo(() => countByFilter(locations), [locations]);
  const visible = useMemo(
    () => locations.filter((l) => matchesFilter(l, filter)),
    [locations, filter],
  );
  const selected = locations.find((l) => l.id === selectedId) ?? null;

  // The map's callbacks are created once; they read the latest state through these refs.
  const latest = useRef({
    visible,
    highlighted,
    selectedId,
    hoveredId,
    locations,
    editor,
    ortho,
  });
  latest.current = { visible, highlighted, selectedId, hoveredId, locations, editor, ortho };

  const pushData = useCallback((map: LibreMap) => {
    const { visible, highlighted, selectedId, hoveredId } = latest.current;
    const base = map.getSource(SOURCE) as GeoJSONSource | undefined;
    const focus = map.getSource(FOCUS_SOURCE) as GeoJSONSource | undefined;
    base?.setData(
      pinCollection(
        visible.map((l) => ({
          id: l.id,
          name: l.name,
          lat: l.lat,
          lon: l.lon,
          icon: pinImageId(l.reality, 'normal'),
        })),
      ),
    );
    // Selected, hovered and highlighted (by ?shots) pins are drawn again, bigger and ringed, on top
    // of the clusters: they stay findable even where their neighbours are folded into a circle.
    focus?.setData(
      pinCollection(
        visible
          .filter((l) => l.id === selectedId || l.id === hoveredId || highlighted.has(l.id))
          .map((l) => ({
            id: l.id,
            name: l.name,
            lat: l.lat,
            lon: l.lon,
            icon: pinImageId(l.reality, 'focus'),
          })),
      ),
    );
  }, []);

  // Map: created once. Sources and layers are (re)added on every style load, so a theme change
  // that swaps the style gets them back.
  useEffect(() => {
    const container = holder.current;
    if (!container) return;
    let cancelled = false;
    const box = framing(
      latest.current.locations,
      new Set([
        ...latest.current.highlighted,
        ...(latest.current.selectedId ? [latest.current.selectedId] : []),
      ]),
    );

    createSiteMap({
      container,
      language: locale,
      labels: t.maplibre,
      bounds: box,
      maxZoom: 15,
      orthophoto: () => latest.current.ortho,
      onStyle: (map) => {
        const paper = token('--bg', '#0a0a0a');
        const ink = token('--fg', '#fafafa');
        const empty = pinCollection([]);
        map.addSource(SOURCE, {
          type: 'geojson',
          data: empty,
          cluster: true,
          clusterRadius: 50,
          clusterMaxZoom: 13,
        });
        map.addSource(FOCUS_SOURCE, { type: 'geojson', data: empty });
        // A cluster mixes statuses, so it is ink on paper and says only a count.
        map.addLayer({
          id: LAYERS.clusters,
          type: 'circle',
          source: SOURCE,
          filter: ['has', 'point_count'],
          paint: {
            'circle-color': paper,
            'circle-radius': ['step', ['get', 'point_count'], 14, 10, 17, 100, 21],
            'circle-stroke-color': ink,
            'circle-stroke-width': 2,
          },
        });
        map.addLayer({
          id: LAYERS.counts,
          type: 'symbol',
          source: SOURCE,
          filter: ['has', 'point_count'],
          layout: {
            'text-field': ['to-string', ['get', 'point_count']],
            'text-font': labelFont(map.getStyle().layers),
            'text-size': 12,
            'text-allow-overlap': true,
            'text-ignore-placement': true,
          },
          paint: { 'text-color': ink },
        });
        const pinLayout = (px: number): SymbolLayerSpecification['layout'] => ({
          'icon-image': ['get', 'icon'],
          'icon-size': px / PIN_HEIGHT,
          'icon-anchor': 'bottom',
          'icon-offset': [0, PIN_TIP],
          'icon-allow-overlap': true,
          'icon-ignore-placement': true,
          'symbol-z-order': 'viewport-y',
        });
        map.addLayer({
          id: LAYERS.points,
          type: 'symbol',
          source: SOURCE,
          filter: ['!', ['has', 'point_count']],
          layout: pinLayout(PIN_PX),
        });
        map.addLayer({
          id: LAYERS.focus,
          type: 'symbol',
          source: FOCUS_SOURCE,
          layout: pinLayout(FOCUS_PX),
        });
        ready.current = true;
        pushData(map);
      },
    })
      .then((created) => {
        if (cancelled) {
          created.destroy();
          return;
        }
        siteMap.current = created;
        const { map } = created;

        const hitAt = (point: { x: number; y: number }) => {
          const layers = [LAYERS.focus, LAYERS.points, LAYERS.clusters].filter((id) =>
            map.getLayer(id),
          );
          if (!ready.current || layers.length === 0) return null;
          const feature = map.queryRenderedFeatures([point.x, point.y], { layers })[0];
          if (!feature) return null;
          const p = feature.properties ?? {};
          if (p.cluster === true && typeof p.cluster_id === 'number') {
            const at = (feature.geometry as { coordinates: [number, number] }).coordinates;
            return { kind: 'cluster' as const, clusterId: p.cluster_id, at, count: p.point_count };
          }
          return typeof p.id === 'string' ? { kind: 'point' as const, id: p.id } : null;
        };

        // One click handler decides every outcome (picking a point, opening a cluster, selecting
        // a pin, clearing), so a pin's click never also reaches a second listener.
        map.on('click', async (event) => {
          if (latest.current.editor?.picking) {
            dropPinRef.current({ lat: event.lngLat.lat, lon: event.lngLat.lng });
            return;
          }
          const hit = hitAt(event.point);
          if (hit?.kind === 'cluster') {
            const source = map.getSource(SOURCE) as GeoJSONSource;
            const zoom = await source.getClusterExpansionZoom(hit.clusterId);
            map.easeTo({ center: hit.at, zoom: Math.min(zoom, map.getMaxZoom()) });
            return;
          }
          const id = hit?.kind === 'point' ? hit.id : null;
          setSelectedId(id);
          if (id) {
            listRef.current
              ?.querySelector(`[data-site-id="${CSS.escape(id)}"]`)
              ?.scrollIntoView({ block: 'nearest' });
          }
        });

        map.on('mousemove', (event) => {
          const picking = latest.current.editor?.picking === true;
          const hit = picking ? null : hitAt(event.point);
          const canvas = map.getCanvas();
          canvas.style.cursor = picking ? 'crosshair' : hit ? 'pointer' : '';
          const id = hit?.kind === 'point' ? hit.id : null;
          canvas.title =
            hit?.kind === 'cluster'
              ? fmt(t.clusterTitle, { n: hit.count as number })
              : id
                ? (latest.current.locations.find((l) => l.id === id)?.name ?? '')
                : '';
          setHoveredId((previous) => (previous === id ? previous : id));
        });
        map.on('mouseout', () => setHoveredId(null));
      })
      .catch(() => {
        if (!cancelled) setMapFailed(true);
      });

    return () => {
      cancelled = true;
      ready.current = false;
      siteMap.current?.destroy();
      siteMap.current = null;
    };
    // Created once: later changes reach the map through `pushData` and the refs.
  }, [locale, pushData, t.clusterTitle, t.maplibre]);

  // State → map data.
  // biome-ignore lint/correctness/useExhaustiveDependencies: the deps are the state `pushData` reads.
  useEffect(() => {
    const map = siteMap.current?.map;
    if (map && ready.current) pushData(map);
  }, [visible, highlighted, selectedId, hoveredId, pushData]);

  useEffect(() => {
    const map = siteMap.current?.map;
    if (map) setOrthophoto(map, ortho);
  }, [ortho]);

  const select = (location: SiteLocation) => {
    setSelectedId(location.id);
    const map = siteMap.current?.map;
    if (map && hasCoords(location)) {
      map.easeTo({ center: [location.lon, location.lat], zoom: Math.max(map.getZoom(), 14) });
    }
  };

  const [pinned, setPinned] = useState(false);

  const clearPin = useCallback(() => {
    placement.current?.remove();
    placement.current = null;
    setPinned(false);
  }, []);

  // One pin, dropped by a click and moved by dragging: both write the text of the form's field.
  const dropPin = useCallback(
    (point: { lat: number; lon: number }) => {
      const map = siteMap.current?.map;
      if (!map) return;
      const write = (at: { lat: number; lon: number }) =>
        setEditor((cur) =>
          cur ? { ...cur, draft: { ...cur.draft, place: formatLatLon(at) } } : cur,
        );
      write(point);
      if (placement.current) placement.current.setPoint(point);
      else {
        placement.current = addPlacementMarker(map, point, {
          label: copy.sitesEdit.pick.pinLabel,
          onMove: write,
        });
      }
      setPinned(true);
    },
    [copy.sitesEdit.pick.pinLabel],
  );

  dropPinRef.current = dropPin;
  useEffect(() => clearPin, [clearPin]);

  const openEditor = (location: SiteLocation | null) => {
    setNotice(null);
    if (location) setSelectedId(location.id);
    setEditor({
      id: location?.id ?? null,
      draft: location ? draftFromLocation(location) : emptyDraft(),
      picking: false,
      error: null,
      saving: false,
    });
  };

  const closeEditor = () => {
    clearPin();
    setEditor(null);
  };

  const beginPick = (place = editor?.draft.place ?? '') => {
    if (!editor) return;
    const point = parsePlace(place);
    setEditor({ ...editor, draft: { ...editor.draft, place }, picking: true, error: null });
    if (point) {
      dropPin(point);
      siteMap.current?.map.easeTo({ center: [point.lon, point.lat], zoom: 15 });
    }
  };

  const endPick = (use: boolean) => {
    if (!editor) return;
    if (!use) {
      const before = editor.id ? locations.find((l) => l.id === editor.id) : null;
      setEditor({
        ...editor,
        picking: false,
        draft: { ...editor.draft, place: before ? draftFromLocation(before).place : '' },
      });
    } else {
      // Editing a saved site, the chosen point goes to the self-saving dialog.
      setEditor({ ...editor, picking: false, picked: { place: editor.draft.place } });
    }
    clearPin();
  };

  const show = (saved: SiteLocation, current: SiteLocation | null) => {
    setLocations((all) =>
      current ? all.map((l) => (l.id === saved.id ? saved : l)) : [...all, saved],
    );
    if (hasCoords(saved) && (!current || current.lat !== saved.lat || current.lon !== saved.lon)) {
      setManualIds((ids) => new Set(ids).add(saved.id));
      siteMap.current?.map.easeTo({ center: [saved.lon, saved.lat], zoom: 14 });
    }
    setSelectedId(saved.id);
  };

  const submit = async () => {
    if (!editor) return;
    setEditor({ ...editor, saving: true, error: null });
    const result = await createSite(slug, editor.draft, copy);
    if (!result.ok) {
      setEditor((cur) => (cur ? { ...cur, saving: false, error: result.message } : null));
      return;
    }
    const saved = result.location;
    show(saved, null);
    setNotice(fmt(copy.sitesEdit.notices.created, { name: saved.name }));
    closeEditor();
  };

  const shotsLabel = (n: number) => plural(locale, t.shotsCount, n);
  const filters: { key: ListFilter; label: string }[] = [
    { key: 'all', label: t.filterAll },
    { key: 'to_check', label: t.filterToCheck },
    { key: 'no_coords', label: t.filterNoCoords },
  ];
  const editingLocation = editor?.id ? (locations.find((l) => l.id === editor.id) ?? null) : null;
  const noneLocated = counts.no_coords === counts.all && counts.all > 0;
  const codesText = highlightCodes.join(', ');

  return (
    <div className="space-y-3">
      {highlightCodes.length > 0 ? (
        <div
          role="status"
          className="border-border bg-surface flex flex-wrap items-center justify-between gap-3 rounded-md border px-3 py-2 text-sm"
        >
          <span className="inline-flex items-center gap-2">
            <Star className="text-accent size-4" aria-hidden="true" />
            {fmt(highlighted.size > 0 ? t.highlightedBanner : t.highlightedNone, {
              codes: codesText,
            })}
          </span>
          <a
            className="text-accent text-sm hover:underline"
            href={`/p/${encodeURIComponent(slug)}/sitios`}
          >
            {t.clearHighlight}
          </a>
        </div>
      ) : null}
      {notice ? (
        <p role="status" className="text-ok text-sm">
          {notice}
        </p>
      ) : null}

      {/* Split by the width of the page box, not the window: the floating sidebar and the
          assistant panel take up to 280 + 400 px of it (DESIGN.md, «Page body»). */}
      <div className="grid gap-4 @2xl:grid-cols-[minmax(0,1fr)_20rem] @3xl:grid-cols-[minmax(0,1fr)_24rem] @[66rem]:grid-cols-[minmax(0,1fr)_32rem]">
        <div className="border-border bg-surface relative h-[55dvh] min-h-90 overflow-hidden rounded-lg border md:h-[38dvh] md:min-h-80 @2xl:h-[calc(100dvh-11rem)] @2xl:min-h-90">
          {/* MapLibre's stylesheet makes its container `position: relative`, which would beat an
              `absolute` utility on the same node: the box that fills the panel is a wrapper. */}
          <div className="absolute inset-0">
            <section ref={holder} className="size-full" aria-label={t.mapLabel} />
          </div>
          {mapFailed ? (
            <p role="alert" className="text-warn absolute inset-x-4 top-4 text-sm">
              {t.mapFailed}
            </p>
          ) : null}
          {noneLocated && !mapFailed ? (
            <p className="bg-surface/90 text-fg-muted absolute inset-x-4 top-14 rounded-md px-3 py-2 text-sm">
              {t.noneLocated}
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
                  'inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 font-mono text-[0.6875rem] tracking-[1.5px] uppercase focus-visible:ring-2 focus-visible:ring-accent outline-none',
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

          {editor?.picking ? (
            <div
              role="status"
              className="border-accent bg-surface absolute right-18 bottom-4 left-3 flex flex-wrap items-center justify-between gap-3 rounded-md border px-3 py-2 text-sm sm:right-auto sm:left-1/2 sm:w-max sm:max-w-[calc(100%-9rem)] sm:-translate-x-1/2"
            >
              <span>
                {pinned
                  ? fmt(copy.sitesEdit.pick.chosen, { coords: editor.draft.place })
                  : editingLocation
                    ? fmt(copy.sitesEdit.pick.hint, { name: editingLocation.name })
                    : copy.sitesEdit.pick.hintNew}
              </span>
              <span className="flex gap-2">
                <Button size="sm" variant="outline" onClick={() => endPick(false)}>
                  {copy.sitesEdit.pick.cancel}
                </Button>
                <Button size="sm" disabled={!pinned} onClick={() => endPick(true)}>
                  {copy.sitesEdit.pick.use}
                </Button>
              </span>
            </div>
          ) : selected ? (
            <div className="border-border bg-surface absolute bottom-4 left-4 max-w-72 rounded-md border p-3">
              <div className="flex items-start justify-between gap-2">
                <p className="font-display text-sm">{selected.name}</p>
                <button
                  type="button"
                  aria-label={copy.common.close}
                  onClick={() => setSelectedId(null)}
                  className="text-fg-muted hover:text-fg inline-flex shrink-0 items-center justify-center pointer-coarse:-mt-2.5 pointer-coarse:-mr-2.5 pointer-coarse:size-11"
                >
                  <X className="size-4" aria-hidden="true" />
                </button>
              </div>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <RealityBadge
                  status={selected.reality}
                  label={copy.enums.reality[selected.reality]}
                />
                <span className="label-mono text-[0.625rem]">
                  {shotsLabel(selected.shots.length)}
                </span>
              </div>
              <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1">
                <a
                  className="text-accent inline-flex items-center gap-1.5 text-sm hover:underline"
                  href={`/p/${encodeURIComponent(slug)}/sitios/${encodeURIComponent(selected.slug)}`}
                >
                  <ExternalLink className="size-3.5" aria-hidden="true" />
                  {t.openSheet}
                </a>
                {canEdit ? (
                  <button
                    type="button"
                    onClick={() => openEditor(selected)}
                    className="text-accent inline-flex items-center gap-1.5 rounded-sm text-sm outline-none hover:underline focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    <Pencil className="size-3.5" aria-hidden="true" />
                    {copy.sitesEdit.list.edit}
                  </button>
                ) : null}
              </div>
            </div>
          ) : null}
        </div>

        <aside className="flex min-h-0 flex-col gap-3 @2xl:h-[calc(100dvh-11rem)]">
          {canEdit ? (
            <Button onClick={() => openEditor(null)} className="self-start">
              <Plus aria-hidden="true" />
              {copy.sitesEdit.newSite}
            </Button>
          ) : null}
          <fieldset className="flex flex-wrap gap-2 border-0 p-0 @2xl:gap-1.5 @3xl:gap-2">
            <legend className="sr-only">{t.filtersLabel}</legend>
            {filters.map(({ key, label }) => (
              <button
                key={key}
                type="button"
                aria-pressed={filter === key}
                onClick={() => setFilter(key)}
                className={cn(
                  'h-8 rounded-md border px-3 @2xl:px-1.5 @3xl:px-3 text-[0.8125rem] focus-visible:ring-2 focus-visible:ring-accent outline-none',
                  filter === key
                    ? 'border-accent bg-accent-soft text-fg'
                    : 'border-control-border text-fg-muted hover:text-fg',
                )}
              >
                {label} <span className="data-mono text-[0.6875rem]">{counts[key]}</span>
              </button>
            ))}
          </fieldset>

          {locations.length === 0 ? (
            <EmptyState
              icon="sites"
              title={copy.onboarding.empty.sites.title}
              body={copy.onboarding.empty.sites.body}
              primary={
                canEdit
                  ? {
                      label: copy.onboarding.empty.sites.primary,
                      icon: 'pin',
                      onClick: () => openEditor(null),
                    }
                  : undefined
              }
              secondary={
                canEdit
                  ? {
                      label: copy.onboarding.empty.sites.secondary,
                      icon: 'image',
                      href: `/p/${encodeURIComponent(slug)}/sitios/scouting`,
                    }
                  : undefined
              }
            />
          ) : visible.length === 0 ? (
            <p className="text-fg-muted text-sm">{t.emptyFilter}</p>
          ) : (
            <ul
              ref={listRef}
              aria-label={t.listLabel}
              className="min-h-0 flex-1 space-y-2 overflow-y-auto pr-1"
            >
              {visible.map((location) => {
                const located = hasCoords(location);
                const isSelected = location.id === selectedId;
                const isHovered = location.id === hoveredId;
                const isHighlighted = highlighted.has(location.id);
                return (
                  <li
                    key={location.id}
                    data-site-id={location.id}
                    onMouseEnter={() => setHoveredId(location.id)}
                    onMouseLeave={() => setHoveredId((id) => (id === location.id ? null : id))}
                    className={cn(
                      'rounded-lg border border-l-4 p-3 transition-colors',
                      isSelected
                        ? 'border-accent bg-accent-soft'
                        : isHovered
                          ? 'border-control-border bg-surface-2'
                          : 'border-border bg-surface',
                      // Last: a later `border-<colour>` would otherwise merge this edge away.
                      EDGE[location.reality],
                    )}
                  >
                    <button
                      type="button"
                      aria-pressed={isSelected}
                      onClick={() => select(location)}
                      onFocus={() => setHoveredId(location.id)}
                      onBlur={() => setHoveredId((id) => (id === location.id ? null : id))}
                      className="flex w-full items-start justify-between gap-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-accent rounded-sm"
                    >
                      <span className="text-sm font-medium">{location.name}</span>
                      <span className="label-mono shrink-0 text-[0.625rem]">
                        {shotsLabel(location.shots.length)}
                      </span>
                    </button>
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      <RealityBadge
                        status={location.reality}
                        label={copy.enums.reality[location.reality]}
                      />
                      {isHighlighted ? (
                        <span className="text-accent inline-flex items-center gap-1 font-mono text-[0.625rem] tracking-[1.5px] uppercase">
                          <Star className="size-3" aria-hidden="true" />
                          {t.highlightedLabel}
                        </span>
                      ) : null}
                      {located ? (
                        <span className="data-mono text-fg-muted text-[0.6875rem]">
                          {formatCoords(location.lat, location.lon)}
                        </span>
                      ) : (
                        <span className="text-warn inline-flex items-center gap-1.5 font-mono text-[0.625rem] tracking-[1.5px] uppercase">
                          <MapPinOff className="size-3.5" aria-hidden="true" />
                          {copy.sitesMap.filterNoCoords}
                        </span>
                      )}
                      {manualIds.has(location.id) ? (
                        <span className="label-mono text-[0.625rem]">{t.manualMark}</span>
                      ) : null}
                    </div>
                    <div className="mt-2 flex flex-wrap items-center gap-3">
                      {!located && canEdit ? (
                        <Button size="sm" variant="outline" onClick={() => openEditor(location)}>
                          {t.resolve}
                        </Button>
                      ) : null}
                      <a
                        className="text-accent inline-flex items-center text-[0.8125rem] hover:underline pointer-coarse:min-w-11"
                        href={`/p/${encodeURIComponent(slug)}/sitios/${encodeURIComponent(location.slug)}`}
                      >
                        {t.openSheet}
                      </a>
                      {canEdit && located ? (
                        <button
                          type="button"
                          onClick={() => openEditor(location)}
                          className="text-accent rounded-sm text-[0.8125rem] outline-none hover:underline focus-visible:ring-2 focus-visible:ring-accent pointer-coarse:min-w-11"
                        >
                          {copy.sitesEdit.list.edit}
                        </button>
                      ) : null}
                      {!located && location.map_query ? (
                        <a
                          className="text-accent inline-flex items-center gap-1 text-[0.8125rem] hover:underline"
                          href={`https://www.openstreetmap.org/search?query=${encodeURIComponent(location.map_query)}`}
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          <Search className="size-3.5" aria-hidden="true" />
                          {copy.sites.openMap}
                        </a>
                      ) : null}
                    </div>
                    {!located && !canEdit ? (
                      <p className="text-fg-muted mt-2 text-xs">{t.readOnlyHint}</p>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          )}
        </aside>
      </div>

      <SiteFormDialog
        open={editor !== null && !editor.picking && !editingLocation}
        location={null}
        draft={editor?.draft ?? emptyDraft()}
        onDraftChange={(draft) => setEditor((cur) => (cur ? { ...cur, draft } : cur))}
        saving={editor?.saving ?? false}
        error={editor?.error ?? null}
        onSubmit={() => void submit()}
        onClose={closeEditor}
        onPickOnMap={mapFailed ? undefined : () => beginPick()}
        locale={locale}
        cloud={cloud}
        near={centroidOf(locations)}
        sites={locations}
        copy={copy}
      />
      {editingLocation ? (
        <SiteAutosaveDialog
          key={editingLocation.id}
          slug={slug}
          location={editingLocation}
          hidden={editor?.picking ?? false}
          picked={editor?.picked ?? null}
          onPickOnMap={mapFailed ? undefined : beginPick}
          onSaved={(saved) => show(saved, editingLocation)}
          onClose={closeEditor}
          locale={locale}
          cloud={cloud}
          near={centroidOf(locations)}
          sites={locations}
          copy={copy}
        />
      ) : null}
    </div>
  );
}
