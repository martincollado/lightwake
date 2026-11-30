// SPDX-License-Identifier: AGPL-3.0-or-later
// E93d · An empty page says what it is for and offers the next step: an icon in a circle, a title,
// two lines, a primary action and an outline one. Never «no data». The actions are plain data
// (a link, or «open the assistant») so an Astro page can pass them to this island.
import {
  AudioLines,
  Clapperboard,
  FileText,
  ImagePlus,
  MapPin,
  Music,
  Plus,
  Sparkles,
} from 'lucide-react';
import { cn } from '../../lib/utils.ts';
import { assistant } from '../assistant/assistantStore.ts';
import { Button } from './button.tsx';

export type EmptyIcon = 'shots' | 'sites' | 'sound';
export type ActionIcon = 'sparkles' | 'plus' | 'pin' | 'image' | 'text' | 'music';

export interface EmptyAction {
  label: string;
  icon?: ActionIcon;
  href?: string;
  /** Opens the assistant panel instead of navigating. */
  assistant?: boolean;
  /** Only for islands that render this component themselves. */
  onClick?: () => void;
}

const ICONS = { shots: Clapperboard, sites: MapPin, sound: AudioLines };
const ACTION_ICONS = {
  sparkles: Sparkles,
  plus: Plus,
  pin: MapPin,
  image: ImagePlus,
  text: FileText,
  music: Music,
};

function Action({ action, primary }: { action: EmptyAction; primary: boolean }) {
  const Icon = action.icon ? ACTION_ICONS[action.icon] : null;
  const content = (
    <>
      {Icon && <Icon aria-hidden="true" />}
      {action.label}
    </>
  );
  const variant = primary ? 'default' : 'outline';
  if (action.href && !action.assistant) {
    return (
      <Button asChild variant={variant} className="w-full @sm:w-auto">
        <a href={action.href}>{content}</a>
      </Button>
    );
  }
  return (
    <Button
      variant={variant}
      className="w-full @sm:w-auto"
      onClick={() => (action.assistant ? assistant.setOpen(true) : action.onClick?.())}
    >
      {content}
    </Button>
  );
}

export default function EmptyState({
  icon,
  title,
  body,
  primary,
  secondary,
  className,
}: {
  icon: EmptyIcon;
  title: string;
  body: string;
  primary?: EmptyAction;
  secondary?: EmptyAction;
  className?: string;
}) {
  const Icon = ICONS[icon];
  return (
    <div className="@container">
      <div
        className={cn(
          'border-border bg-surface flex flex-col items-center rounded-lg border px-5 py-10 text-center @sm:px-8 @sm:py-12',
          className,
        )}
      >
        <span className="bg-surface-2 flex size-14 items-center justify-center rounded-full">
          <Icon className="size-6" aria-hidden="true" />
        </span>
        <h2 className="font-display mt-4 text-xl">{title}</h2>
        <p className="text-fg-muted mt-2 max-w-[32rem] text-sm leading-relaxed">{body}</p>
        {(primary || secondary) && (
          <div className="mt-5 flex w-full flex-col items-stretch gap-3 @sm:w-auto @sm:flex-row">
            {primary && <Action action={primary} primary />}
            {secondary && <Action action={secondary} primary={false} />}
          </div>
        )}
      </div>
    </div>
  );
}
