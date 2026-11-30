// SPDX-License-Identifier: AGPL-3.0-or-later
// E16 · Open exports: JSON Canvas and OpenTimelineIO. English block; the shape comes from
// openExports.es.ts so a missing key fails the build.
import type { openExportsEs } from './openExports.es.ts';

export const openExportsEn: typeof openExportsEs = {
  title: 'Open formats',
  intro:
    'Two copies to take the project into other tools. They are built on the spot from the current data and are not stored.',
  canvas: {
    title: 'Canvas (JSON Canvas)',
    body: 'The canvas as a .canvas file, which Obsidian and other readers open: shots are notes with code, what and reality, parts are groups and images point at assets/<id>. It is only the layout; the data stays in the project.',
    download: 'Download .canvas',
  },
  otio: {
    title: 'Edit (OpenTimelineIO)',
    body: 'The animatic as an .otio file for DaVinci Resolve and other editors: a video track with the shots and audio tracks for voice, music and sounds, at the project frame rate. Media is linked by name.',
    download: 'Download .otio',
  },
};
