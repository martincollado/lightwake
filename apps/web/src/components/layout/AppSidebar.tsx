// SPDX-License-Identifier: AGPL-3.0-or-later
// The phone's navigation (below md): a 56px top bar and a side sheet built on the shadcn Sidebar.
// From md up every page draws the Lienzo's floating sidebar instead (BoardSidebar.astro), so the
// shadcn rail renders nothing there.
import { Clapperboard, Menu, X } from 'lucide-react';
import { useEffect } from 'react';
import type { NavKey } from '../../lib/nav.ts';
import type { Role } from '../../lib/types.ts';
import type { SessionUser } from '../../lib/user.ts';
import { cn } from '../../lib/utils.ts';
import type { SwitcherModel } from '../../lib/workspaces.ts';
import ArcoIcon from '../brand/ArcoIcon.tsx';
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  useSidebar,
} from '../ui/sidebar.tsx';
import { TooltipProvider } from '../ui/tooltip.tsx';
import { NAV_ICONS } from './navIcons.ts';
import ProjectSwitcher, {
  type ProjectSwitcherCopy,
  type SwitcherProject,
} from './ProjectSwitcher.tsx';
import UserMenu from './UserMenu.tsx';
import WorkspaceSwitcher, { type WorkspaceSwitcherCopy } from './WorkspaceSwitcher.tsx';

export interface SidebarItem {
  key: NavKey;
  label: string;
  href: string;
  newTab?: true;
}
export interface SidebarGroupData {
  key: string;
  label: string;
  labelled: boolean;
  items: SidebarItem[];
}
export interface AppSidebarCopy {
  appName: string;
  projects: string;
  signOut: string;
  account: string;
  openMenu: string;
  closeMenu: string;
  menuTitle: string;
  menuDescription: string;
  navLabel: string;
}
export interface SidebarProject {
  slug: string;
  title: string;
  meta: string;
  /** The visible projects, with where each one lands from this page. */
  items: SwitcherProject[];
}
export interface SidebarWorkspace extends SwitcherModel {
  roleLabels: Record<Role, string>;
  copy: WorkspaceSwitcherCopy;
}
interface Props {
  groups: SidebarGroupData[];
  /** The current item; `undefined` on the projects list. */
  active?: NavKey;
  /** Whether the app-level "Projects" row shows (a workspace page, not inside a project). */
  inProjects: boolean;
  /** Whether that row is the current page (the projects list itself). */
  projectsActive: boolean;
  /** Whether the current page is the person's Cuenta (the user row is current). */
  accountActive?: boolean;
  /** The open or remembered project; null when the person has none yet. */
  project: SidebarProject | null;
  /** The workspace switcher; a row with one workspace, the selector with 2+. */
  workspace?: SidebarWorkspace | null;
  showSignOut: boolean;
  user: SessionUser | null;
  /** Title shown in the phone's top bar (the project, or the page); the app name when absent. */
  barTitle?: string;
  copy: AppSidebarCopy & ProjectSwitcherCopy;
}

/** The current row in ink, as in the other projects. */
const CURRENT_ROW =
  'data-[active=true]:bg-surface-2 data-[active=true]:text-fg data-[active=true]:font-medium';

export default function AppSidebar(props: Props) {
  return (
    <TooltipProvider>
      <SidebarProvider keyboardShortcut={false} className="contents">
        <Rail {...props} />
        <TopBar {...props} />
      </SidebarProvider>
    </TooltipProvider>
  );
}

/**
 * Phone top bar, 56px (DESIGN.md): menu button and the project (or page) title. The bell and the
 * «more» menu are laid over its right end by the app header (layouts/App.astro), and a screen's own
 * «+» next to them, which needs its room too. `md:hidden`.
 */
function TopBar({ copy, barTitle }: Props) {
  const { setOpenMobile } = useSidebar();
  return (
    <div className="border-border bg-surface sticky top-0 z-30 flex h-14 items-center gap-1 border-b pr-24 pl-3 md:hidden print:hidden [body:has(#prep-bar-action_button)_&]:pr-40">
      <button
        type="button"
        onClick={() => setOpenMobile(true)}
        aria-label={copy.openMenu}
        className="hover:bg-surface-2 focus-visible:ring-accent inline-flex size-11 shrink-0 items-center justify-center rounded-md outline-hidden focus-visible:ring-2"
      >
        <Menu aria-hidden="true" className="size-5" />
      </button>
      <a href="/" className="flex min-h-11 min-w-0 items-center rounded-md px-2">
        <span data-bar-title className="font-display truncate text-lg">
          {barTitle ?? copy.appName}
        </span>
      </a>
    </div>
  );
}

