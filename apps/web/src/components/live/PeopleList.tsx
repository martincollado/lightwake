// SPDX-License-Identifier: AGPL-3.0-or-later
// The rows of «Ahora en el proyecto»: you first, then the agents (ADR-052), then the other people,
// each with what they are doing and, on the canvas, «Seguir». Used by the avatar stack's panel on
// wide screens and by the notice card on a phone.
import { Eye, EyeOff } from 'lucide-react';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import type { LivePeer } from '../../lib/live.ts';
import {
  activityOf,
  agentIdle,
  agentLine,
  describeActivity,
  followKey,
  isAgent,
  presenceVar,
  roster,
} from '../../lib/presence.ts';
import { AgentAvatar } from './AgentAvatar.tsx';
import { PresenceAvatar } from './PresenceAvatar.tsx';

export default function PeopleList({
  me,
  peers,
  copy,
  pageLabel,
  canFollow = false,
  following = null,
  onFollow,
  now,
}: {
  me: LivePeer | null;
  peers: readonly LivePeer[];
  copy: Messages['live']['presence'];
  pageLabel: (page: string) => string | undefined;
  canFollow?: boolean;
  /** A `followKey`: a person's user or an agent's peer id. */
  following?: string | null;
  /** Called with the key to follow, or null to stop. */
  onFollow?: (key: string | null) => void;
  now: number;
}) {
  const everyone = roster(me, peers);
  return (
    <ul className="m-0 flex list-none flex-col p-0">
      {everyone.map((p) => {
        const agent = isAgent(p);
        const mine = !agent && p.user === me?.user;
        const key = followKey(p);
        const followed = following === key;
        const idle = agent && agentIdle(p, now);
        const line = agent
          ? agentLine(p, now, copy.agent)
          : describeActivity(activityOf(p), copy.activity, pageLabel);
        const hasView = agent
          ? (p.state.activity?.targets.length ?? 0) > 0
          : Boolean(p.state.viewport);
        const behalf = p.onBehalfOf?.name ?? null;
        return (
          <li
            key={p.peer}
            data-testid={agent ? 'presence-agent-row' : undefined}
            className="flex items-center gap-3 rounded-md px-2 py-2"
            style={
              agent
                ? { background: `color-mix(in srgb, ${presenceVar(p.color)} 8%, transparent)` }
                : undefined
            }
          >
            {agent ? (
              <AgentAvatar
                color={p.color}
                label={behalf ? fmt(copy.agent.avatarOf, { name: p.name, behalf }) : p.name}
              />
            ) : (
              <PresenceAvatar
                id={p.user}
                name={p.name}
                image={p.image}
                color={p.color}
                ring={mine ? 'var(--accent)' : undefined}
                label={fmt(copy.avatarOf, { name: p.name })}
              />
            )}
            <span className="flex min-w-0 flex-1 flex-col">
              <span className="truncate text-sm font-medium">
                {mine ? fmt(copy.youTag, { name: p.name }) : p.name}
                {agent && behalf ? (
                  <span className="text-fg-muted font-normal">
                    {' '}
                    {fmt(copy.agent.of, { name: behalf })}
                  </span>
                ) : null}
              </span>
              {line ? (
                <span className="text-fg-muted flex items-center gap-1.5 truncate text-xs">
                  {agent ? (
                    <span
                      aria-hidden="true"
                      data-testid="agent-dot"
                      className="size-1.5 shrink-0 rounded-full"
                      style={{
                        background: presenceVar(p.color),
                        opacity: idle ? 0.5 : 1,
                      }}
                    />
                  ) : null}
                  <span className="truncate">{line}</span>
                </span>
              ) : null}
            </span>
            {canFollow && !mine ? (
              <button
                type="button"
                aria-pressed={followed}
                aria-label={followed ? copy.unfollow : fmt(copy.followName, { name: p.name })}
                title={hasView ? undefined : agent ? copy.agent.noTarget : copy.noView}
                disabled={!hasView && !followed}
                onClick={() => onFollow?.(followed ? null : key)}
                className="border-control-border text-fg hover:bg-surface-2 focus-visible:ring-accent inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md border px-2.5 text-[0.8125rem] outline-none focus-visible:ring-2 disabled:opacity-50"
              >
                {followed ? (
                  <EyeOff className="size-4" aria-hidden="true" />
                ) : (
                  <Eye className="size-4" aria-hidden="true" />
                )}
                {followed ? copy.unfollow : copy.follow}
              </button>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}
