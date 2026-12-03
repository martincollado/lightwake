// SPDX-License-Identifier: AGPL-3.0-or-later
//
// The protocol between the popup (a view) and the background worker (the only owner of tokens
// and uploads). Everything is JSON: images travel as data URLs.

import type { CaptureResult, Me, Targets } from './api';
import type { AuthResult } from './auth';
import type { Pending } from './store';

export type Request =
  | { type: 'status' }
  | { type: 'connect'; instance: string }
  | { type: 'disconnect' }
  | { type: 'targets'; projectId?: string }
  | {
      type: 'capture';
      input: {
        url: string | null;
        title: string | null;
        selection: string | null;
        note: string | null;
        imageDataUrl: string | null;
        projectId: string | null;
        shotId: string | null;
        idempotencyKey: string;
      };
    }
  | { type: 'me' }
  | { type: 'undo'; referenceId: string }
  | { type: 'take-pending' }
  | { type: 'screenshot' };

export interface Status {
  connected: boolean;
  instance: string;
  authResult: AuthResult | null;
}

export type ErrorCode =
  | 'not_connected'
  | 'network'
  | 'rate_limited'
  | 'forbidden'
  | 'target_missing'
  | 'too_large'
  | 'unsupported_image'
  | 'invalid'
  | 'conflict'
  | 'gone'
  | 'undo_expired'
  | 'server'
  | 'unreachable'
  | 'not_lightwake'
  | 'denied'
  | 'permission'
  | 'unknown';

export type Reply<T> = { ok: true; data: T } | { ok: false; error: ErrorCode; retryAfter?: number };

export interface Replies {
  status: Status;
  connect: null;
  disconnect: null;
  targets: Targets;
  capture: CaptureResult;
  me: Me;
  undo: null;
  'take-pending': Pending | null;
  screenshot: string;
}
