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
  nav: { profile: 'Profile', preferences: 'Preferences', plan: 'Plan and billing' },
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
  data: {
    title: 'Delete your account',
    body: 'Soon you will be able to delete your account from here. Until then, write to {email} from your account email and we will handle it.',
    bodyNoContact:
      'Soon you will be able to delete your account from here. Until then, ask whoever runs this instance, from your account email.',
  },
  billing: {
    title: 'Plan and billing',
    body: 'Your Lightwake Cloud plan, what you use and the AI credits. Only the workspace owner sees this.',
    loading: 'Loading your plan…',
    error: {
      generic: 'Something went wrong. Try again.',
      signin: 'Your session has expired. Sign in again.',
      owner: 'Only the workspace owner can manage the plan.',
      conflict:
        'The payment could not be prepared. If you already have a subscription, change plan from “Manage payment and invoices”; otherwise try again later.',
      unavailable: 'Billing is not available right now. Try again later.',
    },
    signIn: 'Sign in again',
    returned: {
      success: 'Payment received. The plan updates in a few seconds.',
      cancelled: 'Payment cancelled. Nothing was charged.',
    },
    plan: {
      eyebrow: 'Current plan',
      noPlan: 'No plan',
      perMonth: '{price} a month',
      taxIncluded: 'tax included',
      change: 'Change plan',
      portal: 'Manage payment and invoices',
      portalNote: '“Manage payment and invoices” opens the Stripe payments portal in another tab.',
    },
    status: {
      label: {
        none: 'No plan',
        trial: 'Trial',
        trial_ended: 'Trial ended',
        courtesy: 'Courtesy',
        courtesy_ended: 'Courtesy ended',
        active: 'Active',
        trialing: 'Trial',
        past_due: 'Payment due',
        canceled: 'Canceled',
        unknown: 'Unrecognised status',
      },
      daysLeft: { one: '{n} day left', other: '{n} days left' },
      endsToday: 'ends today',
      explain: {
        none: 'This workspace has no plan yet. Pick one to get started.',
        trial:
          'Nothing is charged during the trial. Pick a plan before it ends to keep editing access.',
        trial_ended: 'The trial has ended. Pick a plan to get editing access back.',
        courtesy:
          'You have this plan as a courtesy: nothing is charged until it ends. Pick a plan before then to keep editing access.',
        courtesy_ended: 'The courtesy period has ended. Pick a plan to get editing access back.',
        active: 'Your subscription is up to date.',
        trialing:
          'Nothing is charged during the trial. Pick a plan before it ends to keep editing access.',
        past_due:
          'The last payment could not be charged. Update your payment method in “Manage payment and invoices”.',
        canceled: 'The subscription is canceled. Pick a plan to edit again.',
        unknown: 'To see the details of your subscription, open “Manage payment and invoices”.',
      },
    },
    usage: {
      title: 'Plan usage',
      editors: 'Editors',
      projects: 'Active projects',
      storage: 'Storage',
      of: '{used} of {limit}',
      unlimited: '{used} · no limit',
    },
    credits: {
      title: 'AI credits',
      balance: 'Balance',
      amount: { one: '{n} credit', other: '{n} credits' },
      used: 'Used this month (credits)',
      cap: 'Monthly cap',
      noCap: 'No cap',
      capUse: 'Cap used',
      buy: 'Buy credits',
      noteBefore: 'The cap and who approves spending are set in',
      noteLink: 'Settings › Spend',
      warning: 'You are close to the monthly credit cap.',
      paused: 'AI is paused: {reason}',
      pausedReason: {
        no_credits: 'no balance left. Buy credits or wait for next month.',
        cap_reached:
          'the monthly cap has been reached. Raise it in Settings › Spend or wait for next month.',
        other: 'check the balance and the cap.',
      },
    },
    changeDialog: {
      title: 'Change plan',
      body: 'Pick a plan. You pay on Stripe and come back here.',
      interval: 'Billing period',
      month: 'Monthly',
      year: 'Yearly',
      perMonth: '{price} a month',
      perYear: '{price} a year',
      taxIncluded: 'Prices include tax.',
      taxExcluded: 'Prices exclude tax.',
      current: 'Current plan',
      choose: 'Choose',
      unavailable: 'Not available',
      empty: 'No plans are available right now.',
      seats: { one: '{n} editor', other: '{n} editors' },
      projects: { one: '{n} active project', other: '{n} active projects' },
      working: 'Opening the payment…',
      subscribed:
        'You already have a subscription. To change plan use “Manage payment and invoices”.',
    },
    creditsDialog: {
      title: 'Buy credits',
      body: 'Pick a pack. You pay on Stripe and come back here.',
      taxIncluded: 'Prices include tax.',
      taxExcluded: 'Prices exclude tax.',
      expires: { one: 'Expire after {n} month', other: 'Expire after {n} months' },
      buy: 'Buy',
      empty: 'No packs are available right now.',
      working: 'Opening the payment…',
    },
  },
};
