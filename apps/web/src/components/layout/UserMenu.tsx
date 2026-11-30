// SPDX-License-Identifier: AGPL-3.0-or-later
// Account of the signed-in user in the sidebar footer: Google photo (initials if it fails), name and
// email, folded to the avatar alone in icon mode, with a menu that holds "Sign out". Same pattern as
// an earlier project of the author's UserMenu.
import { LogOut } from 'lucide-react';
import { useState } from 'react';
import { authClient } from '../../lib/auth-client.ts';
import { initials, type SessionUser } from '../../lib/user.ts';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '../ui/dropdown-menu.tsx';
import { SidebarMenuButton, SidebarMenuItem, useSidebar } from '../ui/sidebar.tsx';

interface Props {
  user: SessionUser;
  copy: { account: string; signOut: string };
}

/** Avatar: the Google photo, or the initials when there is none or it fails to load. */
function Avatar({ user }: { user: SessionUser }) {
  const [broken, setBroken] = useState(false);
  return (
    <span
      aria-hidden="true"
      className="bg-surface-2 text-fg-muted label-mono flex aspect-square size-8 shrink-0 items-center justify-center overflow-hidden rounded-md text-xs font-medium"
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

export default function UserMenu({ user, copy }: Props) {
  const { isMobile, setOpenMobile } = useSidebar();

  // Same behaviour as before: end the session, then back to the sign-in page.
  async function signOut() {
    await authClient.signOut();
    window.location.assign('/entrar');
  }

  return (
    <SidebarMenuItem>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <SidebarMenuButton
            size="lg"
            aria-label={`${copy.account}: ${user.name}`}
            tooltip={user.name}
            className="data-[state=open]:bg-sidebar-accent focus-visible:ring-sidebar-ring"
          >
            <Avatar user={user} />
            <span className="grid min-w-0 flex-1 text-left leading-tight group-data-[collapsible=icon]:hidden">
              <span className="truncate text-sm font-medium">{user.name}</span>
              <span className="text-fg-muted truncate text-xs">{user.email}</span>
            </span>
          </SidebarMenuButton>
        </DropdownMenuTrigger>
        <DropdownMenuContent side={isMobile ? 'top' : 'right'} align="end" className="min-w-60">
          <DropdownMenuLabel className="flex items-center gap-2">
            <Avatar user={user} />
            <span className="grid min-w-0 leading-tight">
              <span className="text-fg truncate text-sm font-medium">{user.name}</span>
              <span className="truncate text-xs">{user.email}</span>
            </span>
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          <DropdownMenuItem
            onSelect={() => {
              if (isMobile) setOpenMobile(false);
              void signOut();
            }}
          >
            <LogOut aria-hidden="true" />
            {copy.signOut}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </SidebarMenuItem>
  );
}
