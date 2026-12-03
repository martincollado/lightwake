// SPDX-License-Identifier: AGPL-3.0-or-later
// Phones have no cursors (ADR-052, Pen M101): a card at the top says an agent is working, «De Lucía ·
// comprobando permisos de 3 planos», and a chevron opens the people list.
import { ChevronDown, Sparkles } from 'lucide-react';
import { useId, useState } from 'react';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import type { LivePeer } from '../../lib/live.ts';
import {
  agentIdle,
  agentsOf,
  behalfFirstName,
  lowerFirst,
  presenceVar,
} from '../../lib/presence.ts';
import PeopleList from './PeopleList.tsx';
import { useNow } from './useLive.ts';

export default function AgentNotice({
  me,
  peers,
  copy,
  pageLabel,
  className = '',
}: {
  me: LivePeer | null;
  peers: readonly LivePeer[];
  copy: Messages['live']['presence'];
  pageLabel: (page: string) => string | undefined;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const agents = agentsOf(peers);
  const now = useNow(agents.length > 0, 5000);
  // the most recent agent that is still working; nothing to say when they are all waiting
  const working = agents
    .filter((p) => !agentIdle(p, now))
    .sort((a, b) => (b.activityAt ?? 0) - (a.activityAt ?? 0))[0];
  if (!working) return null;
  const who = behalfFirstName(working);
  const what = lowerFirst(working.state.activity?.label ?? '');
  const line = who
    ? fmt(copy.agent.noticeLine, { behalf: who, what })
    : fmt(copy.agent.noticeNoBehalf, { what });
  return (
    <div
      data-testid="agent-notice"
      role="status"
      className={`border-border bg-surface rounded-lg border md:hidden ${className}`}
      style={{ borderColor: presenceVar(working.color) }}
    >
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        title={copy.agent.noticeOpen}
        onClick={() => setOpen((v) => !v)}
        className="focus-visible:ring-accent flex w-full items-center gap-3 rounded-lg p-3 text-left outline-none focus-visible:ring-2"
      >
        <span
          aria-hidden="true"
          className="flex size-8 shrink-0 items-center justify-center"
          style={{
            borderRadius: 8,
            background: presenceVar(working.color),
            color: 'var(--presence-fg)',
          }}
        >
          <Sparkles className="size-4" />
        </span>
        <span className="flex min-w-0 flex-1 flex-col">
          <span className="truncate text-sm font-semibold">
            {fmt(copy.agent.noticeTitle, { name: working.name })}
          </span>
          <span className="text-fg-muted truncate text-xs">{line}</span>
        </span>
        <ChevronDown
          className={`text-fg-muted size-4 shrink-0 ${open ? 'rotate-180' : ''}`}
          aria-hidden="true"
        />
      </button>
      {open ? (
        <div id={panelId} className="border-border border-t p-2" data-testid="agent-notice-list">
          <PeopleList me={me} peers={peers} copy={copy} pageLabel={pageLabel} now={now} />
        </div>
      ) : null}
    </div>
  );
}
