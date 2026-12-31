// SPDX-License-Identifier: AGPL-3.0-or-later
// Why a save without a button failed, in the words of the catalogue.
import { ApiError } from './api.ts';
import type { Messages } from './i18n/index.ts';

export const describeSave =
  (errors: Messages['errors'], fallback: string, conflict?: string) =>
  (error: unknown): string => {
    if (!(error instanceof ApiError)) return fallback;
    if (conflict && error.status === 409) return conflict;
    return errors[error.kind] ?? fallback;
  };
