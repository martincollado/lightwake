// SPDX-License-Identifier: AGPL-3.0-or-later
// The signed-in person's avatar: the Google photo, or the initials when there is none or it fails
// to load. Shared by the sidebar account menu and the profile page.
import { useState } from 'react';
import { initials, type SessionUser } from '../../lib/user.ts';
import { cn } from '../../lib/utils.ts';

export default function UserAvatar({
  user,
  size = 'sm',
}: {
  user: SessionUser;
  /** `sm` is the 32 px menu avatar; `lg` the 72 px one of the profile. */
  size?: 'sm' | 'lg';
}) {
  const [broken, setBroken] = useState(false);
  return (
    <span
      aria-hidden="true"
      className={cn(
        'bg-surface-2 flex aspect-square shrink-0 items-center justify-center overflow-hidden',
        size === 'lg'
          ? 'border-border text-fg font-display size-[4.5rem] rounded-full border text-[1.625rem] font-semibold'
          : 'text-fg-muted label-mono size-8 rounded-md text-xs font-medium',
      )}
    >
      {user.image && !broken ? (
        <img
          src={user.image}
          alt=""
          // Google photos are refused when served with another site's referrer.
          referrerPolicy="no-referrer"
          className="size-full object-cover"
          onError={() => setBroken(true)}
        />
      ) : (
        initials(user)
      )}
    </span>
  );
}
