// SPDX-License-Identifier: AGPL-3.0-or-later
// Account of the signed-in user in the sidebar footer: Google photo (initials if it fails), name and
// email, folded to the avatar alone in icon mode, with a menu that holds "Account" and "Sign out". Same pattern as
// an earlier project of the author's UserMenu.
import { LogOut, UserRound } from 'lucide-react';
import { authClient } from '../../lib/auth-client.ts';
import type { SessionUser } from '../../lib/user.ts';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '../ui/dropdown-menu.tsx';
import { SidebarMenuButton, SidebarMenuItem, useSidebar } from '../ui/sidebar.tsx';
import Avatar from './UserAvatar.tsx';

interface Props {
  user: SessionUser;
  copy: { account: string; signOut: string };
  /** The current page is the person's Cuenta. */
  active?: boolean;
}

export default function UserMenu({ user, copy, active = false }: Props) {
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
            isActive={active}
            aria-label={`${copy.account}: ${user.name}`}
            tooltip={user.name}
            className="data-[state=open]:bg-sidebar-accent data-[active=true]:bg-surface-2 data-[active=true]:text-fg focus-visible:ring-sidebar-ring"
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
          <DropdownMenuItem asChild>
            {/* A real link: it opens in a new tab, and works before the menu has hydrated. */}
            <a
              href="/cuenta"
              onClick={() => {
                if (isMobile) setOpenMobile(false);
              }}
            >
              <UserRound aria-hidden="true" />
              {copy.account}
            </a>
          </DropdownMenuItem>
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
