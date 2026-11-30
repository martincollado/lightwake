// SPDX-License-Identifier: AGPL-3.0-or-later
// Avatars of people and teams in sharing and teams (E72/E73). The colour comes from the person's
// id (`presence-1..8`, DESIGN.md §6f) and never carries meaning alone: the initials are always there.
import { Users } from 'lucide-react';
import { colorSlot, initialsOf } from '../../lib/access.ts';
import { cn } from '../../lib/utils.ts';

export function PersonAvatar({
  id,
  name,
  email,
  size = 28,
  slot,
  className,
}: {
  id: string;
  name: string | null | undefined;
  email?: string | null;
  size?: number;
  /** A colour slot 1..8 to use instead of the one derived from `id` (the live stack: the server picks). */
  slot?: number;
  className?: string;
}) {
  return (
    <span
      aria-hidden="true"
      style={{
        width: size,
        height: size,
        fontSize: Math.max(9, Math.round(size * 0.36)),
        background: `var(--presence-${slot ?? colorSlot(id)})`,
      }}
      className={cn(
        'inline-flex shrink-0 items-center justify-center rounded-full font-semibold text-(--presence-fg)',
        className,
      )}
    >
      {initialsOf(name, email)}
    </span>
  );
}

/** The team mark: a square tile with the group icon. */
export function TeamTile({ size = 32, className }: { size?: number; className?: string }) {
  return (
    <span
      aria-hidden="true"
      style={{ width: size, height: size }}
      className={cn(
        'bg-surface-2 text-fg inline-flex shrink-0 items-center justify-center rounded-md',
        className,
      )}
    >
      <Users className="size-[50%]" />
    </span>
  );
}

/** Overlapped avatars, at most `max`, then «+n». */
export function AvatarStack({
  people,
  max = 3,
  size = 28,
  label,
}: {
  people: { id: string; name: string | null; email: string }[];
  max?: number;
  size?: number;
  /** Accessible text of the whole stack, e.g. «5 personas». */
  label: string;
}) {
  const shown = people.slice(0, max);
  const extra = people.length - shown.length;
  return (
    <span role="img" aria-label={label} className="inline-flex items-center">
      {shown.map((p, index) => (
        <PersonAvatar
          key={p.id}
          id={p.id}
          name={p.name}
          email={p.email}
          size={size}
          className={cn('ring-2 ring-bg', index > 0 && '-ml-2')}
        />
      ))}
      {extra > 0 ? (
        <span
          aria-hidden="true"
          style={{ width: size, height: size }}
          className="bg-surface-2 text-fg -ml-2 inline-flex items-center justify-center rounded-full font-mono text-[0.6875rem] ring-2 ring-bg"
        >
          +{extra}
        </span>
      ) : null}
    </span>
  );
}
