// SPDX-License-Identifier: AGPL-3.0-or-later
// Editing an existing row without a Save button. Each changed field is saved by itself: at once for
// a choice, after a pause or on blur for text. The save carries the revision the screen read
// (ADR-038 §3); a 409 stale stops it until the person chooses, so nothing is overwritten and nothing
// typed is lost. `Autosave` is the logic, without React; `useAutosave` binds it to a component.
import { useEffect, useState, useSyncExternalStore } from 'react';
import { staleFrom } from './stale.ts';

export const AUTOSAVE_DELAY = 800;

export type AutosaveStatus = 'idle' | 'pending' | 'saving' | 'saved' | 'error' | 'stale';

export interface AutosaveState<D> {
  draft: D;
  status: AutosaveStatus;
  /** Why the last save failed; the fields stay pending until «Retry» or the next change. */
  error: string | null;
  /** Fields whose text cannot be saved as it is, with the reason. */
  invalid: Partial<Record<keyof D, string>>;
}

export interface AutosaveOptions<D, Row, Patch> {
  row: Row;
  draftOf: (row: Row) => D;
  /** What changing `field` to what the draft says means against `row`; an empty patch is no save. */
  patchOf: (
    field: keyof D,
    draft: D,
    row: Row,
  ) => { ok: true; patch: Patch } | { ok: false; message: string };
  revisionOf: (row: Row) => string | undefined;
  save: (patch: Patch & { expected_updated_at?: string }) => Promise<Row>;
  /** The row as it is now, for «use theirs». */
  reload: () => Promise<Row>;
  describe: (error: unknown) => string;
  onSaved?: (row: Row) => void;
  delay?: number;
}

export class Autosave<D extends object, Row, Patch extends object> {
  private state: AutosaveState<D>;
  private row: Row;
  private revision: string | undefined;
  private staleRevision: string | undefined;
  private readonly pending = new Set<keyof D>();
  private timer: ReturnType<typeof setTimeout> | null = null;
  private running: Promise<void> | null = null;
  private readonly listeners = new Set<() => void>();

  constructor(private options: AutosaveOptions<D, Row, Patch>) {
    this.row = options.row;
    this.revision = options.revisionOf(options.row);
    this.state = { draft: options.draftOf(options.row), status: 'idle', error: null, invalid: {} };
  }

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  snapshot = (): AutosaveState<D> => this.state;

  /** The callbacks of the latest render (the row given at the start is kept). */
  update(options: AutosaveOptions<D, Row, Patch>) {
    this.options = options;
  }

  /** Something typed that the server does not have. */
  get dirty(): boolean {
    return this.pending.size > 0 || Object.keys(this.state.invalid).length > 0;
  }

  private emit(next: Partial<AutosaveState<D>>) {
    this.state = { ...this.state, ...next };
    for (const listener of this.listeners) listener();
  }

  /** What the stored row says, in the shape of the draft. */
  get base(): D {
    return this.options.draftOf(this.row);
  }

  /** The fields changed here that the server does not have yet. */
  get mine(): (keyof D)[] {
    return [...this.pending];
  }

  /**
   * `now` for a choice (a select, a toggle); text waits for a pause or a `flush` on blur. `'blur'`
   * waits for the `flush` alone: for text that must not be saved half-typed (a name others see).
   */
  set<K extends keyof D>(field: K, value: D[K], now: boolean | 'blur' = false) {
    if (this.state.draft[field] === value) return;
    const invalid = { ...this.state.invalid };
    delete invalid[field];
    this.pending.add(field);
    this.emit({
      draft: { ...this.state.draft, [field]: value },
      invalid,
      ...(this.state.status === 'stale'
        ? {}
        : { status: this.running ? 'saving' : 'pending', error: null }),
    });
    this.clearTimer();
    if (now === 'blur') return;
    if (now) void this.flush();
    else this.timer = setTimeout(() => void this.flush(), this.options.delay ?? AUTOSAVE_DELAY);
  }

  private clearTimer() {
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
  }

  /** Saves what is waiting. True when the server has everything on screen. */
  flush = async (): Promise<boolean> => {
    this.clearTimer();
    if (!this.running && this.pending.size > 0 && this.state.status !== 'stale') {
      this.running = this.run().finally(() => {
        this.running = null;
      });
    }
    await this.running;
    return !this.dirty;
  };

