// SPDX-License-Identifier: AGPL-3.0-or-later
// Voice studio · the take vault (spec §7.2, §7.5). While a take is recorded, its PCM goes to the
// origin private file system (OPFS) from a worker, with a sidecar JSON that says where it goes.
// A take leaves the vault only when the API has its asset with the same sha256. If the tab closes
// or the upload fails, the reader offers it again on the next visit.
import { WAV_HEADER_BYTES, wavDataBytes, wavHeader24 } from './wav.ts';

/** What is needed to send a take again, without the page that recorded it. */
export interface VaultMeta {
  id: string;
  slug: string;
  /** The cue's stable id: its code ("V7.2") changes when the pautado changes. */
  cueId: string;
  cueCode: string;
  takeNumber: number;
  name: string;
  createdAt: string;
  sampleRate: number;
  /** Seconds the file must reach to hold any voice (pre-roll up to the entry TCR). */
  minS: number;
  state: 'recording' | 'done';
  /** The take body without `asset_id`; written at the first block, so a crash can still place it. */
  body?: Record<string, unknown>;
  /** Set once the WAV is uploaded: a retry does not upload it twice. */
  assetId?: string;
  assetSha256?: string;
}

export interface VaultEntry {
  meta: VaultMeta;
  wav: Blob;
  durationS: number;
}

export type RecoveryVerdict = 'offer' | 'discard';

/** A take is worth offering when it reached the entry TCR and knows where it goes. */
export function recoveryVerdict(meta: VaultMeta, fileBytes: number): RecoveryVerdict {
  if (!meta.body) return 'discard';
  const seconds = wavDataBytes(fileBytes) / 3 / meta.sampleRate;
  return seconds >= meta.minS ? 'offer' : 'discard';
}

/** Hex sha256 of a blob, to compare with the asset the API stored. */
export async function sha256Hex(blob: Blob): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', await blob.arrayBuffer());
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('');
}

// ── Browser side ────────────────────────────────────────────────────────────────

const DIR = 'studio-takes';

export interface Vault {
  /** Starts a file; false when this browser cannot keep takes (no OPFS sync access). */
  begin(meta: VaultMeta): boolean;
  write(id: string, samples: Float32Array): void;
  saveMeta(meta: VaultMeta): Promise<void>;
  finish(meta: VaultMeta): Promise<void>;
  remove(id: string): Promise<void>;
  list(slug: string): Promise<VaultEntry[]>;
}

let shared: Promise<Vault | null> | null = null;

/** The page's vault, or null where OPFS is not there (old browsers, some private modes). */
export function openVault(): Promise<Vault | null> {
  if (shared) return shared;
  shared = (async () => {
    if (typeof Worker === 'undefined' || typeof navigator === 'undefined') return null;
    if (typeof navigator.storage?.getDirectory !== 'function') return null;
    let worker: Worker;
    try {
      worker = new Worker(new URL('./vault.worker.ts', import.meta.url), { type: 'module' });
    } catch {
      return null;
    }
    const waiting = new Map<number, (ok: boolean) => void>();
    let seq = 0;
    const ok = await new Promise<boolean>((resolve) => {
      const timer = setTimeout(() => resolve(false), 3000);
      worker.onmessage = (e: MessageEvent) => {
        const d = e.data as { type: string; ok: boolean; seq?: number };
        if (d.type === 'probe') {
          clearTimeout(timer);
          resolve(d.ok);
        } else if (d.type === 'done' && d.seq !== undefined) {
          waiting.get(d.seq)?.(d.ok);
          waiting.delete(d.seq);
        }
      };
      worker.onerror = () => resolve(false);
      worker.postMessage({ type: 'probe' });
    });
    if (!ok) {
      worker.terminate();
      return null;
    }
    const ask = (msg: Record<string, unknown>) =>
      new Promise<boolean>((resolve) => {
        seq += 1;
        waiting.set(seq, resolve);
        worker.postMessage({ ...msg, seq });
      });
    const dir = async () =>
      (await navigator.storage.getDirectory()).getDirectoryHandle(DIR, { create: true });
    const vault: Vault = {
      begin(meta) {
        worker.postMessage({ type: 'open', id: meta.id, sampleRate: meta.sampleRate });
        void ask({ type: 'meta', id: meta.id, json: JSON.stringify(meta) });
        return true;
      },
      write(id, samples) {
        const copy = samples.slice();
        worker.postMessage({ type: 'write', id, samples: copy }, [copy.buffer]);
      },
      async saveMeta(meta) {
        await ask({ type: 'meta', id: meta.id, json: JSON.stringify(meta) });
      },
      async finish(meta) {
        await ask({ type: 'close', id: meta.id });
        await ask({ type: 'meta', id: meta.id, json: JSON.stringify(meta) });
      },
      async remove(id) {
        const d = await dir();
        for (const name of [`${id}.wav`, `${id}.json`]) {
          await d.removeEntry(name).catch(() => undefined);
        }
      },
      async list(slug) {
        const d = await dir();
        const out: VaultEntry[] = [];
        const names: string[] = [];
        for await (const [name] of (
          d as FileSystemDirectoryHandle & {
            entries(): AsyncIterable<[string, FileSystemHandle]>;
          }
        ).entries()) {
          if (name.endsWith('.json')) names.push(name);
        }
        for (const name of names) {
          const id = name.slice(0, -'.json'.length);
          try {
            const meta = JSON.parse(
              await (await (await d.getFileHandle(name)).getFile()).text(),
            ) as VaultMeta;
            if (meta.slug !== slug) continue;
            const file = await (await d.getFileHandle(`${id}.wav`)).getFile();
            if (recoveryVerdict(meta, file.size) === 'discard') {
              if (meta.state === 'done' || !isLive(id)) await vault.remove(id);
              continue;
            }
            const data = wavDataBytes(file.size);
            // the header may lag behind the samples after a crash: rebuild it from the length
            const wav = new Blob(
              [
                wavHeader24(data, meta.sampleRate),
                file.slice(WAV_HEADER_BYTES, WAV_HEADER_BYTES + data),
              ],
              { type: 'audio/wav' },
            );
            out.push({ meta, wav, durationS: data / 3 / meta.sampleRate });
          } catch {
            // a half-written pair: leave it, the next visit may read it
          }
        }
        return out
          .filter((e) => !isLive(e.meta.id))
          .sort((a, b) => a.meta.createdAt.localeCompare(b.meta.createdAt));
      },
    };
    return vault;
  })();
  return shared;
}

// Takes this page is recording right now are not "unsent" yet.
const live = new Set<string>();
export const markLive = (id: string, on: boolean) => (on ? live.add(id) : live.delete(id));
const isLive = (id: string) => live.has(id);
