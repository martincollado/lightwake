// SPDX-License-Identifier: AGPL-3.0-or-later
// The status of a form that saves itself and, beside it, its way out («Close», «Done»). When what
// is waiting cannot be saved, «Close without saving» appears next to it.
import type { ReactNode } from 'react';
import type { Messages } from '../../lib/i18n/index.ts';
import type { AutosaveStatus as Status } from '../../lib/useAutosave.ts';
import { cn } from '../../lib/utils.ts';
import AutosaveStatus from './AutosaveStatus.tsx';
import { Button } from './button.tsx';

export default function AutosaveBar({
  auto,
  copy,
  onDiscard,
  className,
  children,
}: {
  auto: {
    status: Status;
    error: string | null;
    controller: {
      retry: () => unknown;
      keepMine: () => unknown;
      takeTheirs: () => unknown;
    };
  };
  copy: Messages['common']['autosave'];
  /** Set only once leaving failed to save. */
  onDiscard?: (() => void) | undefined;
  className?: string;
  children?: ReactNode;
}) {
  return (
    <div className={cn('flex flex-wrap items-end justify-between gap-2', className)}>
      <AutosaveStatus
        status={auto.status}
        error={auto.error}
        copy={copy}
        onRetry={() => void auto.controller.retry()}
        onKeepMine={() => void auto.controller.keepMine()}
        onUseTheirs={() => void auto.controller.takeTheirs()}
      />
      {onDiscard || children ? (
        <div className="ml-auto flex flex-wrap gap-2">
          {onDiscard ? (
            <Button type="button" variant="ghost" onClick={onDiscard}>
              {copy.discard}
            </Button>
          ) : null}
          {children}
        </div>
      ) : null}
    </div>
  );
}

/** The reason a field cannot be saved, under it. */
export function FieldError({ id, message }: { id?: string; message: string | undefined }) {
  return message ? (
    <p id={id} role="alert" className="text-destructive mt-1 text-sm">
      {message}
    </p>
  ) : null;
}
