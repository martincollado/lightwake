// SPDX-License-Identifier: AGPL-3.0-or-later
// Deletes with an automatic snapshot (ADR-036). English block; the shape comes from deletes.es.ts
// so a missing key fails the build.
import type { deletesEs } from './deletes.es.ts';

export const deletesEn: typeof deletesEs = {
  action: 'Delete',
  confirm: 'Delete',
  deleting: 'Deleting…',
  failed: 'Could not delete.',
  snapshotNote:
    'An automatic snapshot of the project is taken first (“auto: …”). The owner can undo this by restoring that snapshot under Snapshots: frames, stock uses, client feedback and linked takes come back. Original files are never deleted.',
  kinds: {
    shots: {
      title: 'Delete shot {name}',
      body: 'The shot, its frames, its gear and its links are deleted. Takes stay, without a shot. The next shots of the part are renumbered.',
    },
    parts: {
      title: 'Delete part {name}',
      body: 'The part and its canvas node are deleted. The other parts keep their numbers.',
      bodyWithShots:
        'The part has {n} shots and they are deleted with it: their frames, gear and links. Takes stay, without a shot.',
    },
    locations: {
      title: 'Delete location {name}',
      body: 'The location is deleted. Shots that use it stay, without that location.',
    },
    permits: {
      title: 'Delete permit {name}',
      body: 'The permit is deleted. Shots that need it stay, without it.',
    },
    people: {
      title: 'Delete {name}',
      body: 'The person is deleted. The shots they appear in stay, without them.',
    },
    documents: {
      title: 'Delete text {name}',
      body: 'The text and its canvas node are deleted.',
    },
  },
};
