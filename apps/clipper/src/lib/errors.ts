// SPDX-License-Identifier: AGPL-3.0-or-later

import { ApiError } from './api';
import { NotConnectedError } from './auth';
import { ImageError } from './image';
import type { ErrorCode } from './messages';
import { OAuthError } from './oauth';

/** Maps what can go wrong to the small set of messages the popup has text for (ADR-044 section 5). */
export function toErrorCode(error: unknown): ErrorCode {
  if (error instanceof NotConnectedError) return 'not_connected';
  if (error instanceof ImageError) return error.code === 'too_large' ? 'too_large' : 'invalid';
  if (error instanceof ApiError) {
    if (error.status === 0) {
      if (error.code === 'network') return 'network';
      if (error.code === 'unsupported_image') return 'unsupported_image';
      return 'invalid';
    }
    if (error.code === 'undo_expired') return 'undo_expired';
    if (error.status === 401) return 'not_connected';
    if (error.status === 403) return 'forbidden';
    if (error.status === 404) return 'target_missing';
    if (error.status === 409) return 'conflict';
    if (error.status === 410) return 'gone';
    if (error.status === 413) return 'too_large';
    if (error.status === 422) return 'invalid';
    if (error.status === 429) return 'rate_limited';
    if (error.status >= 500) return 'server';
    return 'unknown';
  }
  if (error instanceof OAuthError) return oauthErrorCode(error.code);
  return 'unknown';
}

export function oauthErrorCode(code: string): ErrorCode {
  if (code === 'access_denied') return 'denied';
  if (code === 'unreachable') return 'unreachable';
  if (code === 'not_lightwake' || code === 'no_pkce' || code === 'foreign_endpoint') {
    return 'not_lightwake';
  }
  return 'unknown';
}
