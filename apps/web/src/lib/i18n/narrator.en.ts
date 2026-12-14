// SPDX-License-Identifier: AGPL-3.0-or-later
// E110f · Narrator picker. English block; the shape comes from narrator.es.ts.
import type { narratorEs } from './narrator.es.ts';

export const narratorEn: typeof narratorEs = {
  label: 'Narrator',
  takeLabel: 'Narrator of this take',
  none: 'No narrator',
  noneLine: 'Pick who voices this block',
  fromBlock: "The block's: {name}",
  fromBlockNone: "The block's (no narrator)",
  search: 'Search narrators…',
  noMatch: 'No narrator by that name.',
  empty: 'No narrators in the workspace yet.',
  manage: 'Manage in Settings',
  create: 'New narrator…',
  clear: 'Remove the narrator',
  archived: 'archived',
  human: 'Human',
  ai: 'AI',
  booth: 'booth',
  provider: 'ElevenLabs',
  freeText: 'Typed by hand, not a registered narrator',
  humanLine: 'Human voice · records in the booth',
  help: "Each take can have its own narrator; otherwise it uses the block's. Takes keep the name they were recorded with.",
  saved: 'Narrator saved.',
};
