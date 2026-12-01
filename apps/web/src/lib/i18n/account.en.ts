// SPDX-License-Identifier: AGPL-3.0-or-later
// Account. English block; the shape comes from account.es.ts so a missing key fails the build.
import type { accountEs } from './account.es.ts';

export const accountEn: typeof accountEs = {
  title: 'Account',
  breadcrumb: 'Account',
  intro: 'What is yours: profile, preferences, alerts, connections and plan.',
  sections: 'Account sections',
  back: 'Back to Account',
  groups: { you: 'Yours' },
  nav: { profile: 'Profile', preferences: 'Preferences' },
  profile: {
    title: 'Profile',
    body: 'Your name and email come from your Google account. They are not edited here.',
    name: 'Name',
    email: 'Email',
    roleInWorkspace: '{role} of the workspace {workspace}',
    fromGoogle: 'They come from your Google account',
  },
  preferences: {
    title: 'Preferences',
    body: 'The language and theme of the app. They only change what you see, on any device.',
    languageHint: 'The language of the menus and texts of Lightwake.',
    themeHint: 'Light, dark or whatever your system uses.',
    themeSystem: 'System',
    projectNote:
      'The language of the project texts (script, shoot guide) is chosen in each project.',
  },
};
