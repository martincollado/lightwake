// SPDX-License-Identifier: AGPL-3.0-or-later
// "Insignia estado" (DESIGN.md §6i): lowercase pill, icon + word, border and text in one state
// colour. Shared by Ajustes (keys, tides, tokens, invitations) and Referencias (sources).
import {
  CircleAlert,
  CircleCheck,
  CircleDashed,
  CircleMinus,
  CircleSlash,
  CircleX,
  Hourglass,
  Loader,
  Pause,
  PowerOff,
  Server,
  ShieldCheck,
  WifiOff,
} from 'lucide-react';
import type { ReactNode } from 'react';
import { type BadgeGlyph, type BadgeTone, badgeStyle } from '../lib/statusBadge.ts';
import { cn } from '../lib/utils.ts';

const GLYPHS: Record<BadgeGlyph, typeof CircleCheck> = {
  'circle-check': CircleCheck,
  'shield-check': ShieldCheck,
  'circle-alert': CircleAlert,
  'circle-x': CircleX,
  'circle-minus': CircleMinus,
  pause: Pause,
  loader: Loader,
  server: Server,
  'circle-dashed': CircleDashed,
  'power-off': PowerOff,
  hourglass: Hourglass,
  'wifi-off': WifiOff,
  'circle-slash': CircleSlash,
};

export function StatusBadge({
  tone,
  glyph,
  children,
  className,
}: {
  tone: BadgeTone;
  /** Overrides the tone's own glyph. */
  glyph?: BadgeGlyph;
  children: ReactNode;
  className?: string;
}) {
  const style = badgeStyle(tone);
  const Glyph = GLYPHS[glyph ?? style.glyph];
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border py-1 pr-2.5 pl-2 text-xs font-medium',
        style.classes,
        className,
      )}
    >
      <Glyph className={cn('size-3.5 shrink-0', style.spin && 'animate-spin')} aria-hidden="true" />
      {children}
    </span>
  );
}
