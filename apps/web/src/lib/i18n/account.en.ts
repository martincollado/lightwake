// SPDX-License-Identifier: AGPL-3.0-or-later
// Account. English block; the shape comes from account.es.ts so a missing key fails the build.
import type { accountEs } from './account.es.ts';

export const accountEn: typeof accountEs = {
  title: 'Account',
  breadcrumb: 'Account',
  intro:
    'What is yours, not the workspace’s: your profile, your preferences, your alerts and your MCP tokens.',
  sections: 'Account sections',
  back: 'Back to Account',
  groups: { you: 'You', connect: 'Connections' },
  nav: { profile: 'Profile', preferences: 'Preferences' },
  profile: {
    title: 'Profile',
    body: 'Who you are in Lightwake. It comes from the account you sign in with.',
    name: 'Name',
    email: 'Email',
    photo: 'Photo',
    fromGoogle: 'Your name, email and photo come from your Google account: change them there.',
    noPhoto: 'No photo: your initials are shown.',
  },
  preferences: {
    title: 'Preferences',
    body: 'The language and theme of the app. They only change what you see, on any device.',
  },
  data: {
    title: 'Delete your account',
    body: 'It cannot be deleted from the app yet. How to ask for it is described in the privacy policy.',
    link: 'Read the privacy policy',
    noPolicy: 'Ask the person who runs this instance.',
  },
};
