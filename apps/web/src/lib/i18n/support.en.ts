// SPDX-License-Identifier: AGPL-3.0-or-later
import type { supportEs } from './support.es.ts';

export const supportEn: typeof supportEs = {
  title: 'Support',
  intro:
    'What you wrote to the support team and their answers. Only you and that team read it: nobody else in your workspace sees it.',
  phoneIntro: 'Only you and the support team read it.',
  write: 'Write to support',
  back: 'My requests',
  footnote:
    'When they answer we let you know in the bell and by email. If you reply to a resolved request, it opens again.',
  columns: { ticket: 'Request', kind: 'Type', status: 'Status', activity: 'Last activity' },
  kinds: { problem: 'Something is broken', idea: 'An idea', question: 'A question' },
  shortKinds: { problem: 'Broken', idea: 'Idea', question: 'Question' },
  badges: {
    answered: 'You have an answer',
    in_progress: 'In progress',
    new: 'Received',
    resolved: 'Resolved',
  },
  unread: 'Unread answer',
  empty: {
    title: 'You have not written to support yet',
    body: 'If something is broken, or you have an idea or a question, write to us: we answer here, in the bell and by email.',
  },
  noDesk: {
    title: 'This instance has no support in the studio',
    withEmail: 'Write to {email} with what you were trying to do and what happened.',
    withoutEmail: 'Tell whoever runs this instance what you were trying to do and what happened.',
  },
  form: {
    title: 'New request',
    intro: 'Tell us what is going on. We answer here and let you know in the bell.',
    kind: 'What is it?',
    subject: 'Subject',
    body: 'Message',
    bodyPlaceholder: 'What you were trying to do, what happened and, if you can, on which screen.',
    context: 'This goes with your message, so we do not have to ask:',
    page: 'Page',
    workspace: 'Workspace',
    role: 'Your role',
    noPage: 'none',
    send: 'Send',
    sending: 'Sending…',
    cancel: 'Cancel',
  },
  thread: {
    opened: '{kind} · opened on {date}',
    openedFrom: '{kind} · opened on {date} from {path}',
    you: 'You',
    today: 'today',
    staff: 'Lightwake support',
    replyLabel: 'Your reply',
    replyPlaceholder: 'Write your reply…',
    send: 'Send reply',
    sending: 'Sending…',
    reopenHint: 'If the request is already resolved, replying opens it again.',
    notFound: 'This request does not exist or is not yours.',
  },
  errors: {
    generic: 'It could not be sent. Try again.',
    empty: 'Write something before sending.',
    unavailable: 'This instance has no support in the studio.',
  },
};
