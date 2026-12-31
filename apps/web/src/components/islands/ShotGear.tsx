// SPDX-License-Identifier: AGPL-3.0-or-later
// E64 · Gear of a shot (ADR-031 §4): the pieces a shot is rolled with, a grouped picker with kits,
// and for a drone the regime line and the conflicts at the shoot date. A kit EXPANDS when applied:
// the shot keeps its pieces, so editing the kit later does not touch it. The camera text field of
// the shot sheet stays as it was: it says the framing or the movement; this says what rolls it.
import {
  Briefcase,
  Check,
  CircleAlert,
  CircleX,
  Info,
  Package,
  PackagePlus,
  Plus,
  Search,
  X,
} from 'lucide-react';
import { Popover } from 'radix-ui';
import { useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import { conflictText } from '../../lib/dayPlan.ts';
import {
  type DroneCheck,
  type GearItem,
  type GearKit,
  maskedItem,
  pickerGroups,
  pickerKits,
  SEVERITY_TONE,
  STATUS_TONE,
  specLine,
  subcategoryLabel,
  UNAVAILABLE_STATUSES,
} from '../../lib/gear.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { CategoryIcon } from '../gear/GearBadges.tsx';
import { errorText } from '../gear/gearUi.ts';
import { Button } from '../ui/button.tsx';
import { Input } from '../ui/input.tsx';
import { SectionHeading } from '../ui/SectionHeading.tsx';

export type ShotGearCopy = Pick<Messages, 'gear' | 'common' | 'errors' | 'dayPlan' | 'enums'>;

const SEVERITY_ICON = { error: CircleX, warn: CircleAlert, note: Info } as const;

export default function ShotGear({
  slug,
  code,
  initial,
  initialDrone,
  canEdit,
  locale,
  copy,
}: {
  slug: string;
  code: string;
  /** `null` when the gear could not be read. */
  initial: GearItem[] | null;
  initialDrone: DroneCheck | null;
  canEdit: boolean;
  locale: Locale;
  copy: ShotGearCopy;
}) {
  const g = copy.gear;
  const t = g.shotGear;
  const [items, setItems] = useState<GearItem[]>(initial ?? []);
  const [drone, setDrone] = useState<DroneCheck | null>(initialDrone);
  const [open, setOpen] = useState(false);
  const [kitsOnly, setKitsOnly] = useState(false);
  const [query, setQuery] = useState('');
  const [pieces, setPieces] = useState<GearItem[] | null>(null);
  const [kits, setKits] = useState<GearKit[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(initial === null ? t.loadFailed : null);

  async function loadPicker() {
    try {
      const api = browserApi();
      const [allPieces, allKits] = await Promise.all([api.gearItems(), api.gearKits()]);
      // The picker never needs a serial number: drop it as soon as it arrives.
      setPieces(allPieces.map(maskedItem));
      setKits(allKits);
    } catch (e) {
      setError(errorText(copy.errors, e, t.loadFailed));
    }
  }

  function openPicker(onlyKits: boolean) {
    setKitsOnly(onlyKits);
    setQuery('');
    setOpen(true);
    if (pieces === null) void loadPicker();
  }

  async function settle(next: GearItem[]) {
    setItems(next);
    if (next.some((i) => i.category === 'drone')) {
      try {
        setDrone(await browserApi().droneCheck(slug, code));
      } catch {
        setDrone(null);
      }
    } else {
      setDrone(null);
    }
  }

  async function run(action: () => Promise<GearItem[]>) {
    setBusy(true);
    setError(null);
    try {
      await settle(await action());
    } catch (e) {
      setError(errorText(copy.errors, e, t.failed));
    } finally {
      setBusy(false);
    }
  }

  const ids = items.map((i) => i.id);
  const assigned = new Set(ids);
  const toggle = (piece: GearItem) =>
    run(() =>
      browserApi().setShotGear(
        slug,
        code,
        assigned.has(piece.id) ? ids.filter((x) => x !== piece.id) : [...ids, piece.id],
      ),
    );
  const remove = (piece: GearItem) =>
    run(() =>
      browserApi().setShotGear(
        slug,
        code,
        ids.filter((x) => x !== piece.id),
      ),
    );
  const applyKit = (kit: GearKit) => run(() => browserApi().addKitToShot(slug, code, kit.id));

  const groups = pieces ? pickerGroups(pieces, query) : [];
  const shownKits = kits ? pickerKits(kits, query) : [];
  const conflictCopy = {
    kinds: copy.dayPlan.conflict,
    window: copy.dayPlan.window,
    status: { ...copy.enums.permitStatus, ...g.status },
    locale,
  };

  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Anchor asChild>
        <section
          aria-label={plural(locale, t.title, items.length)}
          className={cn(
            'rounded-lg border bg-surface p-4',
            open ? 'border-accent' : 'border-border',
          )}
        >
          <div className="flex items-center justify-between gap-3">
            <SectionHeading icon={Package}>{plural(locale, t.title, items.length)}</SectionHeading>
            {canEdit ? (
              <Button variant="link" size="sm" className="-mr-2" onClick={() => openPicker(true)}>
                <PackagePlus aria-hidden="true" />
                {t.applyKit}
              </Button>
            ) : null}
          </div>

          {items.length === 0 ? (
            <p className="mt-3 text-sm text-fg-muted">{t.empty}</p>
          ) : (
            <ul className="mt-3 flex flex-col gap-0.5">
              {items.map((piece) => {
                const unavailable = UNAVAILABLE_STATUSES.includes(piece.status);
                const line = specLine(piece, g.inventory);
                return (
                  <li key={piece.id} className="flex items-center gap-3 py-1.5">
                    <CategoryIcon category={piece.category} className="text-fg-muted" />
                    <a
                      href={`/material/${encodeURIComponent(piece.id)}`}
                      className="min-w-0 flex-1 text-sm [overflow-wrap:anywhere] hover:underline"
                      title={fmt(t.openPiece, { name: piece.name })}
                    >
                      {piece.name}
                    </a>
                    {unavailable ? (
                      <span
                        className={cn(
                          'shrink-0 label-mono',
                          STATUS_TONE[piece.status].split(' ')[1],
                        )}
                      >
                        {g.status[piece.status]}
                      </span>
                    ) : (
                      <span className="data-mono shrink-0 text-xs text-fg-muted">
                        {line.text || g.inventory.noValue}
                      </span>
                    )}
                    {canEdit ? (
                      <Button
                        variant="ghost"
                        size="icon"
                        className="size-7"
                        disabled={busy}
                        aria-label={fmt(t.remove, { name: piece.name })}
                        onClick={() => remove(piece)}
                      >
                        <X aria-hidden="true" />
                      </Button>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          )}

          {canEdit ? (
            <Button
              variant="secondary"
              className="mt-4"
              disabled={busy}
              onClick={() => openPicker(false)}
            >
              <Plus aria-hidden="true" />
              {t.add}
            </Button>
          ) : null}

          {error ? (
            <p role="alert" className="mt-3 text-sm text-destructive">
              {error}
            </p>
          ) : null}

          {drone && drone.drones.length > 0 ? (
            <div className="mt-4 flex flex-col gap-3 border-t border-border pt-4">
              <h3 className="label-mono">{t.droneTitle}</h3>
              {drone.drones.map(({ item, profile }) => {
                const regime =
                  profile === null
                    ? t.droneRegimeUnknown
                    : profile.outside_open
                      ? t.droneRegimeOutside
                      : subcategoryLabel(profile, g.regime.or);
                return (
                  <div key={item.id} className="text-sm">
                    <p>
                      {fmt(t.droneRegime, { name: item.name, regime })}
                      {profile?.requirements?.length ? (
                        <span className="mt-0.5 block text-xs text-fg-muted">
                          {fmt(t.droneRequires, {
                            list: profile.requirements
                              .map(
                                (key) =>
                                  g.regime.reqShort[key as keyof typeof g.regime.reqShort] ?? key,
                              )
                              .join(' · '),
                          })}
                        </span>
                      ) : null}
                    </p>
                  </div>
                );
              })}
              {drone.conflicts.length > 0 ? (
                <ul className="flex flex-col gap-2" aria-label={t.conflictsTitle}>
                  {drone.conflicts.map((conflict) => {
                    const Icon = SEVERITY_ICON[conflict.severity];
                    return (
                      <li key={conflict.id} className="flex items-start gap-2 text-xs">
                        <Icon
                          className={cn(
                            'mt-0.5 size-3.5 shrink-0',
                            SEVERITY_TONE[conflict.severity],
                          )}
                          aria-hidden="true"
                        />
                        <span>{conflictText(conflictCopy, conflict)}</span>
                      </li>
                    );
                  })}
                </ul>
              ) : null}
              <p className="flex items-start gap-2 text-xs text-fg-muted">
                <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                <span>
                  {t.droneDisclaimer}{' '}
                  <a href="/material/papeles" className="underline hover:text-fg">
                    {t.openPapers}
                  </a>
                </span>
              </p>
            </div>
          ) : null}
        </section>
      </Popover.Anchor>

      <Popover.Portal>
        <Popover.Content
          align="start"
          sideOffset={6}
          collisionPadding={12}
          className="z-50 w-[min(26rem,calc(100vw-2rem))] rounded-lg border border-control-border bg-surface shadow-[0_20px_60px_rgb(0_0_0/0.5)]"
        >
          <div className="relative border-b border-border">
            <Search
              className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-fg-muted"
              aria-hidden="true"
            />
            <label className="sr-only" htmlFor="shot-gear-q">
              {t.searchLabel}
            </label>
            <Input
              id="shot-gear-q"
              autoComplete="off"
              className="h-11 rounded-none border-0 pl-9 focus-visible:ring-0"
              placeholder={t.searchPlaceholder}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <div className="max-h-80 overflow-y-auto py-1">
            {pieces === null && kits === null && !error ? (
              <p className="px-4 py-3 text-sm text-fg-muted">{copy.common.loading}</p>
            ) : (
              <>
                {kitsOnly
                  ? null
                  : groups.map(({ category, items: own }) => (
                      <div key={category}>
                        <p className="label-mono px-4 pt-3 pb-1">{g.categoryPlural[category]}</p>
                        <ul>
                          {own.map((piece) => {
                            const picked = assigned.has(piece.id);
                            const unavailable = UNAVAILABLE_STATUSES.includes(piece.status);
                            const line = specLine(piece, g.inventory);
                            return (
                              <li key={piece.id}>
                                <button
                                  type="button"
                                  aria-pressed={picked}
                                  disabled={busy}
                                  onClick={() => toggle(piece)}
                                  className={cn(
                                    'flex w-full items-center gap-3 px-4 py-2 text-left text-sm hover:bg-accent-soft',
                                    picked && 'bg-surface-2',
                                  )}
                                >
                                  {picked ? (
                                    <Check
                                      className="size-4 shrink-0 text-accent"
                                      aria-hidden="true"
                                    />
                                  ) : (
                                    <CategoryIcon
                                      category={piece.category}
                                      className="text-fg-muted"
                                    />
                                  )}
                                  <span className="min-w-0 flex-1 truncate">{piece.name}</span>
                                  {unavailable ? (
                                    <span
                                      className={cn(
                                        'shrink-0 label-mono',
                                        STATUS_TONE[piece.status].split(' ')[1],
                                      )}
                                    >
                                      {g.status[piece.status]}
                                    </span>
                                  ) : (
                                    <span className="data-mono shrink-0 text-xs text-fg-muted">
                                      {line.text}
                                    </span>
                                  )}
                                </button>
                              </li>
                            );
                          })}
                        </ul>
                      </div>
                    ))}
                {shownKits.length > 0 ? (
                  <div>
                    <p className="label-mono px-4 pt-3 pb-1">{t.kits}</p>
                    <ul>
                      {shownKits.map((kit) => (
                        <li key={kit.id}>
                          <button
                            type="button"
                            disabled={busy || kit.items.length === 0}
                            onClick={() => applyKit(kit)}
                            className="flex w-full items-center gap-3 px-4 py-2 text-left text-sm hover:bg-accent-soft"
                          >
                            <Briefcase
                              className="size-4 shrink-0 text-fg-muted"
                              aria-hidden="true"
                            />
                            <span className="min-w-0 flex-1 truncate">{kit.name}</span>
                            <span className="data-mono shrink-0 text-xs text-fg-muted">
                              {plural(locale, t.kitAdds, kit.items.length)}
                            </span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                {(kitsOnly
                  ? shownKits.length === 0
                  : groups.length === 0 && shownKits.length === 0) &&
                (pieces !== null || kits !== null) ? (
                  <p className="px-4 py-3 text-sm text-fg-muted">{t.noMatch}</p>
                ) : null}
              </>
            )}
          </div>
          <p className="border-t border-border px-4 py-3 text-xs text-fg-muted">{t.kitNote}</p>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
