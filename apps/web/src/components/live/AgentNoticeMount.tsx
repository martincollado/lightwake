// SPDX-License-Identifier: AGPL-3.0-or-later
// The phone's agent notice (ADR-052, Pen M101) as an island of its own: below md the live bar sits in
// the «more» menu (or is not drawn at all on the board), so the card needs its own place at the top.
import type { Messages } from '../../lib/i18n/index.ts';
import AgentNotice from './AgentNotice.tsx';
import { useLive } from './useLive.ts';

export default function AgentNoticeMount({
  slug,
  copy,
  nav,
  className = '',
}: {
  slug: string;
  copy: Messages['live'];
  /** Names of the screens (`nav.*`). */
  nav: Record<string, string>;
  className?: string;
}) {
  const { live } = useLive(slug);
  if (live.status !== 'open') return null;
  return (
    <AgentNotice
      me={live.you}
      peers={live.peers}
      copy={copy.presence}
      pageLabel={(key) => nav[key]}
      className={className}
    />
  );
}
