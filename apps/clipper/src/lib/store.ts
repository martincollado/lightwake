// SPDX-License-Identifier: AGPL-3.0-or-later

/** The slice of `storage.local` / `storage.session` this extension uses, so tests can fake it. */
export interface KeyValue {
  get<T>(key: string): Promise<T | undefined>;
  set(key: string, value: unknown): Promise<void>;
  remove(key: string): Promise<void>;
}

export function memoryStore(): KeyValue & { dump(): Record<string, unknown> } {
  const data = new Map<string, unknown>();
  return {
    async get<T>(key: string) {
      return data.has(key) ? (structuredClone(data.get(key)) as T) : undefined;
    },
    async set(key, value) {
      data.set(key, structuredClone(value));
    },
    async remove(key) {
      data.delete(key);
    },
    dump: () => Object.fromEntries(data),
  };
}

/** Keys. Tokens live in `local` only (never `sync`: a refresh token must not leave the machine). */
export const KEYS = {
  grant: 'grant',
  settings: 'settings',
  flow: 'flow',
  pending: 'pending',
  authResult: 'authResult',
  connectIntent: 'connectIntent',
} as const;

/** The issued client and tokens for one instance. Never logged. */
export interface Grant {
  instance: string;
  issuer: string;
  clientId: string;
  redirectUri: string;
  tokenEndpoint: string;
  revocationEndpoint: string | null;
  /** Empty after a refresh failed or a disconnect: the client stays registered. */
  accessToken: string;
  accessExpiresAt: number;
  refreshToken: string;
}

export interface Destination {
  kind: 'inbox' | 'project' | 'shot';
  projectId: string | null;
  projectTitle: string | null;
  shotId: string | null;
  shotCode: string | null;
}

export const INBOX: Destination = {
  kind: 'inbox',
  projectId: null,
  projectTitle: null,
  shotId: null,
  shotCode: null,
};

export interface Settings {
  instance: string;
  lastDestination: Destination;
  /** The connected person's name, for the account button's initials (shown before `me` answers). */
  accountName?: string | null;
}

/** A sign-in in progress, kept in `storage.session`: the worker may be killed under it. */
export interface Flow {
  instance: string;
  state: string;
  verifier: string;
  tabId: number | null;
  startedAt: number;
}

/** What a context-menu click handed to the popup. */
export interface Pending {
  kind: 'image' | 'selection';
  srcUrl: string | null;
  selection: string | null;
  pageUrl: string | null;
  title: string | null;
  at: number;
}
