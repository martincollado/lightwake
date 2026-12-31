// SPDX-License-Identifier: AGPL-3.0-or-later
// What can be done to the chosen shots, pinned to the bottom (a bottom sheet on a phone). Each
// button opens its choices inside the bar; choosing applies at once. It only asks: the table
// writes and offers the undo.
import { Camera, CircleCheck, Ellipsis, MapPin, Package, Stamp, X } from 'lucide-react';
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { browserApi } from '../../lib/api.ts';
import type { GearItem, GearKit } from '../../lib/gear.ts';
import { type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { newPlaceBody, type PlaceOption, pickBody, pickerList } from '../../lib/places.ts';
import type {
  Permit,
  Place,
  RealityStatus,
  ShootStatus,
  ShotPlaceBody,
  SiteLocation,
} from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import PlaceCombobox from '../places/PlaceCombobox.tsx';
import { RealityBadge } from '../RealityBadge.tsx';
import { Button } from '../ui/button.tsx';
import { Input } from '../ui/input.tsx';

export type BulkBarCopy = Pick<Messages, 'bulk' | 'shotSites' | 'sitesEdit' | 'enums'>;

export type BulkRequest =
  | { kind: 'site'; site: ShotPlaceBody }
  | { kind: 'reality'; status: RealityStatus }
  | { kind: 'permit'; entity: string }
  | { kind: 'shoot'; status: ShootStatus }
  | { kind: 'gear'; itemIds: string[] };

type Panel = 'site' | 'reality' | 'gear' | 'permit' | 'shoot' | 'more';

interface Props {
  slug: string;
  count: number;
  permits: Permit[];
  busy: boolean;
  /** What the last action has to say: saving, nothing to change or why it failed. */
  notice: { tone: 'ok' | 'error'; text: string } | null;
  onApply: (request: BulkRequest) => void;
  onClear: () => void;
  onHeight: (height: number) => void;
  /** The list the bar belongs to: on a wide screen it stays within it, clear of the sidebar. */
  within: React.RefObject<HTMLElement | null>;
  locale: Locale;
  copy: BulkBarCopy;
}

const rowButton =
  'flex min-h-11 w-full items-center gap-3 rounded-md px-3 py-2 text-left text-sm hover:bg-surface-2 disabled:opacity-50';

/** Left and right edges of the list on a wide screen; on a phone the bar takes the whole width. */
function useEdges(within: Props['within']) {
  const [edges, setEdges] = useState<{ left: number; right: number } | undefined>();
  useLayoutEffect(() => {
    const element = within.current;
    if (!element) return;
    const measure = () => {
      const box = element.getBoundingClientRect();
      const wide = window.matchMedia('(min-width: 640px)').matches;
      setEdges(
        wide
          ? { left: box.left, right: document.documentElement.clientWidth - box.right }
          : undefined,
      );
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    window.addEventListener('resize', measure);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', measure);
    };
  }, [within]);
  return edges;
}

function useLoaded<T>(load: () => Promise<T>) {
  const [data, setData] = useState<T | null>(null);
  const [failed, setFailed] = useState(false);
  const run = useCallback(async () => {
    setFailed(false);
    try {
      setData(await load());
    } catch {
      setFailed(true);
    }
  }, [load]);
  useEffect(() => {
    void run();
  }, [run]);
  return { data, failed, retry: run };
}

function Waiting({
  failed,
  retry,
  copy,
}: {
  failed: boolean;
  retry: () => void;
  copy: BulkBarCopy['bulk']['bar'];
}) {
  if (!failed) {
    return (
      <p role="status" className="p-2 text-sm text-fg-muted">
        {copy.loading}
      </p>
    );
  }
  return (
    <div className="flex flex-wrap items-center gap-3 p-2">
      <p role="alert" className="text-sm text-warn">
        {copy.loadFailed}
      </p>
      <Button type="button" variant="outline" className="min-h-11" onClick={retry}>
        {copy.retry}
      </Button>
    </div>
  );
}

const PRIMARY = 'primary' as const;

function SitePanel({ slug, count, busy, onApply, locale, copy }: Props) {
  const load = useCallback(async () => {
    const api = browserApi();
    const [locations, places] = await Promise.all([api.locations(slug), api.places()]);
    return { locations, places } as { locations: SiteLocation[]; places: Place[] };
  }, [slug]);
  const { data, failed, retry } = useLoaded(load);
  const t = copy.bulk.bar;
  if (!data) return <Waiting failed={failed} retry={retry} copy={t} />;
  const apply = (site: ShotPlaceBody) => onApply({ kind: 'site', site });
  return (
    <div className="@container">
      <PlaceCombobox
        inline
        autoFocus
        label={copy.shotSites.search}
        role={PRIMARY}
        shots={count}
        listFor={(query) =>
          pickerList(
            data.places,
            data.locations,
            { primary: null, alternatives: [] },
            'primary',
            query,
          )
        }
        busy={busy}
        placesFailed={false}
        onRetry={retry}
        onPick={(option: PlaceOption) => apply(pickBody('primary', option))}
        onAdd={(name, setting) => apply(newPlaceBody('primary', name, setting))}
        locale={locale}
        copy={{ shotSites: copy.shotSites, settings: copy.sitesEdit.fields }}
      />
      <p className="px-1 pt-2 text-xs text-fg-muted">{plural(locale, t.siteHint, count)}</p>
    </div>
  );
}

function GearPanel({ busy, onApply, locale, copy }: Props) {
  const load = useCallback(async () => {
    const api = browserApi();
    const [items, kits] = await Promise.all([api.gearItems(), api.gearKits()]);
    return { items, kits } as { items: GearItem[]; kits: GearKit[] };
  }, []);
  const { data, failed, retry } = useLoaded(load);
  const [query, setQuery] = useState('');
  const [picked, setPicked] = useState<string[]>([]);
  const t = copy.bulk.bar;
  if (!data) return <Waiting failed={failed} retry={retry} copy={t} />;
  const wanted = query.trim().toLowerCase();
  const items = data.items.filter((i) =>
    `${i.name} ${i.brand ?? ''} ${i.model ?? ''}`.toLowerCase().includes(wanted),
  );
  const toggle = (id: string) =>
    setPicked((now) => (now.includes(id) ? now.filter((x) => x !== id) : [...now, id]));
  return (
    <div className="flex flex-col gap-2">
      <Input
        autoFocus
        type="search"
        className="min-h-11 text-base sm:text-sm"
        aria-label={t.gearSearch}
        placeholder={t.gearSearch}
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      {data.kits.length > 0 ? (
        <fieldset className="flex flex-wrap items-center gap-2">
          <legend className="sr-only">{t.gearKits}</legend>
          {data.kits.map((kit) => (
            <Button
              key={kit.id}
              type="button"
              variant="outline"
              className="min-h-11"
              onClick={() =>
                setPicked((now) => [...new Set([...now, ...kit.items.map((i) => i.id)])])
              }
            >
              <Package aria-hidden="true" />
              {kit.name}
            </Button>
          ))}
        </fieldset>
      ) : null}
      <ul className="max-h-[min(16rem,35dvh)] overflow-y-auto">
        {items.map((item) => (
          <li key={item.id}>
            <label className={cn(rowButton, 'cursor-pointer')}>
              <input
                type="checkbox"
                className="size-4 shrink-0 accent-[var(--accent)]"
                checked={picked.includes(item.id)}
                onChange={() => toggle(item.id)}
              />
              <span className="min-w-0 break-words">{item.name}</span>
            </label>
          </li>
        ))}
      </ul>
      {items.length === 0 ? (
        <p className="px-1 text-sm text-fg-muted">
          {t.gearEmpty}{' '}
          <a className="text-accent underline" href="/material">
            {t.openGear}
          </a>
        </p>
      ) : null}
      <Button
        type="button"
        className="min-h-11"
        disabled={busy || picked.length === 0}
        onClick={() => onApply({ kind: 'gear', itemIds: picked })}
      >
        {plural(locale, t.gearAdd, picked.length)}
      </Button>
    </div>
  );
}

export default function BulkBar(props: Props) {
  const { slug, count, permits, busy, notice, onApply, onClear, onHeight, locale, copy } = props;
  const t = copy.bulk.bar;
  const [panel, setPanel] = useState<Panel | null>(null);
  const root = useRef<HTMLElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const panelId = useId();
  const edges = useEdges(props.within);

  useLayoutEffect(() => {
    const element = root.current;
    if (!element) return;
    const report = () => onHeight(element.offsetHeight);
    report();
    const observer = new ResizeObserver(report);
    observer.observe(element);
    return () => {
      observer.disconnect();
      onHeight(0);
    };
  }, [onHeight]);

  // The first choice takes the focus, so the keyboard is where the question is.
  useLayoutEffect(() => {
    if (!panel || panel === 'site' || panel === 'gear') return;
    root.current?.querySelector<HTMLElement>(`[data-panel] button, [data-panel] a`)?.focus();
  }, [panel]);

  const close = () => {
    setPanel(null);
    opener.current?.focus();
  };

  // A choice applies at once and folds the bar back; the focus returns once it can.
  const refocus = useRef(false);
  const choose = (request: BulkRequest) => {
    refocus.current = true;
    setPanel(null);
    onApply(request);
  };
  useEffect(() => {
    if (busy || !refocus.current) return;
    refocus.current = false;
    opener.current?.focus();
  }, [busy]);

  const trigger = (name: Panel, label: string, icon: React.ReactNode, className?: string) => (
    <Button
      type="button"
      variant={panel === name || (name === 'site' && !panel) ? 'default' : 'outline'}
      className={cn('min-h-11 min-w-0 flex-auto px-2 @2xl:flex-none @2xl:px-4', className)}
      aria-expanded={panel === name}
      aria-controls={panel === name ? panelId : undefined}
      disabled={busy}
      onClick={(event) => {
        opener.current = event.currentTarget;
        setPanel(panel === name ? null : name);
      }}
    >
      {icon}
      {label}
    </Button>
  );

  // A choice inside «More» replaces the panel; the focus goes back to «More» on close.
  const option = (name: Panel, label: string, icon: React.ReactNode, className?: string) => (
    <button type="button" className={cn(rowButton, className)} onClick={() => setPanel(name)}>
      {icon}
      {label}
    </button>
  );

  return createPortal(
    <section
      ref={root}
      aria-label={t.label}
      aria-busy={busy}
      style={edges}
      onKeyDown={(event) => {
        if (event.key !== 'Escape' || event.defaultPrevented) return;
        event.preventDefault();
        if (panel) close();
        else onClear();
      }}
      className="@container fixed inset-x-0 bottom-0 z-30 mx-auto flex max-h-[85dvh] flex-col border-t border-control-border bg-surface pb-[env(safe-area-inset-bottom)] shadow-[0_-10px_40px_rgb(0_0_0/0.35)] sm:bottom-3 sm:max-w-[52rem] sm:rounded-lg sm:border"
    >
      {panel ? (
        <div id={panelId} data-panel className="min-h-0 overflow-y-auto border-b border-border p-3">
          {panel === 'site' ? <SitePanel {...props} onApply={choose} /> : null}
          {panel === 'gear' ? <GearPanel {...props} onApply={choose} /> : null}
          {panel === 'reality' ? (
            <>
              <ul>
                {(Object.keys(copy.enums.reality) as RealityStatus[]).map((status) => (
                  <li key={status}>
                    <button
                      type="button"
                      className={rowButton}
                      disabled={busy}
                      onClick={() => choose({ kind: 'reality', status })}
                    >
                      <RealityBadge status={status} label={copy.enums.reality[status]} />
                    </button>
                  </li>
                ))}
              </ul>
              <p className="px-3 pt-1 text-xs text-fg-muted">{t.realityHint}</p>
            </>
          ) : null}
          {panel === 'permit' ? (
            permits.length > 0 ? (
              <>
                <ul>
                  {permits.map((permit) => (
                    <li key={permit.entity}>
                      <button
                        type="button"
                        className={rowButton}
                        disabled={busy}
                        onClick={() => choose({ kind: 'permit', entity: permit.entity })}
                      >
                        <Stamp className="size-4 shrink-0 text-fg-muted" aria-hidden="true" />
                        <span className="min-w-0 break-words">{permit.entity}</span>
                      </button>
                    </li>
                  ))}
                </ul>
                <p className="px-3 pt-1 text-xs text-fg-muted">{t.permitHint}</p>
              </>
            ) : (
              <p className="px-1 text-sm text-fg-muted">
                {t.noPermits}{' '}
                <a
                  className="text-accent underline"
                  href={`/p/${encodeURIComponent(slug)}/permisos`}
                >
                  {t.openPermits}
                </a>
              </p>
            )
          ) : null}
          {panel === 'shoot' ? (
            <ul>
              {(Object.keys(copy.enums.shootStatus) as ShootStatus[]).map((status) => (
                <li key={status}>
                  <button
                    type="button"
                    className={rowButton}
                    disabled={busy}
                    onClick={() => choose({ kind: 'shoot', status })}
                  >
                    {copy.enums.shootStatus[status]}
                  </button>
                </li>
              ))}
            </ul>
          ) : null}
          {panel === 'more' ? (
            <ul>
              <li className="@2xl:hidden">
                {option('gear', t.gear, <Package className="size-4" aria-hidden="true" />)}
              </li>
              <li className="@2xl:hidden">
                {option('permit', t.permit, <Stamp className="size-4" aria-hidden="true" />)}
              </li>
              <li>{option('shoot', t.shoot, <Camera className="size-4" aria-hidden="true" />)}</li>
            </ul>
          ) : null}
        </div>
      ) : null}
      {notice ? (
        <p
          role={notice.tone === 'error' ? 'alert' : 'status'}
          className={cn('px-3 pt-3 text-sm', notice.tone === 'error' && 'text-destructive')}
        >
          {notice.text}
        </p>
      ) : null}
      <div className="flex flex-col gap-2 p-3 @2xl:flex-row @2xl:items-center">
        <div className="flex items-center justify-between gap-2 @2xl:mr-auto">
          <p role="status" className="text-sm font-semibold">
            {plural(locale, t.selected, count)}
          </p>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="size-11 @2xl:hidden"
            aria-label={t.clear}
            onClick={onClear}
          >
            <X aria-hidden="true" />
          </Button>
        </div>
        <div className="flex gap-2">
          {trigger('site', t.site, <MapPin aria-hidden="true" />)}
          {trigger('reality', t.reality, <CircleCheck aria-hidden="true" />)}
          {trigger('gear', t.gear, <Package aria-hidden="true" />, 'hidden @2xl:inline-flex')}
          {trigger('permit', t.permit, <Stamp aria-hidden="true" />, 'hidden @2xl:inline-flex')}
          {trigger('more', t.more, <Ellipsis aria-hidden="true" />)}
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="hidden size-11 @2xl:inline-flex"
            aria-label={t.clear}
            onClick={onClear}
          >
            <X aria-hidden="true" />
          </Button>
        </div>
      </div>
    </section>,
    document.body,
  );
}
