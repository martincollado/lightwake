// SPDX-License-Identifier: AGPL-3.0-or-later
// E110c · Sala de control: Tomas, Dirección and Equipo y niveles under one header. Each sub-tab
// is its own URL (`?tab=`), so a link lands on it and only the active one mounts (the microphone
// and the calibration are not opened by the others).
import { Mic } from 'lucide-react';
import { fmt, type Locale, plural } from '../../lib/i18n/index.ts';
import type { StudioView } from '../../lib/studio-api.ts';
import { cn } from '../../lib/utils.ts';
import { Select } from '../ui/input.tsx';
import StudioControlRoom from './StudioControlRoom.tsx';
import StudioDirection from './StudioDirection.tsx';
import { type RoomTab, SpaceSwitcher, StudioHeader, studioHref } from './StudioParts.tsx';
import StudioRoomTakes from './StudioRoomTakes.tsx';
import { type StudioCopy, useSelectedCue, useStudioView } from './StudioState.ts';

const TABS: RoomTab[] = ['tomas', 'direccion', 'equipo'];
const SCREEN = { tomas: 'takes', direccion: 'direction', equipo: 'room' } as const;

export default function StudioRoom({
  slug,
  initial,
  tab,
  copy,
  locale,
  canEdit,
}: {
  slug: string;
  initial: StudioView;
  tab: RoomTab;
  copy: StudioCopy;
  locale: Locale;
  canEdit: boolean;
}) {
  const t = copy.studio;
  const s = t.spaces;
  const room = useStudioView(slug, initial, copy);
  const { flat, select } = useSelectedCue(room.view);
  const cue = flat?.cue ?? null;
  const code = cue?.code ?? null;
  const tabLabel: Record<RoomTab, string> = {
    tomas: cue ? fmt(s.sala.tabs.takesN, { n: cue.takes.length }) : s.sala.tabs.takes,
    direccion: s.sala.tabs.direction,
    equipo: s.sala.tabs.gear,
  };
  const title = cue ? plural(locale, s.roomHeading, cue.takes.length, { code: cue.code }) : s.room;
  const cabinLink = (
    <a
      href={studioHref(slug, 'reader', code)}
      className="bg-primary text-primary-fg inline-flex h-10 items-center gap-2 rounded-md px-4 text-sm font-medium hover:opacity-90"
    >
      <Mic className="size-4" aria-hidden="true" />
      {s.sala.goCabin}
    </a>
  );
  const takeSelect =
    tab === 'tomas' ? (
      <Select
        aria-label={s.sala.takeSelect}
        value={code ?? ''}
        onChange={(e) => select(e.target.value)}
        className="w-auto"
      >
        {room.view.blocks
          .flatMap((b) => b.cues)
          .map((c) => (
            <option key={c.id} value={c.code}>
              {c.code}
            </option>
          ))}
      </Select>
    ) : null;

  return (
    <div className="flex min-h-[calc(100dvh-4rem)] flex-col">
      <StudioHeader
        slug={slug}
        view={room.view}
        copy={copy}
        title={title}
        kicker={t.kicker}
        switcher={<SpaceSwitcher slug={slug} active="room" take={code} copy={copy} />}
      >
        {cabinLink}
      </StudioHeader>
      <div className="border-border flex flex-wrap items-stretch justify-between gap-x-3 border-b px-4 sm:px-6">
        <nav
          aria-label={s.sala.tabsLabel}
          className="-mx-1 flex min-w-0 items-stretch overflow-x-auto overflow-y-hidden px-1 pb-px"
        >
          {TABS.map((id) => {
            const current = id === tab;
            return (
              <a
                key={id}
                href={studioHref(slug, SCREEN[id], code)}
                aria-current={current ? 'page' : undefined}
                className={cn(
                  'focus-visible:ring-accent relative inline-flex h-11 items-center px-3 text-sm font-medium whitespace-nowrap outline-none focus-visible:ring-2 focus-visible:ring-inset',
                  current
                    ? "text-fg after:bg-accent after:absolute after:inset-x-3 after:-bottom-px after:h-0.5 after:content-['']"
                    : 'text-fg-muted hover:text-fg',
                )}
              >
                {tabLabel[id]}
              </a>
            );
          })}
        </nav>
        <div className="ml-auto flex shrink-0 items-center py-1">{takeSelect}</div>
      </div>
      {tab === 'tomas' ? (
        <StudioRoomTakes
          slug={slug}
          room={room}
          flat={flat}
          copy={copy}
          locale={locale}
          canEdit={canEdit}
        />
      ) : tab === 'direccion' ? (
        <StudioDirection
          slug={slug}
          initial={room.view}
          copy={copy}
          locale={locale}
          canEdit={canEdit}
        />
      ) : (
        <StudioControlRoom
          fps={room.view.project.fps}
          copy={copy}
          locale={locale}
          canEdit={canEdit}
        />
      )}
    </div>
  );
}
