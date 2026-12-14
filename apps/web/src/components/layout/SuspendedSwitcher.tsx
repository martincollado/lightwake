// SPDX-License-Identifier: AGPL-3.0-or-later
// «Espacio suspendido» (ADR-054): the person's other workspaces, so a session pinned to a suspended
// one can move to an active one. Choosing it activates it for this session and reloads on `/`.
import { useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import type { WorkspaceItem } from '../../lib/workspaces.ts';

interface Props {
  items: WorkspaceItem[];
  copy: { switchTitle: string; suspendedTag: string; switchFailed: string };
}

export default function SuspendedSwitcher({ items, copy }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);

  async function choose(workspace: WorkspaceItem) {
    setBusy(true);
    setError(false);
    try {
      await browserApi().activateWorkspace(workspace.id);
      window.location.assign('/');
    } catch {
      setError(true);
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="suspended-switch" className="grid gap-2">
      <h2 id="suspended-switch" className="label-mono text-xs">
        {copy.switchTitle}
      </h2>
      <ul className="grid gap-2">
        {items.map((w) => (
          <li key={w.id}>
            <button
              type="button"
              disabled={busy || w.suspended}
              onClick={() => choose(w)}
              className="border-control-border hover:bg-surface-2/60 focus-visible:ring-accent flex w-full items-center justify-between gap-3 rounded-md border px-3 py-2 text-left text-sm outline-hidden focus-visible:ring-2 disabled:opacity-60"
            >
              <span className="truncate font-medium">{w.name}</span>
              {w.suspended ? (
                <span className="label-mono text-fg-muted shrink-0 text-[0.5625rem]">
                  {copy.suspendedTag}
                </span>
              ) : null}
            </button>
          </li>
        ))}
      </ul>
      {error ? (
        <p role="alert" className="text-sm text-red-500">
          {copy.switchFailed}
        </p>
      ) : null}
    </section>
  );
}
