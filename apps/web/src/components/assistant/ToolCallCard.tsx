// SPDX-License-Identifier: AGPL-3.0-or-later
// A tool the assistant used, as a compact collapsible row in the transcript: a glyph and word for
// the kind (read or proposal), the server's one-line summary ("Leyó 29 planos") and, expanded, the
// arguments and the (possibly cut) output in monospace. The disclosure is a real button with
// aria-expanded. A live tool shows the same row while it runs. All strings come from the server or
// the catalogue; the JSON is text in a `<pre>`, never markup.
import { ChevronRight } from 'lucide-react';
import { useId, useState } from 'react';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { hasArgs, prettyArgs, prettyOutput } from './chatFormat.ts';

type Copy = Messages['assistant']['chat']['tools'];

export interface ToolRow {
  id: string;
  kind: 'read' | 'propose';
  summary: string;
  args: Record<string, unknown>;
  /** Only finished calls kept in a message have it. */
  output?: string;
  state: 'running' | 'done';
  ok: boolean;
}

function Pre({ children }: { children: string }) {
  return (
    <pre
      // biome-ignore lint/a11y/noNoninteractiveTabindex: a scrollable region must be reachable by keyboard
      tabIndex={0}
      className="border-border bg-surface-2 focus-visible:ring-accent m-0 max-h-48 overflow-auto rounded-sm border p-2 font-mono text-[0.6875rem] leading-relaxed whitespace-pre-wrap [overflow-wrap:anywhere] focus-visible:ring-2 focus-visible:outline-none"
    >
      {children}
    </pre>
  );
}

export function ToolCallCard({ tool, copy }: { tool: ToolRow; copy: Copy }) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const running = tool.state === 'running';
  const failed = !running && !tool.ok;
  const glyph = running ? '◐' : failed ? '✕' : tool.kind === 'read' ? '◇' : '◆';
  const word = running ? copy.running : failed ? copy.failed : copy[tool.kind];
  const args = prettyArgs(tool.args);
  const output = prettyOutput(tool.output ?? '');
  return (
    <li
      className="border-border rounded-md border text-xs"
      data-kind={tool.kind}
      data-state={tool.state}
    >
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        aria-label={fmt(open ? copy.collapse : copy.expand, { summary: tool.summary })}
        onClick={() => setOpen((v) => !v)}
        className="hover:bg-surface-2 focus-visible:ring-accent flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left focus-visible:ring-2 focus-visible:outline-none"
      >
        <ChevronRight
          aria-hidden="true"
          className={cn(
            'text-fg-muted size-3.5 shrink-0 transition-transform',
            open && 'rotate-90',
          )}
        />
        <span
          aria-hidden="true"
          className={cn(
            'shrink-0',
            failed ? 'text-destructive' : tool.kind === 'propose' ? 'text-accent' : 'text-fg-muted',
          )}
        >
          {glyph}
        </span>
        <span className="min-w-0 flex-1 truncate">{tool.summary}</span>
        <span className="data-mono text-fg-muted shrink-0 text-[0.625rem] uppercase tracking-[1px]">
          {word}
        </span>
      </button>
      {open ? (
        <div id={panelId} className="border-border space-y-2 border-t p-2">
          <div className="space-y-1">
            <p className="label-mono m-0 text-[0.625rem]">{copy.args}</p>
            {hasArgs(tool.args) ? (
              <Pre>{args.text}</Pre>
            ) : (
              <p className="text-fg-muted m-0">{copy.noArgs}</p>
            )}
          </div>
          {tool.output !== undefined ? (
            <div className="space-y-1">
              <p className="label-mono m-0 text-[0.625rem]">{copy.output}</p>
              {output.text ? (
                <Pre>{output.text}</Pre>
              ) : (
                <p className="text-fg-muted m-0">{copy.noOutput}</p>
              )}
              {output.cut ? <p className="text-fg-muted m-0">{copy.cut}</p> : null}
            </div>
          ) : null}
        </div>
      ) : null}
    </li>
  );
}

export function ToolCallList({ tools, copy }: { tools: ToolRow[]; copy: Copy }) {
  if (tools.length === 0) return null;
  return (
    <ul aria-label={copy.group} className="m-0 flex list-none flex-col gap-1 p-0">
      {tools.map((tool) => (
        <ToolCallCard key={tool.id} tool={tool} copy={copy} />
      ))}
    </ul>
  );
}
