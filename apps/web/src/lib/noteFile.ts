// SPDX-License-Identifier: AGPL-3.0-or-later
// A .md or .txt file read in the browser into a new note. There is no PDF or Word extraction.

export const NOTE_FILE_MAX_BYTES = 200_000;
/** The API's title limit (the column is 300 characters). */
export const NOTE_TITLE_MAX = 300;
/** The API's body limit for by-id writes. */
export const NOTE_BODY_MAX = 500_000;
export const NOTE_FILE_ACCEPT = '.md,.txt';

export type NoteFileError = 'type' | 'size' | 'encoding' | 'empty';

export type NoteFile =
  | { ok: true; title: string; body: string }
  | { ok: false; error: NoteFileError };

/** The first Markdown heading, else the file name without its extension. */
export function noteTitle(body: string, fileName: string): string {
  const heading = /^ {0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$/m.exec(body)?.[1]?.trim();
  return (heading || fileName.replace(/\.(md|txt)$/i, '').trim()).slice(0, NOTE_TITLE_MAX);
}

/** `title`, or `title (2)`, `title (3)`… so that it is not one of `taken`. */
export function freeTitle(title: string, taken: readonly string[]): string {
  if (!taken.includes(title)) return title;
  for (let n = 2; ; n++) {
    const suffix = ` (${n})`;
    const next = `${title.slice(0, NOTE_TITLE_MAX - suffix.length).trimEnd()}${suffix}`;
    if (!taken.includes(next)) return next;
  }
}

export async function readNoteFile(file: {
  name: string;
  size: number;
  arrayBuffer: () => Promise<ArrayBuffer>;
}): Promise<NoteFile> {
  if (!/\.(md|txt)$/i.test(file.name)) return { ok: false, error: 'type' };
  if (file.size > NOTE_FILE_MAX_BYTES) return { ok: false, error: 'size' };
  let body: string;
  try {
    // `fatal` refuses anything that is not UTF-8; the BOM is dropped by the decoder.
    body = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer());
  } catch {
    return { ok: false, error: 'encoding' };
  }
  if (body.includes('\0')) return { ok: false, error: 'encoding' };
  body = body.replace(/\r\n?/g, '\n').trim();
  if (!body) return { ok: false, error: 'empty' };
  return { ok: true, title: noteTitle(body, file.name) || file.name, body };
}
