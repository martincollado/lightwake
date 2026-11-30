// SPDX-License-Identifier: AGPL-3.0-or-later
// NDJSON reader for the browser: one JSON event per line over a response body. It survives a chunk
// cut in the middle of a line or of a UTF-8 character (the decoder keeps loose bytes between
// chunks), skips blank or non-JSON lines and NEVER throws: every read failure ends in the
// returned status. Adapted from the owner's Hovercue studio (ADR-025 §6).

export type NdjsonEnd = 'ended' | 'aborted' | 'error';

/**
 * Reads `body` to the end and calls `onEvent` with every line that parses as JSON. An aborted
 * `signal` cancels the read (frees the connection) and returns `aborted`. A network error midway
 * returns `error`. If `onEvent` throws, reading stops and `error` is returned.
 */
export async function readNdjson(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: unknown) => void,
  signal?: AbortSignal,
): Promise<NdjsonEnd> {
  const reader = body.getReader();
  const decoder = new TextDecoder('utf-8');
  let pending = '';
  const onAbort = () => {
    void reader.cancel().catch(() => {});
  };
  if (signal?.aborted) {
    onAbort();
    return 'aborted';
  }
  signal?.addEventListener('abort', onAbort, { once: true });

  const emit = (line: string): boolean => {
    const text = line.trim();
    if (!text) return true;
    let value: unknown;
    try {
      value = JSON.parse(text);
    } catch {
      return true; // Unreadable line: ignored, the rest still counts.
    }
    try {
      onEvent(value);
    } catch {
      return false;
    }
    return true;
  };

  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (signal?.aborted) return 'aborted';
      if (done) break;
      pending += decoder.decode(value, { stream: true });
      let newline = pending.indexOf('\n');
      while (newline >= 0) {
        const line = pending.slice(0, newline);
        pending = pending.slice(newline + 1);
        if (!emit(line)) {
          void reader.cancel().catch(() => {});
          return 'error';
        }
        newline = pending.indexOf('\n');
      }
    }
    pending += decoder.decode();
    return emit(pending) ? 'ended' : 'error';
  } catch {
    return signal?.aborted ? 'aborted' : 'error';
  } finally {
    signal?.removeEventListener('abort', onAbort);
  }
}
