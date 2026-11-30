// SPDX-License-Identifier: AGPL-3.0-or-later
// The project block at the top of both sidebars, as a dropdown: the visible projects (title, kind)
// and "All projects". Each entry is a plain link whose href the server computed (same section in the
// other project when it exists, else its canvas), so it works without extra state and with the
// keyboard (Radix menu: arrows, Home/End, typeahead, Esc returns focus to the trigger). Folded rails
// show an initial in a square; the fold is read from CSS (`group-data-[collapsible=icon]` in the
// docked sidebar, `html[data-board-sidebar=collapsed]` in the board sidebar), so the same markup
// serves both.
import { Check, ChevronsUpDown, Clapperboard } from 'lucide-react';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '../ui/dropdown-menu.tsx';

export interface SwitcherProject {
  slug: string;
  title: string;
  meta: string;
  href: string;
}
export interface ProjectSwitcherCopy {
  allProjects: string;
  switchProject: string;
}
interface Props {
  current: { slug: string; title: string; meta: string };
  items: SwitcherProject[];
  allHref: string;
  copy: ProjectSwitcherCopy;
  /** Opens to the side of the rail (desktop) or below the block (phone sheet). */
  side?: 'right' | 'bottom';
}

const initial = (title: string) => (title.trim().charAt(0) || '?').toUpperCase();

const FOLDED_HIDE =
  "group-data-[collapsible=icon]:hidden [html[data-board-sidebar='collapsed']_&]:hidden";
const FOLDED_SHOW =
  "hidden group-data-[collapsible=icon]:flex [html[data-board-sidebar='collapsed']_&]:flex";

export default function ProjectSwitcher({ current, items, allHref, copy, side = 'right' }: Props) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label={`${copy.switchProject}: ${current.title}`}
          title={`${copy.switchProject}: ${current.title}`}
          className="bg-surface-2 hover:bg-surface-2/70 focus-visible:ring-accent data-[state=open]:ring-border flex w-full min-w-0 items-center gap-2 rounded-md px-3 py-2 text-left outline-hidden focus-visible:ring-2 data-[state=open]:ring-1 group-data-[collapsible=icon]:justify-center group-data-[collapsible=icon]:px-0 [html[data-board-sidebar='collapsed']_&]:justify-center [html[data-board-sidebar='collapsed']_&]:px-0"
        >
          <span
            aria-hidden="true"
            className={`${FOLDED_SHOW} label-mono bg-surface text-fg size-8 shrink-0 items-center justify-center rounded-md text-xs font-medium`}
          >
            {initial(current.title)}
          </span>
          <span className={`${FOLDED_HIDE} grid min-w-0 flex-1`}>
            <span className="label-mono block truncate text-[0.625rem]">{current.meta}</span>
            <span className="block truncate text-sm font-medium">{current.title}</span>
          </span>
          <ChevronsUpDown
            aria-hidden="true"
            className={`${FOLDED_HIDE} text-fg-muted size-4 shrink-0`}
          />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        side={side}
        align="start"
        className="max-h-[min(24rem,var(--radix-dropdown-menu-content-available-height))] min-w-64 overflow-y-auto"
      >
        <DropdownMenuLabel>{copy.switchProject}</DropdownMenuLabel>
        {items.map((item) => {
          const isCurrent = item.slug === current.slug;
          return (
            <DropdownMenuItem
              key={item.slug}
              asChild
              className="h-auto min-h-10 justify-between gap-3 py-1.5"
            >
              <a href={item.href} aria-current={isCurrent ? 'true' : undefined}>
                <span className="grid min-w-0">
                  <span className="truncate font-medium">{item.title}</span>
                  <span className="label-mono text-fg-muted truncate text-[0.625rem]">
                    {item.meta}
                  </span>
                </span>
                {isCurrent ? <Check aria-hidden="true" className="text-accent" /> : null}
              </a>
            </DropdownMenuItem>
          );
        })}
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <a href={allHref}>
            <Clapperboard aria-hidden="true" />
            {copy.allProjects}
          </a>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
