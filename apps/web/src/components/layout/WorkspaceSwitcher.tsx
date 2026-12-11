// SPDX-License-Identifier: AGPL-3.0-or-later
// With ONE workspace the row is still shown (E98c/E98g/M98c): a button with a dashed «+» when the
// person can create another (compact menu on desktop, the create dialog straight away on a phone),
// otherwise informative only. The workspace block of both sidebars (Pen E98): a bordered row (initials, «ESPACIO», name,
// chevrons) between the brand and the project switcher. On desktop it opens a 288px menu below the row with the
// person's workspaces (name, role, project count, check on the active one) that closes with
// «Crear espacio»; on a phone, inside the side menu, it opens the «Cambiar de espacio» sheet. A
// workspace the edition cannot add shows the row dimmed with the reason. Choosing one activates it
// for this session (`POST /v1/workspaces/active`) and reloads on the projects list; folded rails show
// only the initials, read from CSS like the project switcher's.
import { Check, ChevronsUpDown, Lock, Plus, ShieldCheck } from 'lucide-react';
import { useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import type { Role } from '../../lib/types.ts';
import {
  type CreateRow,
  cleanName,
  EDITIONS_URL,
  projectCountLabel,
  rowAction,
  type SwitcherMode,
  type WorkspaceItem,
  workspaceInitials,
} from '../../lib/workspaces.ts';
import { Button } from '../ui/button.tsx';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog.tsx';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '../ui/dropdown-menu.tsx';
import { Input, Label } from '../ui/input.tsx';
import { Sheet, SheetClose, SheetContent, SheetDescription, SheetTitle } from '../ui/sheet.tsx';

export interface WorkspaceSwitcherCopy {
  switchWorkspace: string;
  workspaceEyebrow: string;
  workspacesHeading: string;
  workspaceHeadingOne: string;
  one: string;
  other: string;
  create: string;
  lockedCommunity: string;
  lockedOther: string;
  seeEditions: string;
  createEyebrow: string;
  createDescription: string;
  nameLabel: string;
  nameHint: string;
  ownerNote: string;
  cancel: string;
  close: string;
  failed: string;
  createFailed: string;
  suspended: string;
  limitReached: string;
  editions: Record<string, string>;
}
interface Props {
  current: WorkspaceItem;
  items: WorkspaceItem[];
  create: CreateRow;
  roleLabels: Record<Role, string>;
  copy: WorkspaceSwitcherCopy;
  /** `single`: one workspace, the row is always shown; `multi` (default): the selector. */
  mode?: SwitcherMode;
  /** `menu` opens under the row (desktop); `sheet` is the phone's bottom sheet. */
  variant?: 'menu' | 'sheet';
}

const FOLDED_HIDE =
  "group-data-[collapsible=icon]:hidden [html[data-board-sidebar='collapsed']_&]:hidden";
const FOLDED_SHOW =
  "hidden group-data-[collapsible=icon]:flex [html[data-board-sidebar='collapsed']_&]:flex";

function Initials({ name, active, size }: { name: string; active: boolean; size: 'sm' | 'md' }) {
  return (
    <span
      aria-hidden="true"
      className={`label-mono flex shrink-0 items-center justify-center rounded-md text-xs font-medium ${
        size === 'sm' ? 'size-6' : 'size-8'
      } ${active ? 'bg-accent/15 text-accent' : 'bg-surface-2 text-fg-muted'}`}
    >
      {workspaceInitials(name)}
    </span>
  );
}

function RoleBadge({ label }: { label: string }) {
  return (
    <span className="label-mono border-border rounded-sm border px-1.5 text-[0.5625rem] leading-4">
      {label}
    </span>
  );
}

function lockedText(edition: string, copy: WorkspaceSwitcherCopy): string {
  const template = edition === 'community' ? copy.lockedCommunity : copy.lockedOther;
  return template.replace('{edition}', copy.editions[edition] ?? edition);
}

export default function WorkspaceSwitcher({
  current,
  items,
  create,
  roleLabels,
  copy,
  mode = 'multi',
  variant = 'menu',
}: Props) {
  const [open, setOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function choose(workspace: WorkspaceItem) {
    if (workspace.active) {
      setOpen(false);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await browserApi().activateWorkspace(workspace.id);
      // another workspace has other projects: back to the list, with everything re-read
      window.location.assign('/');
    } catch {
      setError(copy.failed);
      setBusy(false);
    }
  }

  const trigger = (
    <button
      type="button"
      aria-label={`${copy.switchWorkspace}: ${current.name}`}
      title={`${copy.switchWorkspace}: ${current.name}`}
      className="border-control-border hover:bg-surface-2/60 focus-visible:ring-accent data-[state=open]:border-accent flex w-full min-w-0 items-center gap-2 rounded-md border px-2.5 py-1.5 text-left outline-hidden focus-visible:ring-2 group-data-[collapsible=icon]:justify-center group-data-[collapsible=icon]:border-transparent group-data-[collapsible=icon]:px-0 [html[data-board-sidebar='collapsed']_&]:justify-center [html[data-board-sidebar='collapsed']_&]:border-transparent [html[data-board-sidebar='collapsed']_&]:px-0"
    >
      <Initials name={current.name} active size="sm" />
      <span className={`${FOLDED_HIDE} grid min-w-0 flex-1`}>
        <span className="label-mono block truncate text-[0.5625rem]">{copy.workspaceEyebrow}</span>
        <span className="block truncate text-sm font-medium">{current.name}</span>
      </span>
      <ChevronsUpDown
        aria-hidden="true"
        className={`${FOLDED_HIDE} text-fg-muted size-4 shrink-0`}
      />
    </button>
  );

  const rows = items.map((w) => (
    <span key={w.id} className="flex min-w-0 flex-1 items-center gap-3">
      <Initials name={w.name} active={w.active} size="md" />
      <span className="grid min-w-0 flex-1 gap-0.5">
        <span className="truncate font-medium">{w.name}</span>
        <span className="text-fg-muted flex min-w-0 items-center gap-2 text-xs">
          <RoleBadge label={roleLabels[w.role] ?? w.role} />
          <span className="truncate">
            {w.suspended ? copy.suspended : projectCountLabel(w.project_count, copy)}
          </span>
        </span>
      </span>
      {w.active ? <Check aria-hidden="true" className="text-accent size-4 shrink-0" /> : null}
    </span>
  ));

  const createRowView =
    create.kind === 'hidden' ? null : create.kind === 'available' ? (
      <button
        type="button"
        onClick={() => {
          setOpen(false);
          setCreating(true);
        }}
        className="hover:bg-surface-2 focus-visible:ring-accent flex min-h-10 w-full items-center gap-3 rounded-sm px-3 py-1.5 text-left text-sm outline-hidden focus-visible:ring-2"
      >
        <span
          aria-hidden="true"
          className="border-control-border text-fg-muted flex size-8 shrink-0 items-center justify-center rounded-md border border-dashed"
        >
          <Plus className="size-4" />
        </span>
        {copy.create}
      </button>
    ) : (
      <div className="px-3 py-1.5">
        <div className="text-fg-muted/70 flex min-h-8 items-center gap-3 text-sm">
          <span
            aria-hidden="true"
            className="border-border flex size-8 shrink-0 items-center justify-center rounded-md border border-dashed"
          >
            <Lock className="size-4" />
          </span>
          {copy.create}
        </div>
        <p className="text-fg-muted mt-2 text-xs leading-relaxed">
          {lockedText(create.edition, copy)}
        </p>
        {create.edition === 'community' ? (
          <a
            href={EDITIONS_URL}
            target="_blank"
            rel="noreferrer"
            className="text-accent mt-1 inline-block text-xs underline-offset-2 hover:underline"
          >
            {copy.seeEditions}
          </a>
        ) : null}
      </div>
    );

  const heading = (
    <span className="label-mono">
      {copy.workspacesHeading} · {items.length}
    </span>
  );

  if (mode === 'single') {
    const action = rowAction(mode, create, variant === 'sheet');
    const rowBody = (
      <>
        <Initials name={current.name} active size="sm" />
        <span className={`${FOLDED_HIDE} grid min-w-0 flex-1`}>
          <span className="label-mono block truncate text-[0.5625rem]">
            {copy.workspaceEyebrow}
          </span>
          <span className="block truncate text-sm font-medium">{current.name}</span>
        </span>
        {action === 'none' ? null : (
          <span
            aria-hidden="true"
            className={`${FOLDED_HIDE} border-control-border text-fg-muted flex size-7 shrink-0 items-center justify-center rounded-md border border-dashed`}
          >
            <Plus className="size-4" />
          </span>
        )}
      </>
    );
    const rowClass =
      "border-control-border flex w-full min-w-0 items-center gap-2 rounded-md border px-2.5 py-1.5 text-left group-data-[collapsible=icon]:justify-center group-data-[collapsible=icon]:border-transparent group-data-[collapsible=icon]:px-0 [html[data-board-sidebar='collapsed']_&]:justify-center [html[data-board-sidebar='collapsed']_&]:border-transparent [html[data-board-sidebar='collapsed']_&]:px-0";
    if (action === 'none') {
      // informative: not focusable, no pointer cursor, no menu
      return (
        <div
          data-workspace-row="static"
          title={current.name}
          className={`${rowClass} ${variant === 'sheet' ? 'py-2' : ''} cursor-default`}
        >
          {rowBody}
        </div>
      );
    }
    const interactive = `${rowClass} hover:bg-surface-2/60 focus-visible:ring-accent data-[state=open]:border-accent outline-hidden focus-visible:ring-2`;
    const label = `${copy.create}: ${current.name}`;
    if (action === 'dialog') {
      return (
        <>
          <button
            type="button"
            data-workspace-row="button"
            aria-label={label}
            onClick={() => setCreating(true)}
            className={`${interactive} py-2`}
          >
            {rowBody}
          </button>
          <CreateDialog open={creating} onOpenChange={setCreating} copy={copy} />
        </>
      );
    }
    return (
      <>
        <DropdownMenu open={open} onOpenChange={setOpen}>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              data-workspace-row="button"
              aria-label={label}
              title={label}
              className={interactive}
            >
              {rowBody}
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent side="bottom" align="start" className="w-72">
            <DropdownMenuLabel>
              <span className="label-mono">
                {copy.workspaceHeadingOne} · {items.length}
              </span>
            </DropdownMenuLabel>
            <DropdownMenuItem
              aria-current="true"
              onSelect={() => setOpen(false)}
              className="bg-surface-2 h-auto min-h-14 py-2"
            >
              {rows[0]}
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem
              onSelect={() => setCreating(true)}
              className="h-auto min-h-10 gap-3 py-1.5"
            >
              <span
                aria-hidden="true"
                className="border-control-border text-fg-muted flex size-8 shrink-0 items-center justify-center rounded-md border border-dashed"
              >
                <Plus />
              </span>
              {copy.create}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        <CreateDialog open={creating} onOpenChange={setCreating} copy={copy} />
      </>
    );
  }

  return (
    <>
      {variant === 'sheet' ? (
        <Sheet open={open} onOpenChange={setOpen}>
          <button
            type="button"
            onClick={() => setOpen(true)}
            aria-label={`${copy.switchWorkspace}: ${current.name}`}
            className="border-control-border hover:bg-surface-2/60 focus-visible:ring-accent flex w-full min-w-0 items-center gap-2 rounded-md border px-2.5 py-2 text-left outline-hidden focus-visible:ring-2"
          >
            <Initials name={current.name} active size="sm" />
            <span className="grid min-w-0 flex-1">
              <span className="label-mono block truncate text-[0.5625rem]">
                {copy.workspaceEyebrow}
              </span>
              <span className="block truncate text-sm font-medium">{current.name}</span>
            </span>
            <ChevronsUpDown aria-hidden="true" className="text-fg-muted size-4 shrink-0" />
          </button>
          <SheetContent side="bottom" className="gap-0 px-4 pt-3 pb-6">
            <span aria-hidden="true" className="bg-border mx-auto mb-4 h-1 w-10 rounded-full" />
            <SheetTitle className="font-display text-lg">{copy.switchWorkspace}</SheetTitle>
            <SheetDescription className="sr-only">{copy.workspacesHeading}</SheetDescription>
            <div className="mt-2 mb-2">{heading}</div>
            <ul className="flex flex-col gap-1">
              {items.map((w, i) => (
                <li key={w.id}>
                  <button
                    type="button"
                    disabled={busy}
                    aria-current={w.active ? 'true' : undefined}
                    onClick={() => choose(w)}
                    className={`focus-visible:ring-accent flex min-h-14 w-full items-center rounded-md border px-3 py-2 text-left outline-hidden focus-visible:ring-2 disabled:opacity-60 ${
                      w.active ? 'border-accent bg-surface-2/60' : 'border-transparent'
                    }`}
                  >
                    {rows[i]}
                  </button>
                </li>
              ))}
            </ul>
            {createRowView ? (
              <div className="border-border mt-2 border-t pt-2">{createRowView}</div>
            ) : null}
            {error ? (
              <p role="alert" className="text-destructive mt-2 px-3 text-sm">
                {error}
              </p>
            ) : null}
            <SheetClose className="sr-only">{copy.close}</SheetClose>
          </SheetContent>
        </Sheet>
      ) : (
        <DropdownMenu open={open} onOpenChange={setOpen}>
          <DropdownMenuTrigger asChild>{trigger}</DropdownMenuTrigger>
          <DropdownMenuContent
            side="bottom"
            align="start"
            className="max-h-[min(30rem,var(--radix-dropdown-menu-content-available-height))] w-72 overflow-y-auto"
          >
            <DropdownMenuLabel>{heading}</DropdownMenuLabel>
            {items.map((w, i) => (
              <DropdownMenuItem
                key={w.id}
                disabled={busy}
                aria-current={w.active ? 'true' : undefined}
                // stays open while the switch runs; a failure is shown below the list
                onSelect={(event) => {
                  event.preventDefault();
                  void choose(w);
                }}
                className={`h-auto min-h-14 py-2 ${w.active ? 'bg-surface-2' : ''}`}
              >
                {rows[i]}
              </DropdownMenuItem>
            ))}
            {createRowView ? (
              <>
                <DropdownMenuSeparator />
                {create.kind === 'available' ? (
                  <DropdownMenuItem
                    onSelect={() => setCreating(true)}
                    className="h-auto min-h-10 gap-3 py-1.5"
                  >
                    <span
                      aria-hidden="true"
                      className="border-control-border text-fg-muted flex size-8 shrink-0 items-center justify-center rounded-md border border-dashed"
                    >
                      <Plus />
                    </span>
                    {copy.create}
                  </DropdownMenuItem>
                ) : (
                  createRowView
                )}
              </>
            ) : null}
            {error ? (
              <p role="alert" className="text-destructive px-3 py-2 text-xs">
                {error}
              </p>
            ) : null}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
      {create.kind === 'available' ? (
        <CreateDialog open={creating} onOpenChange={setCreating} copy={copy} />
      ) : null}
    </>
  );
}

function CreateDialog({
  open,
  onOpenChange,
  copy,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  copy: WorkspaceSwitcherCopy;
}) {
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const clean = cleanName(name);

  async function submit(event: React.SyntheticEvent) {
    event.preventDefault();
    if (!clean) return;
    setBusy(true);
    setError(null);
    try {
      const api = browserApi();
      const made = await api.createWorkspace(clean);
      // the API does not activate it: the person asked for a space to work in, so go there
      await api.activateWorkspace(made.id);
      window.location.assign('/');
    } catch (caught) {
      setError(
        caught instanceof ApiError && caught.code === 'workspace_limit'
          ? copy.limitReached
          : copy.createFailed,
      );
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(next) => !busy && onOpenChange(next)}>
      <DialogContent closeLabel={copy.close} className="max-w-[31rem] p-0">
        <form onSubmit={submit}>
          <div className="px-6 pt-6 pb-5">
            <p className="label-mono pb-3 text-[0.625rem]">{copy.createEyebrow}</p>
            <DialogTitle className="text-2xl">{copy.create}</DialogTitle>
            <DialogDescription className="pt-3 leading-relaxed">
              {copy.createDescription}
            </DialogDescription>
            <div className="mt-4">
              <Label htmlFor="ws-name" className="text-[0.625rem]">
                {copy.nameLabel}
              </Label>
              <Input
                id="ws-name"
                autoFocus
                required
                maxLength={200}
                value={name}
                onChange={(event) => setName(event.target.value)}
                aria-describedby="ws-name-hint"
              />
              <p id="ws-name-hint" className="text-fg-muted pt-2 text-xs">
                {copy.nameHint}
              </p>
            </div>
            <div className="border-border text-fg-muted mt-4 flex gap-3 rounded-md border px-4 py-3 text-sm">
              <ShieldCheck aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
              <p>{copy.ownerNote}</p>
            </div>
            {error ? (
              <p role="alert" className="text-destructive pt-3 text-sm">
                {error}
              </p>
            ) : null}
          </div>
          <div className="border-border flex justify-end gap-2 border-t px-6 py-4">
            <Button
              type="button"
              variant="ghost"
              disabled={busy}
              onClick={() => onOpenChange(false)}
            >
              {copy.cancel}
            </Button>
            <Button type="submit" disabled={busy || clean === ''}>
              <Plus aria-hidden="true" />
              {copy.create}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