  private async run() {
    while (this.pending.size > 0) {
      const sent = this.state.draft;
      const fields: (keyof D)[] = [];
      const invalid = { ...this.state.invalid } as Record<PropertyKey, string>;
      let patch = {} as Patch;
      for (const field of [...this.pending]) {
        const made = this.options.patchOf(field, sent, this.row);
        if (!made.ok) {
          invalid[field] = made.message;
          this.pending.delete(field);
        } else if (Object.keys(made.patch).length === 0) this.pending.delete(field);
        else {
          fields.push(field);
          patch = { ...patch, ...made.patch };
        }
      }
      this.emit({ invalid: invalid as AutosaveState<D>['invalid'] });
      if (fields.length === 0) break;
      this.emit({ status: 'saving', error: null });
      try {
        const expected = this.revision;
        this.row = await this.options.save(
          expected ? { ...patch, expected_updated_at: expected } : patch,
        );
        this.revision = this.options.revisionOf(this.row);
        for (const field of fields) {
          if (this.state.draft[field] === sent[field]) this.pending.delete(field);
        }
        this.options.onSaved?.(this.row);
      } catch (error) {
        const stale = staleFrom(error);
        if (stale) {
          this.staleRevision = stale.updatedAt ?? undefined;
          this.emit({ status: 'stale', error: null });
        } else this.emit({ status: 'error', error: this.options.describe(error) });
        return;
      }
    }
    // Back to what was stored, or only unsaveable text left: nothing is being saved.
    const invalid = Object.keys(this.state.invalid).length > 0;
    this.emit({ status: invalid || this.state.status !== 'saving' ? 'idle' : 'saved' });
  }

  retry = () => this.flush();

  /**
   * The same row, read again because something else on the screen wrote it: untouched fields show
   * the new values. The revision moves with it only while nobody else touched a field that is
   * waiting here; otherwise the next save answers «stale» instead of overwriting.
   */
  adopt(row: Row) {
    if (row === this.row || this.state.status === 'stale') return;
    const before = this.base;
    const after = this.options.draftOf(row);
    const clash = [...this.pending].some(
      (field) => JSON.stringify(before[field]) !== JSON.stringify(after[field]),
    );
    this.take(row, clash ? this.revision : this.options.revisionOf(row), []);
  }

  /**
   * After a stale answer that was resolved field by field: stand on `row`, give up the fields in
   * `drop` and save what is left of mine, plus the values in `put` (their change, taken back).
   */
  rebase(row: Row, revision: string | undefined, drop: (keyof D)[] = [], put: Partial<D> = {}) {
    this.take(row, revision, drop);
    for (const field of Object.keys(put) as (keyof D)[]) this.pending.add(field);
    this.emit({ draft: { ...this.state.draft, ...put } });
    this.emit({ status: this.pending.size > 0 ? 'pending' : 'idle', error: null });
    return this.flush();
  }

  private take(row: Row, revision: string | undefined, drop: (keyof D)[]) {
    this.row = row;
    this.revision = revision;
    for (const field of drop) this.pending.delete(field);
    const next = this.options.draftOf(row);
    const invalid = { ...this.state.invalid };
    for (const field of drop) delete invalid[field];
    for (const field of Object.keys(next as object) as (keyof D)[]) {
      if (this.pending.has(field) || field in invalid) next[field] = this.state.draft[field];
    }
    this.emit({ draft: next, invalid });
  }

  /** Gives up what is waiting: the screen goes back to the stored row. */
  discard() {
    this.clearTimer();
    this.pending.clear();
    this.emit({ draft: this.base, status: 'idle', error: null, invalid: {} });
  }

  /** After a stale answer: save my fields over the row as it is now. Only they are sent. */
  keepMine = () => {
    if (this.state.status !== 'stale') return Promise.resolve(false);
    this.revision = this.staleRevision;
    this.emit({ status: 'pending' });
    return this.flush();
  };

  /** After a stale answer, or to give up a failed save: the screen shows the stored row again. */
  takeTheirs = async () => {
    this.clearTimer();
    try {
      const row = await this.options.reload();
      this.row = row;
      this.revision = this.options.revisionOf(row);
      this.pending.clear();
      this.emit({ draft: this.options.draftOf(row), status: 'idle', error: null, invalid: {} });
      this.options.onSaved?.(row);
    } catch (error) {
      this.emit({ error: this.options.describe(error) });
    }
  };
}

/**
 * One row per component instance: give the component a `key` with the row's id. Pending text is
 * saved when the component leaves or the page is hidden, and the browser asks before closing while
 * something is unsaved.
 */
export function useAutosave<D extends object, Row, Patch extends object>(
  options: AutosaveOptions<D, Row, Patch>,
) {
  const [controller] = useState(() => new Autosave(options));
  controller.update(options);
  const state = useSyncExternalStore(
    controller.subscribe,
    controller.snapshot,
    controller.snapshot,
  );

  useEffect(() => {
    const hide = () => void controller.flush();
    const leave = (event: BeforeUnloadEvent) => {
      if (!controller.dirty) return;
      void controller.flush();
      event.preventDefault();
    };
    // A phone often hides a tab and drops it without ever saying it is leaving.
    const hidden = () => {
      if (document.visibilityState === 'hidden') hide();
    };
    document.addEventListener('visibilitychange', hidden);
    window.addEventListener('pagehide', hide);
    window.addEventListener('beforeunload', leave);
    return () => {
      document.removeEventListener('visibilitychange', hidden);
      window.removeEventListener('pagehide', hide);
      window.removeEventListener('beforeunload', leave);
      void controller.flush();
    };
  }, [controller]);

  return { ...state, controller };
}
