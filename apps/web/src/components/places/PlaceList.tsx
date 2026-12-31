// SPDX-License-Identifier: AGPL-3.0-or-later
// The rows of «My sites»: stacked on a phone, in columns when the list is wide enough.
import { Ellipsis, Pencil, Trash2 } from 'lucide-react';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { placeStatus } from '../../lib/places.ts';
import type { Place } from '../../lib/types.ts';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '../ui/dropdown-menu.tsx';
import { SettingIcon } from './SettingToggle.tsx';

export interface PlaceListCopy {
  places: Messages['places'];
  settings: Messages['sitesEdit']['fields'];
}

export default function PlaceList({
  places,
  copy,
  locale,
  canEdit = true,
  onEdit,
  onDelete,
}: {
  places: readonly Place[];
  copy: PlaceListCopy;
  locale: Locale;
  canEdit?: boolean;
  onEdit: (place: Place) => void;
  onDelete: (place: Place) => void;
}) {
  const t = copy.places;
  return (
    <ul className="@container divide-y divide-border overflow-hidden rounded-lg border border-border bg-surface">
      {places.map((place) => {
        const status = t[placeStatus(place)];
        const used =
          place.project_count === 0 ? t.unused : plural(locale, t.projects, place.project_count);
        const setting = copy.settings[place.setting];
        return (
          <li key={place.id} className="flex items-center gap-3 px-3 py-3 @2xl:gap-4 @2xl:px-4">
            <span className="flex size-11 shrink-0 items-center justify-center rounded-md bg-surface-2">
              <SettingIcon setting={place.setting} className="size-5" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="font-medium break-words">{place.name}</p>
              <p className="text-xs text-fg-muted">
                {setting}
                <span className="@2xl:hidden">
                  {' · '}
                  {status}
                  {' · '}
                  {used}
                </span>
              </p>
            </div>
            <span className="hidden w-36 shrink-0 text-sm text-fg-muted @2xl:block">{status}</span>
            <span className="hidden w-36 shrink-0 text-sm text-fg-muted @2xl:block">{used}</span>
            {canEdit ? (
              <DropdownMenu>
                <DropdownMenuTrigger
                  aria-label={fmt(t.menu, { name: place.name })}
                  className="inline-flex size-11 shrink-0 items-center justify-center rounded-md outline-none hover:bg-surface-2 focus-visible:ring-2 focus-visible:ring-accent"
                >
                  <Ellipsis className="size-5" aria-hidden="true" />
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="min-w-44">
                  <DropdownMenuItem className="pointer-coarse:h-11" onSelect={() => onEdit(place)}>
                    <Pencil aria-hidden="true" />
                    {t.edit}
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    className="text-destructive pointer-coarse:h-11"
                    onSelect={() => onDelete(place)}
                  >
                    <Trash2 aria-hidden="true" />
                    {t.delete}
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}
