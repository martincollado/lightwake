// SPDX-License-Identifier: AGPL-3.0-or-later
// Paste the script, texts page. English block; the shape comes from pasteScript.es.ts.
import type { pasteScriptEs } from './pasteScript.es.ts';

export const pasteScriptEn: typeof pasteScriptEs = {
  open: 'Paste the whole script',
  title: 'Paste the script',
  script: 'Your script',
  help: 'Separate the blocks with a blank line. The split changes as you type. Start a paragraph with “V3:” to send it to that block.',
  preview: 'How it will be split',
  previewEmpty: 'Paste your script to see the split.',
  loading: 'Loading the blocks…',
  loadFailed: 'The blocks could not be loaded.',
  retry: 'Try again',
  seconds: '{n} s of audio',
  isNew: 'New block',
  skippedHasText: 'Skipped: it already has text',
  skippedRepeated: 'Skipped: another paragraph already goes to this block',
  stillEmpty: 'Still without text',
  locked: {
    one: '{codes} already has text and will not change.',
    other: '{codes} already have text and will not change.',
  },
  lockedMany: {
    one: '{n} block already has text and will not change.',
    other: '{n} blocks already have text and will not change.',
  },
  audioSafe: 'The audio is not touched.',
  apply: { one: 'Put text in {n} block', other: 'Put text in {n} blocks' },
  applying: 'Putting the text…',
  done: { one: 'Text put in {n} block.', other: 'Text put in {n} blocks.' },
  changed:
    'The blocks changed while you were typing. Nothing was saved: check the split and try again.',
  stale: 'Someone changed a block meanwhile. Nothing was saved: check the split and try again.',
  failed: 'It could not be saved. Your text is still here: try again.',
  forbidden: 'You cannot write in this project. Nothing was saved.',
  discardTitle: 'Discard the pasted script?',
  discard: 'Discard',
  keep: 'Keep editing',
};
