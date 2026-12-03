// SPDX-License-Identifier: AGPL-3.0-or-later
// An agent in the project (ADR-052, Pen E101): a square with radius 8 in the colour of the person it
// acts for and a sparkles mark, instead of the round initials of a person.
import { Sparkles } from 'lucide-react';
import { presenceVar } from '../../lib/presence.ts';

export function AgentAvatar({
  color,
  size = 32,
  label,
}: {
  /** The wire colour index 0..7 (the colour of the person it acts for). */
  color: number;
  size?: number;
  label: string;
}) {
  return (
    <span
      role="img"
      aria-label={label}
      data-testid="agent-avatar"
      className="inline-flex shrink-0 items-center justify-center"
      style={{
        width: size,
        height: size,
        borderRadius: 8,
        background: presenceVar(color),
        color: 'var(--presence-fg)',
      }}
    >
      <Sparkles style={{ width: size / 2, height: size / 2 }} aria-hidden="true" />
    </span>
  );
}
