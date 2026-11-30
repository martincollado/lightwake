// SPDX-License-Identifier: AGPL-3.0-or-later
// E16 · Shooting guide: theme, «What it carries» and the phone preview. Typed from the Spanish
// source block (exportGuide.es.ts).
import type { exportGuideEs } from './exportGuide.es.ts';

export const exportGuideEn: typeof exportGuideEs = {
  heading: 'Shooting guide for your phone',
  intro:
    'A single HTML file that works without signal: data, frames and fonts travel inside. What you tick as shot is kept on the phone.',
  themeLabel: 'Theme',
  themeGroup: 'Guide theme',
  themeNames: {
    project: "Project's own",
    neutral: 'Neutral',
    night: 'Night',
    dawn: 'Dawn',
  },
  containsLabel: 'What it carries',
  contains: {
    shots: {
      one: '{n} shot',
      other: '{n} shots',
    },
    framedDetail: '{framed} with a frame or stock still',
    unframedDetail: '{unframed} showing the code instead of an image',
    sun: 'Sun of the day per location and shoot dates',
    sunMissing: 'No shoot dates: the guide carries no sun',
    weather: 'Weather and tides for the chosen days',
    voice: 'Voice and key moments of the edit',
    checklists: '{sounds} sounds to record · {permits} permits · {before} before-leaving items',
    credits: 'Credits: {n} sources and pieces with their licence',
    creditsNone: 'No credits recorded',
  },
  previewLabel: 'Preview · 390 px',
  previewLoading: 'Preparing the preview…',
  previewError: 'The preview could not be prepared.',
  previewStored: 'Saved guide from {date}',
  previewBack: 'Back to the current preview',
  last: 'Last: {date}',
  lastNone: 'None generated yet',
  audioNone: 'No audio',
  audioNoneNote: 'Just the cards and the strip',
  audioEmbeddedNote: 'A single file',
  audioSeparateNote: 'Two files: the HTML and the mix',
};
