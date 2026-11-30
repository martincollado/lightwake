// SPDX-License-Identifier: AGPL-3.0-or-later
// Voice studio · the take vault's writer (spec §7.2). Runs in a dedicated worker because
// `createSyncAccessHandle()` only exists there: the PCM of a take goes to the origin private file
// system while it is recorded, so a closed tab or a crash does not lose it.
import { pcm24, WAV_HEADER_BYTES, wavHeader24 } from './wav.ts';

export type VaultRequest =
  | { type: 'probe' }
  | { type: 'open'; id: string; sampleRate: number }
  | { type: 'write'; id: string; samples: Float32Array }
  | { type: 'meta'; id: string; json: string; seq: number }
  | { type: 'close'; id: string; seq: number };

export type VaultReply =
  | { type: 'probe'; ok: boolean }
  | { type: 'done'; seq: number; ok: boolean };

interface SyncHandle {
  write(data: BufferSource, opts?: { at?: number }): number;
  truncate(size: number): void;
  getSize(): number;
  flush(): void;
  close(): void;
}

interface Open {
  handle: SyncHandle;
  sampleRate: number;
  bytes: number;
  sinceFlush: number;
}

export const VAULT_DIR = 'studio-takes';
const open = new Map<string, Open>();
const ctx = self as unknown as {
  postMessage(m: VaultReply): void;
  onmessage: ((e: MessageEvent<VaultRequest>) => void) | null;
};

async function dir(): Promise<FileSystemDirectoryHandle> {
  const root = await navigator.storage.getDirectory();
  return root.getDirectoryHandle(VAULT_DIR, { create: true });
}

async function syncHandle(name: string): Promise<SyncHandle> {
  const file = await (await dir()).getFileHandle(name, { create: true });
  return (
    file as FileSystemFileHandle & { createSyncAccessHandle(): Promise<SyncHandle> }
  ).createSyncAccessHandle();
}

// Messages are handled one after another: a write never overtakes the open it belongs to.
let queue: Promise<void> = Promise.resolve();

async function handle(m: VaultRequest): Promise<void> {
  switch (m.type) {
    case 'probe': {
      let ok = false;
      try {
        ok =
          typeof navigator.storage?.getDirectory === 'function' &&
          'createSyncAccessHandle' in FileSystemFileHandle.prototype;
      } catch {
        ok = false;
      }
      ctx.postMessage({ type: 'probe', ok });
      return;
    }
    case 'open': {
      const handle = await syncHandle(`${m.id}.wav`);
      handle.truncate(0);
      handle.write(wavHeader24(0, m.sampleRate), { at: 0 });
      open.set(m.id, { handle, sampleRate: m.sampleRate, bytes: 0, sinceFlush: 0 });
      return;
    }
    case 'write': {
      const f = open.get(m.id);
      if (!f) return;
      const bytes = pcm24(m.samples);
      f.handle.write(bytes, { at: WAV_HEADER_BYTES + f.bytes });
      f.bytes += bytes.length;
      f.sinceFlush += m.samples.length;
      if (f.sinceFlush >= f.sampleRate) {
        // the header keeps the real size, so a crash leaves a file that plays up to here
        f.handle.write(wavHeader24(f.bytes, f.sampleRate), { at: 0 });
        f.handle.flush();
        f.sinceFlush = 0;
      }
      return;
    }
    case 'meta': {
      let ok = true;
      try {
        const h = await syncHandle(`${m.id}.json`);
        const data = new TextEncoder().encode(m.json);
        h.truncate(0);
        h.write(data, { at: 0 });
        h.flush();
        h.close();
      } catch {
        ok = false;
      }
      ctx.postMessage({ type: 'done', seq: m.seq, ok });
      return;
    }
    case 'close': {
      const f = open.get(m.id);
      if (f) {
        f.handle.write(wavHeader24(f.bytes, f.sampleRate), { at: 0 });
        f.handle.flush();
        f.handle.close();
        open.delete(m.id);
      }
      ctx.postMessage({ type: 'done', seq: m.seq, ok: f !== undefined });
      return;
    }
  }
}

ctx.onmessage = (e) => {
  queue = queue.then(() => handle(e.data)).catch(() => undefined);
};
