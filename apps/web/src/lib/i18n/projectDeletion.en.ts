// SPDX-License-Identifier: AGPL-3.0-or-later
import type { projectDeletionEs } from './projectDeletion.es.ts';

export const projectDeletionEn: typeof projectDeletionEs = {
  section: 'Archive or delete',
  menu: 'More actions for “{title}”',
  settings: 'Project settings',
  archive: 'Archive',
  archiving: 'Archiving…',
  archiveTitle: 'Archive the project',
  archiveBody:
    'It leaves your list and does not count towards your plan. Nothing is lost: recover it any time from Projects › Archived.',
  recover: 'Recover',
  recovering: 'Recovering…',
  recoverTitle: 'Recover the project',
  recoverBody: 'It is archived. Recovering it puts it back on your list just as it was.',
  archivedToast: '“{title}” is archived.',
  undo: 'Undo',
  archivedToday: 'Archived today',
  archivedOn: 'Archived on {date}',
  archivedNote:
    'Archived projects do not count towards your plan. A recovered one comes back just as it was.',
  planFull:
    'Your plan already has all the active projects it allows. Archive or delete another one to recover this one.',
  deleteTitle: 'Delete the project',
  deleteBody:
    'It is deleted at once, with everything in it, and cannot be undone. Only the owner of the workspace can do it.',
  deleteOpen: 'Delete project…',
  ownerOnly: 'You can archive this project. Only the owner of the workspace can delete it.',
  dialogTitle: 'Delete “{title}”?',
  checking: 'Checking what would be deleted…',
  checkFailed: 'We could not check what is in it.',
  goes: {
    line: 'This deletes {list}.',
    shotsWithFrames: { one: 'its shot with its frames', other: 'its {n} shots with their frames' },
    shots: { one: 'its shot', other: 'its {n} shots' },
    script: 'the script',
    voices: 'the voices',
    montage: 'the edit',
    permits: 'the permits',
    people: 'the people',
    files: { one: '{n} file', other: '{n} files' },
    empty: 'It is still empty: only the project itself is deleted.',
  },
  shareStops: {
    one: 'The link you shared with the client stops working.',
    other: 'The {n} links you shared stop working.',
  },
  stays:
    'The places in “My places”, the gear and the narrators stay in your workspace. What was spent on AI still counts in its month.',
  insteadArchive: 'Just want it off the list? Archive it and you can recover it.',
  confirmLabel: 'Type {title} to confirm',
  confirm: 'Delete forever',
  deleting: 'Deleting…',
  generating: {
    one: '{n} frame or voice is being generated in this project. Wait for it to finish before deleting: it is already paid for.',
    other:
      '{n} frames or voices are being generated in this project. Wait for them to finish before deleting: they are already paid for.',
  },
  seeGenerating: 'See what is being generated',
  failed: 'Nothing was deleted. Check your connection and try again.',
  unsure:
    'We do not know whether it was deleted: the connection was lost. Try again and we will tell you if it is already gone.',
  retry: 'Try again',
  goneTitle: 'This project no longer exists',
  goneBody: 'The owner of the workspace deleted it.',
  goToProjects: 'Go to Projects',
};
