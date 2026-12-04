// SPDX-License-Identifier: AGPL-3.0-or-later
// The badge of a support ticket (E103a): an answer waiting, in progress, received or resolved. Drawn
// on the server in the list and by the thread island; the words come from the catalogue.
import { CircleCheck, Inbox, Loader, MessageCircleReply } from 'lucide-react';
import { BADGE_TONE, type SupportBadge as Badge } from '../../lib/support.ts';
import { cn } from '../../lib/utils.ts';

const ICON = {
  answered: MessageCircleReply,
  in_progress: Loader,
  new: Inbox,
  resolved: CircleCheck,
} as const;

export default function SupportBadge({
  badge,
  label,
  className,
}: {
  badge: Badge;
  label: string;
  className?: string;
}) {
  const Icon = ICON[badge];
  return (
    <span
      data-badge={badge}
      className={cn(
        'inline-flex h-7 shrink-0 items-center gap-1.5 rounded-full border px-2.5 text-sm whitespace-nowrap',
        BADGE_TONE[badge],
        className,
      )}
    >
      <Icon className="size-3.5" aria-hidden="true" />
      {label}
    </span>
  );
}
