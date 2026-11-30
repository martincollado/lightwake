// SPDX-License-Identifier: AGPL-3.0-or-later

import { browser } from 'wxt/browser';
import type { ErrorCode, Replies, Reply, Request } from '../../src/lib/messages';

export class RpcError extends Error {
  constructor(
    readonly code: ErrorCode,
    readonly retryAfter?: number,
  ) {
    super(code);
    this.name = 'RpcError';
  }
}

/** Asks the background worker. Resolves with the data or throws an `RpcError`. */
export async function send<K extends Request['type']>(
  request: Extract<Request, { type: K }>,
): Promise<Replies[K]> {
  let reply: Reply<Replies[K]> | undefined;
  try {
    reply = (await browser.runtime.sendMessage(request)) as Reply<Replies[K]> | undefined;
  } catch {
    throw new RpcError('unknown');
  }
  if (!reply) throw new RpcError('unknown');
  if (!reply.ok) throw new RpcError(reply.error, reply.retryAfter);
  return reply.data;
}
