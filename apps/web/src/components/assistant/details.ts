// SPDX-License-Identifier: AGPL-3.0-or-later
// «Detalles de la respuesta»: what each person sees of an answer. Everyone in the project gets the
// specialist, the model, the tokens, the cost and the time; the trace id and the Lens link are the
// owner's only, and the API sends them to nobody else, so «no trace id» means «not yours to see».
import type { Message } from './assistantModel.ts';

export interface Details {
  model: string | null;
  tokens: number | null;
  /** USD, or null when the model has no price: said in words, never shown as zero. */
  cost: number | null;
  createdAt: string | null;
  /** The owner's only. */
  traceId: string | null;
  lensUrl: string | null;
}

export function detailsOf(message: Message): Details {
  return {
    model: message.model ?? null,
    tokens: message.tokens ?? null,
    cost: message.cost ?? null,
    createdAt: message.createdAt ?? null,
    traceId: message.traceId ?? null,
    lensUrl: message.lensUrl ?? null,
  };
}

/** `7f3a91c4…e2b0` for a 32-hex trace id. Short ones are shown whole. */
export function shortTrace(trace: string): string {
  return trace.length > 13 ? `${trace.slice(0, 8)}…${trace.slice(-4)}` : trace;
}

/** A link is opened only when it is an http(s) URL: a value from the API is never trusted blindly. */
export function safeUrl(url: string | null): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === 'https:' || parsed.protocol === 'http:' ? parsed.href : null;
  } catch {
    return null;
  }
}
