// SPDX-License-Identifier: AGPL-3.0-or-later
// Project settings and frame style (Pen E101a–E101e, M101). Typed from the Spanish shape.
import type { projectSettingsEs } from './projectSettings.es.ts';

export const projectSettingsEn: typeof projectSettingsEs = {
  crumb: 'Project settings',
  title: 'Project settings',
  subtitle: 'What holds for all of “{title}”: the style its frames come out in.',
  saved: 'Saved',
  savedAt: 'Saved · {when}',
  dirty: 'Unsaved changes',
  section: 'Frame style',
  explain:
    'Added to the prompt of every new frame of this project, whether you ask here, on the canvas or from Claude over MCP. Frames that already exist do not change.',
  inUse: 'In use',
  changeInSettings: 'Change in Project settings',
  sampleAlt: 'Sample of the {name} style',
  noSample: 'No sample yet',
  presets: {
    cinematic: {
      name: 'Cinematic',
      desc: 'A film still: motivated light, shallow depth of field and fine grain.',
    },
    wireframe: {
      name: 'Wireframe',
      desc: 'Clean black-and-white lines, simple figures and movement arrows. For blocking.',
    },
    comic: {
      name: 'Comic',
      desc: 'Firm ink, flat colours and hard shadows, like a graphic novel panel.',
    },
    charcoal: {
      name: 'Charcoal',
      desc: 'A loose sketch on paper, smudged tones and strong contrast.',
    },
    watercolor: { name: 'Watercolour', desc: 'Soft washes, edges that bleed and a muted palette.' },
    custom: {
      name: 'Your own style',
      desc: 'Write how you want it. The AI helps you make it consistent.',
    },
  },
  addedTitle: 'What goes after the prompt of every shot',
  addedNote:
    'It is in English because the model follows it better. The samples above were made with this same text and the same scene.',
  ownLabel: 'Your style',
  ownPlaceholder: 'Describe the style: light, colour, texture, era…',
  ownHelp: 'Write it the way you would say it. {n} of {max} characters.',
  ownEmptyHint:
    'Write how you want it first: the AI starts from your text, it does not invent a style.',
  improve: 'Improve with AI',
  improveCost: 'Improve with AI · ≈ {cost}',
  improving: 'Improving…',
  again: 'Another proposal',
  againCost: 'Another proposal · ≈ {cost}',
  proposal: 'The AI’s proposal',
  proposalCost: 'Recorded in Spend · {cost}',
  proposalFree: 'No cost: this instance’s AI is off and gives your text back as written.',
  proposalWhy:
    'It rewrites it in English and fixes palette, light and texture so every shot comes out alike.',
  use: 'Use this version',
  discard: 'Discard',
  save: 'Save style',
  saving: 'Saving…',
  readOnly: 'Only the owner or an editor can change the style.',
  errors: {
    generic: 'That did not work. Try again in a moment.',
    saveFailed: 'The style was not saved. Try again.',
    unpriced:
      'The assistant’s model is paid and has no price set in Settings › Assistant, so nothing is sent. Nothing was charged.',
    cap: 'The assistant’s quota for today is used up. You can save your text as it is.',
    off: 'The assistant is switched off in this workspace. You can save your text as it is.',
    spend:
      'Your spending allowance allows no more calls. You can save your text as it is or ask for a higher cap in Settings › Spend.',
    provider: 'The AI did not answer. Nothing was charged; try again in a moment.',
    customEmpty: 'Write your style before saving it, or pick another one.',
  },
};