function Rail({
  groups,
  active,
  inProjects,
  projectsActive,
  accountActive = false,
  project,
  workspace = null,
  showSignOut,
  user,
  copy,
}: Props) {
  const { isMobile, setOpenMobile } = useSidebar();

  // Close the panel after navigating (the page reloads, but keep it tidy for view transitions).
  useEffect(() => {
    setOpenMobile(false);
  }, [setOpenMobile]);

  // The current row into view inside the rail's own scroller.
  useEffect(() => {
    const row = document.querySelector<HTMLElement>(
      '[data-sidebar="content"] [aria-current="page"]',
    );
    const scroller = row?.closest<HTMLElement>('[data-sidebar="content"]');
    if (!row || !scroller) return;
    const r = row.getBoundingClientRect();
    const s = scroller.getBoundingClientRect();
    if (r.top < s.top || r.bottom > s.bottom) {
      scroller.scrollTop += r.top - s.top - (s.height - r.height) / 2;
    }
  }, []);

  const leave = () => {
    if (isMobile) setOpenMobile(false);
  };

  // From md up the floating sidebar (BoardSidebar.astro) is the navigation.
  if (!isMobile) return null;

  return (
    <Sidebar mobileTitle={copy.menuTitle} mobileDescription={copy.menuDescription}>
      <SidebarHeader>
        <div className="flex items-center justify-between gap-2">
          <a
            href="/"
            onClick={leave}
            className="focus-visible:ring-sidebar-ring flex min-w-0 items-center gap-2 rounded-md px-1 outline-hidden focus-visible:ring-2"
          >
            <span className="font-display flex items-center gap-2 text-lg">
              <ArcoIcon className="size-6 shrink-0" />
              {copy.appName}
            </span>
            <span className="sr-only">{copy.appName}</span>
          </a>
          <button
            type="button"
            onClick={() => setOpenMobile(false)}
            aria-label={copy.closeMenu}
            className="hover:bg-sidebar-accent focus-visible:ring-sidebar-ring inline-flex size-10 shrink-0 items-center justify-center rounded-md outline-hidden focus-visible:ring-2"
          >
            <X aria-hidden="true" className="size-5" />
          </button>
        </div>
        {workspace ? (
          <WorkspaceSwitcher
            current={workspace.current}
            items={workspace.items}
            create={workspace.create}
            roleLabels={workspace.roleLabels}
            copy={workspace.copy}
            mode={workspace.mode}
            variant="sheet"
          />
        ) : null}
        {project ? (
          <ProjectSwitcher
            current={project}
            items={project.items}
            allHref="/"
            copy={copy}
            side="bottom"
          />
        ) : null}
      </SidebarHeader>

      <SidebarContent>
        {/* A column that fills the content, so the unlabelled bottom group (spend, references, material,
            settings) sits at the foot of the sidebar, as in the Pen. */}
        <nav aria-label={copy.navLabel} className="flex flex-1 flex-col">
          {inProjects ? (
            <SidebarGroup>
              <SidebarGroupContent>
                <SidebarMenu>
                  <SidebarMenuItem>
                    <SidebarMenuButton
                      asChild
                      isActive={projectsActive}
                      tooltip={copy.projects}
                      className={CURRENT_ROW}
                    >
                      <a
                        href="/"
                        aria-current={projectsActive ? 'page' : undefined}
                        onClick={leave}
                      >
                        <Clapperboard aria-hidden="true" />
                        <span>{copy.projects}</span>
                      </a>
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                </SidebarMenu>
              </SidebarGroupContent>
            </SidebarGroup>
          ) : null}
          {groups.map((group) => (
            <SidebarGroup key={group.key} className={cn(group.key === 'bottom' && 'mt-auto pt-6')}>
              {group.labelled ? <SidebarGroupLabel>{group.label}</SidebarGroupLabel> : null}
              <SidebarGroupContent>
                <SidebarMenu>
                  {group.items
                    // The canvas only works on large screens: not in the phone's menu.
                    .filter((item) => item.key !== 'canvas')
                    .map((item) => {
                      const Icon = NAV_ICONS[item.key];
                      const isCurrent = item.key === active;
                      return (
                        <SidebarMenuItem key={item.key}>
                          <SidebarMenuButton
                            asChild
                            isActive={isCurrent}
                            tooltip={item.label}
                            className={CURRENT_ROW}
                          >
                            <a
                              href={item.href}
                              target={item.newTab ? '_blank' : undefined}
                              rel={item.newTab ? 'noopener' : undefined}
                              aria-current={isCurrent ? 'page' : undefined}
                              onClick={leave}
                            >
                              <Icon aria-hidden="true" />
                              <span>{item.label}</span>
                            </a>
                          </SidebarMenuButton>
                        </SidebarMenuItem>
                      );
                    })}
                </SidebarMenu>
              </SidebarGroupContent>
            </SidebarGroup>
          ))}
        </nav>
      </SidebarContent>

      {showSignOut && user ? (
        <SidebarFooter>
          <SidebarMenu>
            <UserMenu user={user} copy={copy} active={accountActive} />
          </SidebarMenu>
        </SidebarFooter>
      ) : null}
    </Sidebar>
  );
}
