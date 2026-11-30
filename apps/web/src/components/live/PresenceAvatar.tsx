// SPDX-License-Identifier: AGPL-3.0-or-later
// A person in the project: their photo (session image) or, without one, their initials on their
// colour (`--presence-N`, DESIGN.md §6f). Without a photo it IS the sharing dialog's avatar
// (`access/Avatar.tsx`), so a person looks the same in both; the live colour comes from the server.
import { initialsOf } from '../../lib/access.ts';
import { PersonAvatar } from '../access/Avatar.tsx';

export function PresenceAvatar({
  id,
  name,
  image,
  color,
  size = 32,
  ring,
  label,
}: {
  /** The person (user id). */
  id: string;
  name: string;
  image: string | null;
  /** The wire colour index 0..7. */
  color: number;
  size?: number;
  /** A 2 px ring around it, in a colour from the theme (you: `var(--accent)`). */
  ring?: string;
  /** Accessible name of the photo, e.g. «Foto de Ana». */
  label: string;
}) {
  const slot = ((((Math.trunc(color) || 0) % 8) + 8) % 8) + 1;
  return (
    <span
      title={name}
      className="relative inline-flex shrink-0 rounded-full"
      style={{ boxShadow: ring ? `0 0 0 2px ${ring}` : undefined }}
      data-testid="presence-avatar"
      data-initials={initialsOf(name)}
    >
      {image ? (
        <img
          src={image}
          alt={label}
          referrerPolicy="no-referrer"
          style={{ width: size, height: size }}
          className="rounded-full object-cover"
        />
      ) : (
        <PersonAvatar id={id} name={name} size={size} slot={slot} />
      )}
    </span>
  );
}
