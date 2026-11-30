// SPDX-License-Identifier: AGPL-3.0-or-later
// E12 · Scouting from photos: drop the photos of a site, read what the files say (GPS, date,
// heading, camera), see the sun at that moment and the site the photos propose. Nothing is
// created until the user accepts: «Aceptar» and «Descartar» are the proposal routes the canvas
// and the assistant use too. A photo without GPS says so and is placed by hand.
import {
  Check,
  ImageIcon,
  ImageUp,
  MapPin,
  Moon,
  Sun,
  SunMedium,
  Sunrise,
  Sunset,
  TriangleAlert,
  X,
} from 'lucide-react';
import { type DragEvent, useRef, useState } from 'react';
import { ApiError, assetUrl, browserApi } from '../../lib/api.ts';
import { formatCoords } from '../../lib/format.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import {
  clockOf,
  compassPoint,
  formatDay,
  formatTaken,
  photoState,
  refusalKind,
  SUN_TOKEN,
  spanLabels,
} from '../../lib/scouting.ts';
import type { ScoutingPhoto, ScoutingSunKind } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import { Input, Select } from '../ui/input.tsx';

export type ScoutingCopy = Pick<Messages, 'scouting' | 'errors'>;

interface Props {
  slug: string;
  locale: Locale;
  copy: ScoutingCopy;
  initialPhotos: ScoutingPhoto[];
  places: { id: string; name: string }[];
  canEdit: boolean;
}

type Notice = { tone: 'ok' | 'error'; text: string };

const SUN_ICON: Record<ScoutingSunKind, typeof Sun> = {
  night: Moon,
  blue: Sunrise,
  golden: Sunset,
  low: SunMedium,
  day: Sun,
};

