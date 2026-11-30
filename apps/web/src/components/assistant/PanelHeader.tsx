// SPDX-License-Identifier: AGPL-3.0-or-later
// The panel's header, cleaned up: the specialist as a dropdown (who answers), the state chip, the
// chat's title and what the screen is looking at, and the four icon actions (new chat, history,
// wide/narrow, close). Choosing a specialist or a chat only changes who answers and what is shown:
// nothing is sent.
import { Check, ChevronDown, History, Maximize2, Minimize2, SquarePen, X } from 'lucide-react';
import type { Messages } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from '../ui/dropdown-menu.tsx';
import { type AssistantStatus, SPECIALISTS, type Specialist } from './assistantModel.ts';
import { assistant } from './assistantStore.ts';

type Copy = Messages['assistant'];

const STATUS_TONE: Record<AssistantStatus, string> = {
  active: 'text-ok',
  no_key: 'text-fg-muted',
  cap: 'text-warn',
  offline: 'text-fg-muted',
  off: 'text-fg-muted',
  unpriced: 'text-fg-muted',
};

export function PanelHeader({
  copy,
  specialist,
  status,
  title,
  subtitle,
  wide,
  busy,
  historyOpen,
  canStartChat,
  showWideToggle,
}: {
  copy: Copy;
  specialist: Specialist;
  status: AssistantStatus | undefined;
  title: string | null;
  subtitle: string;
  wide: boolean;
  /** A turn is running: the specialist and the chat cannot change under it. */
  busy: boolean;
  historyOpen: boolean;
  canStartChat: boolean;
  /** The wide toggle only makes sense when the panel is a column. */
  showWideToggle: boolean;
}) {
  const t = copy.chat;
  const name = copy.specialists[specialist];
  const WideIcon = wide ? Minimize2 : Maximize2;
  return (
    <header className="border-border flex flex-col gap-1 border-b px-3 py-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 flex-1 items-center gap-2">
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={busy}
                aria-label={`${t.header.specialist}: ${name}`}
                className="font-display -ml-2 max-w-full gap-1.5 px-2 text-base font-semibold text-fg"
              >
                <span aria-hidden="true" className="text-accent">
                  ◆
                </span>
                <span className="truncate">{name}</span>
                <ChevronDown aria-hidden="true" className="text-fg-muted" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" className="min-w-52">
              <DropdownMenuLabel>{t.header.specialist}</DropdownMenuLabel>
              {SPECIALISTS.map((s) => (
                <DropdownMenuItem
                  key={s}
                  aria-current={s === specialist ? 'true' : undefined}
                  onSelect={() => assistant.setSpecialist(s)}
                >
                  <span aria-hidden="true" className="w-4">
                    {s === specialist ? <Check /> : null}
                  </span>
                  {copy.specialists[s]}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
        <div className="flex shrink-0 items-center">
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="size-7"
            disabled={busy || !canStartChat}
            aria-label={t.header.newChat}
            title={t.header.newChat}
            onClick={() => void assistant.newChat()}
          >
            <SquarePen aria-hidden="true" />
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className={cn('size-7', historyOpen && 'bg-surface-2 text-fg')}
            aria-label={t.header.history}
            aria-pressed={historyOpen}
            title={t.header.history}
            onClick={() => assistant.setHistoryOpen(!historyOpen)}
          >
            <History aria-hidden="true" />
          </Button>
          {showWideToggle ? (
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="size-7"
              aria-label={wide ? t.width.narrow : t.width.wide}
              title={wide ? t.width.narrow : t.width.wide}
              onClick={() => assistant.toggleWide()}
            >
              <WideIcon aria-hidden="true" />
            </Button>
          ) : null}
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="size-7"
            aria-label={copy.panel.close}
            title={copy.panel.close}
            onClick={() => assistant.setOpen(false)}
          >
            <X aria-hidden="true" />
          </Button>
        </div>
      </div>
      <div className="flex min-w-0 items-center gap-2">
        {status ? (
          <span
            className={cn(
              'data-mono border-border inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2 py-0.5 text-[0.625rem] uppercase tracking-[1.5px]',
              STATUS_TONE[status],
            )}
          >
            <span aria-hidden="true">●</span>
            {copy.status[status]}
          </span>
        ) : null}
        <p
          className="m-0 min-w-0 truncate text-sm font-medium"
          title={title ?? undefined}
          data-testid="thread-title"
        >
          {title || t.header.untitled}
        </p>
      </div>
      <p className="text-fg-muted m-0 text-xs [overflow-wrap:anywhere]">{subtitle}</p>
    </header>
  );
}
