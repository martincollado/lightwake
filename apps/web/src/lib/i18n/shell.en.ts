// SPDX-License-Identifier: AGPL-3.0-or-later
import type { shellEs } from './shell.es.ts';

export const shellEn: typeof shellEs = {
  groups: { board: 'Board', project: 'Project', after: 'After the shoot', bottom: '' },
  delivery: 'Delivery',
  openMenu: 'Open the menu',
  moreActions: 'Presence, assistant and actions',
  closeMenu: 'Close the menu',
  menuTitle: 'Navigation',
  menuDescription: 'Application sections',
  collapse: 'Collapse the sidebar',
  expand: 'Expand the sidebar',
  sidebarLabel: 'Board navigation',
  allProjects: 'All projects',
  switchProject: 'Switch project',
  projectSwitcher: 'Current project',
  mobileIntro:
    'The canvas is only available on larger screens. You can open the rest of the project from here.',
  mobileNavLabel: 'Project sections',
};
