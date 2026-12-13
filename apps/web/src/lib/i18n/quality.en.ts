// SPDX-License-Identifier: AGPL-3.0-or-later
// Rating, details and guardrails of the assistant, and «Quality and traces» in Settings (Pen E92,
// M92). Typed from the Spanish shape (quality.es.ts).
import type { qualityEs } from './quality.es.ts';

export const qualityEn: typeof qualityEs = {
  feedback: {
    group: 'Rate the answer',
    question: 'Was this useful?',
    up: 'Useful',
    down: 'Not useful',
    saving: 'Saving…',
    thanks: 'Thanks',
    error: 'Your rating could not be saved.',
    retry: 'Try again',
    offline: 'Offline: you cannot rate right now.',
    clearHint: 'Press the marked thumb to take the rating back.',
    note: {
      title: 'What was missing?',
      optional: 'Optional',
      label: 'What was missing in the answer',
      placeholder: 'One sentence is enough',
      counter: '{n}/{max}',
      send: 'Send',
      later: 'Not now',
      yours: 'Your comment: “{note}”',
    },
  },
  details: {
    menu: 'More actions for the answer',
    open: 'Details',
    title: 'Answer details',
    close: 'Close',
    specialist: 'Specialist',
    model: 'Model',
    tokens: 'Tokens',
    cost: 'Cost',
    time: 'Time',
    trace: 'Trace',
    tokensValue: '{n} tokens',
    noPrice: 'no price set',
    unknown: 'not recorded',
    lens: 'View trace in Lens',
    lensNote: 'Opens in a new tab. Only you see it, as the owner.',
    copyTrace: 'Copy the trace id',
    copiedTrace: 'Trace id copied',
    copyByHand: 'Copy it by hand',
  },
  guardrail: {
    notSent: 'Not sent',
    blockedSecrets:
      'This request was blocked: it looks like it contains a key or a token. Remove it and try again.',
    blockedOther:
      'This request was blocked by a safety rule of the assistant. Change it and try again.',
    blockedUnknown: 'A safety rule blocked this request and it was not sent.',
    edit: 'Edit the message',
    failed: 'Your request could not be checked, so it was not sent. Try again.',
    retry: 'Try again',
    askBlocked:
      'This request was blocked: it looks like it contains a key or a token. Remove it and try again.',
    askFailed: 'Your request could not be checked, so it was not sent. Try again.',
  },
  masked: {
    explain: 'The instance protects personal data and replaced it in the text.',
    explainSecret: 'The instance does not let keys or tokens through and replaced it in the text.',
    named: 'Hidden data: {what}',
    kinds: {
      email: { chip: 'email hidden', what: 'email address', title: 'Email address hidden' },
      phone: { chip: 'phone hidden', what: 'phone number', title: 'Phone number hidden' },
      dni: { chip: 'ID hidden', what: 'identity document', title: 'Identity document hidden' },
      iban: { chip: 'IBAN hidden', what: 'bank account', title: 'Bank account hidden' },
      card: { chip: 'card hidden', what: 'payment card', title: 'Payment card hidden' },
      secret: { chip: 'key hidden', what: 'key or token', title: 'Key or token hidden' },
      other: { chip: 'data hidden', what: 'personal data', title: 'Data hidden' },
    },
    briefNotice:
      'Hidden in the text: {what}. It is not copied into any field: type it yourself after accepting.',
    briefJoin: ', ',
  },
  settings: {
    title: 'Quality and traces',
    traces: 'Traces',
    tracesOn: 'On',
    tracesOff: 'Off',
    tracesOnBody:
      'Every answer keeps its trace so it can be reviewed. The instance manages it: it is not switched on or off here.',
    tracesOffBody:
      'The instance does not keep traces. The assistant works the same, but there is no trace to review. Whoever runs the instance changes it.',
    week: 'Last {n} days',
    useful: 'Useful',
    notUseful: 'Not useful',
    summary: '{pct} % useful. {rated} of {answers} answers rated; the rest, not rated.',
    none: 'No ratings this week yet. They show up here when someone presses a thumb on an answer.',
    noData: 'No data: without traces, ratings do not reach Lens.',
    openLens: 'Open Lens',
    noLens: 'Lens is not configured on this instance, so there is no link to open.',
    ownerNote: 'Traces, costs and ratings in detail, in Lens. Owner only.',
    failed: 'The state of the traces could not be read.',
    retry: 'Try again',
    instructions: {
      title: 'Managed instructions',
      litellm: 'Managed in LiteLLM',
      lightwake: 'Managed in Lightwake',
      litellmBody:
        'LiteLLM serves each specialist’s instructions. They are edited there; in Lightwake they are read only. Only the owner sees this row.',
      lightwakeBody:
        'Each specialist’s instructions come with Lightwake: the instance does not serve them from LiteLLM. Only the owner sees this row.',
    },
  },
};