export default function ScoutingPage({
  slug,
  locale,
  copy,
  initialPhotos,
  places,
  canEdit,
}: Props) {
  const t = copy.scouting;
  const [photos, setPhotos] = useState(initialPhotos);
  const [selectedId, setSelectedId] = useState<string | null>(initialPhotos[0]?.id ?? null);
  const [busy, setBusy] = useState(false);
  const [over, setOver] = useState(false);
  const [uploading, setUploading] = useState<number | null>(null);
  const [notices, setNotices] = useState<Notice[]>([]);
  const [zone, setZone] = useState('');
  const picker = useRef<HTMLInputElement>(null);

  const index = photos.findIndex((p) => p.id === selectedId);
  const selected = index >= 0 ? photos[index] : undefined;
  const failure = (error: unknown): Notice => ({
    tone: 'error',
    text: error instanceof ApiError ? (copy.errors[error.kind] ?? t.actionFailed) : t.actionFailed,
  });

  async function reload(keep?: string) {
    const next = await browserApi().scouting(slug);
    setPhotos(next);
    if (keep && next.some((p) => p.id === keep)) setSelectedId(keep);
  }

  async function upload(list: File[]) {
    if (!canEdit || list.length === 0 || busy) return;
    setBusy(true);
    setUploading(list.length);
    setNotices([]);
    try {
      const { items } = await browserApi().uploadScouting(slug, list);
      const out: Notice[] = [];
      const stored = items.filter((i) => i.photo);
      const duplicates = items.filter((i) => i.duplicate).length;
      if (stored.length - duplicates > 0) {
        out.push({
          tone: 'ok',
          text: plural(locale, t.uploaded, stored.length - duplicates),
        });
      }
      if (duplicates > 0) out.push({ tone: 'ok', text: plural(locale, t.duplicates, duplicates) });
      for (const item of items.filter((i) => i.error)) {
        out.push({
          tone: 'error',
          text: fmt(t.refused, {
            name: item.name ?? '—',
            reason: t.refusedReason[refusalKind(item.error)],
          }),
        });
      }
      setNotices(out);
      const first = stored.find((i) => !i.duplicate)?.photo?.id;
      await reload();
      if (first) setSelectedId(first);
    } catch (error) {
      setNotices([failure(error)]);
    } finally {
      setBusy(false);
      setUploading(null);
    }
  }

  function onDrop(event: DragEvent) {
    event.preventDefault();
    setOver(false);
    void upload(Array.from(event.dataTransfer.files));
  }

  async function act(run: () => Promise<unknown>, done: string) {
    if (!selected || busy) return;
    setBusy(true);
    try {
      await run();
      await reload(selected.id);
      setNotices([{ tone: 'ok', text: done }]);
    } catch (error) {
      setNotices([failure(error)]);
    } finally {
      setBusy(false);
    }
  }

  const applyZone = async () => {
    if (!selected || !zone.trim() || busy) return;
    setBusy(true);
    try {
      await browserApi().patchScoutingPhoto(slug, selected.id, { timezone: zone.trim() });
      await reload(selected.id);
      setZone('');
      setNotices([]);
    } catch (error) {
      setNotices([
        error instanceof ApiError && error.status === 422
          ? { tone: 'error', text: t.zoneInvalid }
          : failure(error),
      ]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={`grid gap-6 ${selected ? '@3xl:grid-cols-[minmax(0,1fr)_23.75rem]' : ''}`}>
      <div className="min-w-0 space-y-4">
        <section
          aria-label={t.dropTitle}
          onDragOver={(e) => {
            if (!canEdit) return;
            e.preventDefault();
            setOver(true);
          }}
          onDragLeave={() => setOver(false)}
          onDrop={canEdit ? onDrop : undefined}
          className={`flex min-h-32 flex-col items-center justify-center gap-2 rounded-lg border border-dashed p-6 text-center ${
            over ? 'border-accent bg-accent-soft' : 'border-control-border'
          }`}
        >
          <ImageUp className="size-6 text-fg-muted" aria-hidden="true" />
          <p className="text-sm">{canEdit ? t.dropTitle : t.readOnly}</p>
          <p className="text-fg-muted text-xs">{t.dropBody}</p>
          {canEdit ? (
            <>
              <input
                ref={picker}
                type="file"
                multiple
                accept="image/jpeg,image/png,image/webp"
                className="sr-only"
                aria-label={t.pick}
                onChange={(e) => {
                  void upload(Array.from(e.target.files ?? []));
                  e.target.value = '';
                }}
              />
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={busy}
                onClick={() => picker.current?.click()}
              >
                <ImageIcon aria-hidden="true" />
                {t.pick}
              </Button>
            </>
          ) : null}
          <p aria-live="polite" className="text-fg-muted data-mono text-xs">
            {uploading !== null ? fmt(t.uploading, { n: uploading }) : null}
          </p>
        </section>

        <ul aria-live="polite" className="space-y-1">
          {notices.map((n) => (
            <li
              key={n.text}
              className={`flex items-center gap-2 text-sm ${n.tone === 'error' ? 'text-destructive' : 'text-ok'}`}
            >
              {n.tone === 'error' ? (
                <TriangleAlert className="size-4 shrink-0" aria-hidden="true" />
              ) : (
                <Check className="size-4 shrink-0" aria-hidden="true" />
              )}
              {n.text}
            </li>
          ))}
        </ul>

        {photos.length === 0 ? (
          <div className="border-border rounded-lg border p-8 text-center">
            <p className="text-sm">{t.emptyTitle}</p>
            <p className="text-fg-muted mt-1 text-sm">{t.emptyBody}</p>
          </div>
        ) : (
          <>
            <p className="label-mono">{plural(locale, t.count, photos.length)}</p>
            <ul className="grid grid-cols-2 gap-4 @2xl:grid-cols-3 @5xl:grid-cols-4">
              {photos.map((photo, i) => (
                <li key={photo.id}>
                  <PhotoCard
                    photo={photo}
                    n={i + 1}
                    selected={photo.id === selectedId}
                    onSelect={() => setSelectedId(photo.id)}
                    t={t}
                  />
                </li>
              ))}
            </ul>
          </>
        )}
      </div>

      {selected ? (
        <aside
          aria-label={fmt(t.panelTitle, { n: index + 1 })}
          className="border-border bg-surface h-fit space-y-4 rounded-lg border p-4"
        >
          <h2 className="label-mono">
            {fmt(selected.proposal?.status === 'pending' ? t.panelProposal : t.panelTitle, {
              n: index + 1,
            })}
          </h2>
          <PhotoFacts photo={selected} locale={locale} t={t} />
          <SunBlock photo={selected} locale={locale} t={t} />

          {selected.taken.needs_zone && canEdit ? (
            <div className="space-y-2">
              <p className="text-sm">{t.zoneHeading}</p>
              <div className="flex gap-2">
                <Input
                  list="scouting-zones"
                  aria-label={t.zoneLabel}
                  placeholder={t.zonePlaceholder}
                  value={zone}
                  onChange={(e) => setZone(e.target.value)}
                />
                <Button variant="outline" disabled={busy || !zone.trim()} onClick={applyZone}>
                  {t.zoneApply}
                </Button>
              </div>
              <datalist id="scouting-zones">
                {zoneNames().map((name) => (
                  <option key={name} value={name} />
                ))}
              </datalist>
            </div>
          ) : null}

          <ShotsList photo={selected} t={t} />

          {selected.proposal?.status === 'pending' && canEdit ? (
            <ProposalActions
              photo={selected}
              t={t}
              busy={busy}
              onAccept={() =>
                act(
                  () => browserApi().acceptProposal(slug, selected.proposal?.id ?? ''),
                  t.accepted,
                )
              }
              onDiscard={() =>
                act(
                  () => browserApi().discardProposal(slug, selected.proposal?.id ?? ''),
                  t.discarded,
                )
              }
            />
          ) : null}

          {canEdit ? (
            <PlaceActions
              photo={selected}
              places={places}
              t={t}
              busy={busy}
              onAttach={(id, name) =>
                act(
                  () => browserApi().patchScoutingPhoto(slug, selected.id, { location_id: id }),
                  fmt(t.attached, { name }),
                )
              }
              onDetach={() =>
                act(
                  () =>
                    browserApi().patchScoutingPhoto(slug, selected.id, { clear_location: true }),
                  t.detached,
                )
              }
            />
          ) : null}
        </aside>
      ) : null}
    </div>
  );
}

type T = Messages['scouting'];

function zoneNames(): string[] {
  const intl = Intl as typeof Intl & { supportedValuesOf?: (key: string) => string[] };
  try {
    return intl.supportedValuesOf?.('timeZone') ?? [];
  } catch {
    return [];
  }
}

function caption(photo: ScoutingPhoto, t: T): string {
  if (!photo.has_gps) return t.caption.placeByHand;
  const heading =
    photo.facts.heading !== null
      ? fmt(t.caption.heading, { deg: Math.round(photo.facts.heading) })
      : t.caption.noHeading;
  return `${t.caption.gps} · ${heading}`;
}

function stateText(photo: ScoutingPhoto, t: T): string {
  const state = photoState(photo);
  const name = photo.location?.name ?? photo.suggestion?.name ?? '';
  return fmt(t.state[state], { name });
}

function PhotoCard({
  photo,
  n,
  selected,
  onSelect,
  t,
}: {
  photo: ScoutingPhoto;
  n: number;
  selected: boolean;
  onSelect: () => void;
  t: T;
}) {
  const state = photoState(photo);
  const warn = state === 'noGps';
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      className="group block w-full space-y-2 text-left outline-none focus-visible:ring-2 focus-visible:ring-accent"
    >
      <span
        className={`bg-surface-2 block aspect-[3/2] overflow-hidden rounded-lg border-2 ${
          selected ? 'border-accent' : 'border-transparent'
        }`}
      >
        <img
          src={assetUrl(photo.id, 640)}
          alt={fmt(t.photoAlt, { n })}
          loading="lazy"
          className="size-full object-cover"
        />
      </span>
      <span className={`flex items-center gap-1.5 text-sm ${warn ? 'text-warn' : 'text-fg'}`}>
        {warn ? (
          <TriangleAlert className="size-4 shrink-0" aria-hidden="true" />
        ) : (
          <MapPin className="size-4 shrink-0 text-fg-muted" aria-hidden="true" />
        )}
        <span className="min-w-0 truncate">{stateText(photo, t)}</span>
      </span>
      <span className="label-mono block text-[0.625rem]">{caption(photo, t)}</span>
    </button>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <>
      <dt className="label-mono pt-0.5 text-[0.625rem]">{label}</dt>
      <dd className="text-sm">{children}</dd>
    </>
  );
}

function PhotoFacts({ photo, locale, t }: { photo: ScoutingPhoto; locale: Locale; t: T }) {
  const f = photo.facts;
  const when = formatTaken(locale, photo.taken.local);
  const camera = [f.model ?? f.make, f.focal_mm ? `${Math.round(f.focal_mm)} mm` : null]
    .filter(Boolean)
    .join(' · ');
  const placeName = photo.location ?? photo.suggestion;
  let timeNote: string | null = null;
  if (photo.taken.needs_zone) timeNote = t.timeNoZone;
  else if (photo.taken.timezone_source === 'location' && placeName) {
    timeNote = fmt(t.timeSource.location, { name: placeName.name });
  } else if (photo.taken.timezone_source === 'user') timeNote = t.timeSource.user;
  else if (photo.taken.offset_source) timeNote = t.timeSource[photo.taken.offset_source];
  return (
    <dl className="grid grid-cols-[5.5rem_1fr] gap-x-3 gap-y-2">
      <Fact label={t.taken}>
        {when ?? t.noTime}
        {timeNote ? <span className="text-fg-muted block text-xs">{timeNote}</span> : null}
      </Fact>
      <Fact label={t.camera}>{camera || t.noCamera}</Fact>
      <Fact label={t.heading}>
        {f.heading !== null ? (
          <>
            {Math.round(f.heading)}° ({t.compass[compassPoint(f.heading)]})
            {f.heading_ref === 'magnetic' ? (
              <span className="text-fg-muted"> · {t.headingMagnetic}</span>
            ) : null}
          </>
        ) : (
          t.noHeading
        )}
      </Fact>
      <Fact label={t.place}>
        {photo.location ? (
          fmt(t.placeAt, { name: photo.location.name, m: photo.location.distance_m ?? 0 })
        ) : photo.suggestion ? (
          fmt(t.placeAt, { name: photo.suggestion.name, m: photo.suggestion.distance_m ?? 0 })
        ) : photo.has_gps ? (
          <span className="data-mono">{formatCoords(f.lat, f.lon)}</span>
        ) : (
          t.noPlace
        )}
      </Fact>
    </dl>
  );
}

function SunBlock({ photo, locale, t }: { photo: ScoutingPhoto; locale: Locale; t: T }) {
  const sun = photo.sun;
  let sentence: string;
  if (!sun) sentence = t.sunUnknown;
  else if (sun.elevation <= 0) sentence = t.sunBelow;
  else if (sun.behind_camera === null) sentence = t.sunNoHeading;
  else sentence = sun.behind_camera ? t.sunBehind : t.sunNotBehind;

  let shoot: string | null = null;
  if (sun && photo.shoot_day && sun.behind_camera !== null) {
    const date = formatDay(locale, photo.shoot_day.date);
    shoot =
      photo.shoot_day.behind_camera.length > 0
        ? fmt(t.shootAgain, { date, spans: spanLabels(photo.shoot_day.behind_camera).join(' · ') })
        : fmt(t.shootNever, { date });
  }
  const Icon = sun ? SUN_ICON[sun.kind] : Sun;
  return (
    <div className="bg-bg space-y-1.5 rounded-md p-3">
      <p className="label-mono text-[0.625rem]">{t.sunHeading}</p>
      {sun ? (
        <p className={`flex flex-wrap items-center gap-x-1.5 text-sm ${SUN_TOKEN[sun.kind]}`}>
          <Icon className="size-4 shrink-0" aria-hidden="true" />
          <span>{t.sunKind[sun.kind]}</span>
          <span className="data-mono text-fg-muted text-xs">
            {clockOf(sun.at)} ·{' '}
            {fmt(t.sunPosition, { az: Math.round(sun.azimuth), el: Math.round(sun.elevation) })}
          </span>
        </p>
      ) : null}
      <p className="text-sm">{sentence}</p>
      {shoot ? <p className="text-sm">{shoot}</p> : null}
    </div>
  );
}

function ShotsList({ photo, t }: { photo: ScoutingPhoto; t: T }) {
  const place = photo.location ?? photo.suggestion;
  if (!place) return null;
  return (
    <div className="space-y-2">
      <h3 className="label-mono text-[0.625rem]">{t.shotsHeading}</h3>
      {place.shots.length === 0 ? (
        <p className="text-fg-muted text-sm">{t.noShots}</p>
      ) : (
        <ul className="space-y-1.5">
          {place.shots.map((shot) => (
            <li key={shot.code} className="text-sm">
              <span className="data-mono text-fg-muted">{shot.code}</span> · {shot.what}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ProposalActions({
  photo,
  t,
  busy,
  onAccept,
  onDiscard,
}: {
  photo: ScoutingPhoto;
  t: T;
  busy: boolean;
  onAccept: () => void;
  onDiscard: () => void;
}) {
  return (
    <div className="space-y-2">
      <p className="text-sm">
        {fmt(t.proposalBody, {
          name: photo.proposal?.name ?? '—',
          lat: photo.facts.lat?.toFixed(5) ?? '—',
          lon: photo.facts.lon?.toFixed(5) ?? '—',
        })}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={onAccept}>
          <Check aria-hidden="true" />
          {t.accept}
        </Button>
        <Button variant="ghost" disabled={busy} onClick={onDiscard}>
          <X aria-hidden="true" />
          {t.discard}
        </Button>
      </div>
    </div>
  );
}

function PlaceActions({
  photo,
  places,
  t,
  busy,
  onAttach,
  onDetach,
}: {
  photo: ScoutingPhoto;
  places: { id: string; name: string }[];
  t: T;
  busy: boolean;
  onAttach: (id: string, name: string) => void;
  onDetach: () => void;
}) {
  const [other, setOther] = useState(false);
  const suggestion = photo.suggestion;
  const choices = places.filter((p) => p.id !== photo.location?.id);
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        {suggestion && !photo.location ? (
          <Button disabled={busy} onClick={() => onAttach(suggestion.id, suggestion.name)}>
            <Check aria-hidden="true" />
            {fmt(t.attach, { name: suggestion.name })}
          </Button>
        ) : null}
        {photo.location ? (
          <Button variant="outline" disabled={busy} onClick={onDetach}>
            {fmt(t.detach, { name: photo.location.name })}
          </Button>
        ) : null}
        {choices.length > 0 ? (
          <Button variant="ghost" disabled={busy} onClick={() => setOther((v) => !v)}>
            {t.otherPlace}
          </Button>
        ) : null}
      </div>
      {other ? (
        <Select
          aria-label={t.otherPlaceLabel}
          defaultValue=""
          disabled={busy}
          onChange={(e) => {
            const place = choices.find((p) => p.id === e.target.value);
            if (place) {
              setOther(false);
              onAttach(place.id, place.name);
            }
          }}
        >
          <option value="" disabled>
            {t.otherPlaceLabel}
          </option>
          {choices.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </Select>
      ) : null}
      {places.length === 0 ? <p className="text-fg-muted text-xs">{t.noPlaces}</p> : null}
    </div>
  );
}
