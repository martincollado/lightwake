// SPDX-License-Identifier: AGPL-3.0-or-later
// Status and paper badges of the gear screens: icon + label + colour, never colour alone
// (DESIGN.md §6). Rendered statically from Astro pages and inside islands alike.
import {
  Aperture,
  Archive,
  BatteryFull,
  CalendarX,
  Camera,
  CircleAlert,
  CircleCheck,
  CircleX,
  Filter,
  Lightbulb,
  type LucideIcon,
  MemoryStick,
  Mic,
  Orbit,
  Package,
  Plane,
  Podcast,
  Triangle,
  Wrench,
} from 'lucide-react';
import {
  DOC_STATE_TONE,
  type DocState,
  type GearCategory,
  type GearStatus,
  STATUS_TONE,
} from '../../lib/gear.ts';
import { cn } from '../../lib/utils.ts';

export const CATEGORY_ICONS: Record<GearCategory, LucideIcon> = {
  camera: Camera,
  lens: Aperture,
  drone: Plane,
  battery: BatteryFull,
  card: MemoryStick,
  microphone: Mic,
  recorder: Podcast,
  tripod: Triangle,
  gimbal: Orbit,
  light: Lightbulb,
  filter: Filter,
  accessory: Package,
};

const STATUS_ICONS: Record<GearStatus, LucideIcon> = {
  ready: CircleCheck,
  needs_attention: CircleAlert,
  in_repair: Wrench,
  lost: CircleX,
  retired: Archive,
};

const DOC_STATE_ICONS: Record<DocState, LucideIcon> = {
  valid: CircleCheck,
  expiring: CircleAlert,
  expired: CircleX,
  undated: CalendarX,
};

const PILL =
  'inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-0.5 label-mono';

export function CategoryIcon({
  category,
  className,
}: {
  category: GearCategory;
  className?: string;
}) {
  const Icon = CATEGORY_ICONS[category] ?? Package;
  return <Icon className={cn('size-4 shrink-0', className)} aria-hidden="true" />;
}

export function StatusBadge({
  status,
  label,
  className,
}: {
  status: GearStatus;
  /** Translated label; the caller owns the catalogue. */
  label: string;
  className?: string;
}) {
  const Icon = STATUS_ICONS[status] ?? CircleAlert;
  return (
    <span className={cn(PILL, STATUS_TONE[status] ?? 'border-control-border', className)}>
      <Icon className="size-3.5" aria-hidden="true" />
      {label}
    </span>
  );
}

export function DocStateBadge({
  state,
  label,
  className,
}: {
  state: DocState;
  label: string;
  className?: string;
}) {
  const Icon = DOC_STATE_ICONS[state] ?? CircleAlert;
  return (
    <span className={cn(PILL, DOC_STATE_TONE[state] ?? 'border-control-border', className)}>
      <Icon className="size-3.5" aria-hidden="true" />
      {label}
    </span>
  );
}
