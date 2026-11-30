// SPDX-License-Identifier: AGPL-3.0-or-later
// The threads of a project for the islands that show them (canvas, panel, sheets): loaded once,
// refreshed silently when anyone changes a thread (live `comments` event), and the actions that
// change one write the answer back into the list so the window never waits for a reload.
import { useCallback, useEffect, useMemo, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import type { AnchorKind, Candidate, ThreadOut } from '../../lib/collab.ts';
import { useLiveRefresh } from '../live/useLive.ts';
import { loadCandidates } from './shared.ts';

export interface ThreadsApi {
  threads: ThreadOut[];
  people: Candidate[];
  loading: boolean;
  error: boolean;
  reload: () => Promise<void>;
  create: (input: {
    anchor_kind: AnchorKind;
    body: string;
    target_ref?: string;
    field?: string;
    canvas_x?: number;
    canvas_y?: number;
  }) => Promise<ThreadOut>;
  reply: (id: string, body: string) => Promise<ThreadOut>;
  resolve: (id: string) => Promise<ThreadOut>;
  reopen: (id: string) => Promise<ThreadOut>;
  /** Opening a thread reads its mention and reply notifications. */
  open: (id: string) => Promise<ThreadOut>;
}

export function useThreads(
  slug: string,
  filter: { anchor_kind?: AnchorKind; target_ref?: string } = {},
): ThreadsApi {
  const api = useMemo(() => browserApi(), []);
  const [threads, setThreads] = useState<ThreadOut[]>([]);
  const [people, setPeople] = useState<Candidate[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const kind = filter.anchor_kind ?? '';
  const ref = filter.target_ref ?? '';

  const reload = useCallback(async () => {
    try {
      const list = await api.threads(slug, { anchor_kind: kind, target_ref: ref });
      setThreads(list);
      setError(false);
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }, [api, slug, kind, ref]);

  useEffect(() => {
    void reload();
    loadCandidates(() => api.projectAccess(slug))
      .then(setPeople)
      .catch(() => setPeople([]));
  }, [api, slug, reload]);

  useLiveRefresh(slug, ['comments'], () => void reload());

  const put = useCallback((next: ThreadOut) => {
    setThreads((cur) => {
      const known = cur.some((t) => t.id === next.id);
      const merged = known
        ? cur.map((t) => (t.id === next.id ? { ...t, ...next, unread: false } : t))
        : [next, ...cur];
      return merged.sort((a, b) => b.updated_at.localeCompare(a.updated_at));
    });
    return next;
  }, []);

  return {
    threads,
    people,
    loading,
    error,
    reload,
    create: async (input) => put(await api.createThread(slug, input)),
    reply: async (id, body) => put(await api.replyToThread(slug, id, body)),
    resolve: async (id) => put(await api.resolveThread(slug, id)),
    reopen: async (id) => put(await api.reopenThread(slug, id)),
    open: async (id) => put(await api.getThread(slug, id)),
  };
}
