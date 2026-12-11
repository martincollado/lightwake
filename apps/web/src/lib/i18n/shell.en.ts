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
  workspace: {
    switchWorkspace: 'Switch workspace',
    workspaceEyebrow: 'Workspace',
    workspacesHeading: 'Your workspaces',
    workspaceHeadingOne: 'Your workspace',
    one: '{n} project',
    other: '{n} projects',
    create: 'Create workspace',
    lockedCommunity:
      'Your edition ({edition}) does not allow creating more workspaces. Enterprise and Cloud do.',
    lockedOther: 'Your edition ({edition}) does not allow creating more workspaces.',
    seeEditions: 'See editions',
    createEyebrow: 'Workspaces · New',
    createDescription:
      "A workspace is a separate working area: its projects, people, keys and spend are not mixed with another's.",
    nameLabel: 'Name',
    nameHint: 'It shows in the workspace switcher. You can change it later.',
    ownerNote: 'You will be the owner of the workspace. You can invite people once you create it.',
    cancel: 'Cancel',
    close: 'Close',
    failed: 'Could not switch workspace. Try again.',
    createFailed: 'Could not create the workspace. Try again.',
    suspended: 'Suspended',
    limitReached: 'Your edition no longer allows creating more workspaces.',
    editions: { community: 'Community', enterprise: 'Enterprise', cloud: 'Cloud' },
  },
};
