// SPDX-License-Identifier: AGPL-3.0-or-later
// The sheets of a permit and of a person. Both save themselves (lib/useAutosave.ts). A new one is
// the same sheet over an empty row: nothing is sent until it has a name, committed on Enter or on
// leaving the field; from then on every change is saved like on any other.
import { Check, Ellipsis, Loader, Trash2 } from 'lucide-react';
import { type ReactNode, type RefObject, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError } from '../../lib/api.ts';
import type { Messages } from '../../lib/i18n/index.ts';
import { useLeaveGuard } from '../../lib/leaveGuard.ts';
import {
  emptyPermit,
  fieldPatch,
  PERMIT_KINDS,
  PERMIT_STATUSES,
  PERSON_ROLES,
  type PermitDraft,
  type PermitRow,
  type PersonDraft,
  permitBody,
  permitDraft,
  permitRows,
  personBody,
  personDraft,
  RELEASES,
} from '../../lib/preparation.ts';
import type { PermitPatch, PersonPatch, ProjectPerson } from '../../lib/types.ts';
import { type AutosaveStatus as SaveStatus, useAutosave } from '../../lib/useAutosave.ts';
import DeleteRows, { type DeleteKind } from '../islands/DeleteRows.tsx';
import { useEditingPresence } from '../live/useLive.ts';
import AutosaveStatus from '../ui/AutosaveStatus.tsx';
import { Button } from '../ui/button.tsx';
import DateInput from '../ui/DateInput.tsx';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '../ui/dropdown-menu.tsx';
import { Input, Textarea } from '../ui/input.tsx';
import { type Ctx, errorText, Segmented, ShotsField, SidePanel } from './shared.tsx';

interface Leaving {
  status: SaveStatus;
  error: string | null;
  controller: {
    flush: () => Promise<boolean>;
    discard: () => void;
    retry: () => unknown;
    keepMine: () => unknown;
    takeTheirs: () => unknown;
  };
}

/** The head of a sheet: the saving line, «…» with delete, and closing that never loses text. */
function Sheet({
  ctx,
  auto,
  title,
  isNew,
  deletion,
  onClose,
  returnFocus,
  children,
}: {
  ctx: Ctx;
  auto: Leaving;
  title: string;
  /** Nothing stored yet. */
  isNew: boolean;
  deletion: { kind: DeleteKind; name: string; run: () => Promise<unknown> } | null;
  onClose: () => void;
  returnFocus: RefObject<HTMLElement | null>;
  children: ReactNode;
}) {
  const t = ctx.copy.preparation;
  const autosave = ctx.copy.common.autosave;
  const { unsaved, leave, discard } = useLeaveGuard(auto.controller);
  const [confirming, setConfirming] = useState(false);
  const close = async () => {
    if (await leave()) onClose();
  };
  // A new row waits for its name to be finished: until then nothing is being saved.
  const quiet = auto.status === 'idle' || auto.status === 'saved';
  return (
    <SidePanel
      title={title}
      closeLabel={t.close}
      onClose={() => void close()}
      returnFocus={returnFocus}
      status={
        <div className="flex flex-col gap-1">
          {!ctx.canEdit ? null : isNew && (quiet || auto.status === 'pending') ? (
            <p className="text-fg-muted text-sm">{t.panel.savesWithName}</p>
          ) : auto.status === 'saved' || auto.status === 'idle' ? (
            <p aria-live="polite" className="text-fg-muted flex items-center gap-1.5 text-sm">
              <Check className="size-4" aria-hidden="true" />
              {autosave.saved}
            </p>
          ) : auto.status === 'saving' || auto.status === 'pending' ? (
            <p aria-live="polite" className="text-fg-muted flex items-center gap-1.5 text-sm">
              <Loader className="size-4 motion-safe:animate-spin" aria-hidden="true" />
              {autosave.saving}
            </p>
          ) : (
            <AutosaveStatus
              status={auto.status}
              error={auto.error}
              copy={autosave}
              onRetry={() => void auto.controller.retry()}
              onKeepMine={() => void auto.controller.keepMine()}
              onUseTheirs={() => void auto.controller.takeTheirs()}
            />
          )}
          {unsaved ? (
            <Button
              type="button"
              variant="ghost"
              className="self-start"
              // Leaving the field would save again and move this button from under the pointer.
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => {
                discard();
                onClose();
              }}
            >
              {autosave.discard}
            </Button>
          ) : null}
        </div>
      }
      menu={
        deletion && ctx.canEdit ? (
          <>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  className="text-fg size-11"
                  aria-label={t.more}
                >
                  <Ellipsis aria-hidden="true" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem
                  className="text-destructive pointer-coarse:h-11"
                  onSelect={() => setConfirming(true)}
                >
                  <Trash2 aria-hidden="true" />
                  {ctx.copy.deletes.action}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            <DeleteRows
              slug={ctx.slug}
              kind={deletion.kind}
              refs={[]}
              name={deletion.name}
              canEdit
              copy={ctx.copy}
              open={confirming}
              onOpenChange={setConfirming}
              remove={async () => {
                auto.controller.discard();
                await ctx.write(deletion.run);
                onClose();
              }}
            />
          </>
        ) : null
      }
    >
      {children}
    </SidePanel>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    // biome-ignore lint/a11y/noLabelWithoutControl: the control is the child
    <label className="flex min-w-0 flex-col gap-1.5">
      <span className="text-fg-muted text-sm">{label}</span>
      {children}
    </label>
  );
}

const titleInput =
  'font-display -mx-2 w-[calc(100%+1rem)] rounded-md border border-transparent bg-transparent px-2 py-1 text-2xl outline-none focus-visible:ring-2 focus-visible:ring-accent hover:border-border disabled:hover:border-transparent';

const describer =
  (ctx: Ctx, taken: string) =>
  (error: unknown): string =>
    error instanceof ApiError && error.status === 409 ? taken : errorText(ctx.copy, error);

export function PermitSheet({
  ctx,
  permit,
  preset,
  focusContact,
  onClose,
  returnFocus,
}: {
  ctx: Ctx;
  /** The row on screen, or `null` for a new permit. */
  permit: PermitRow | null;
  /** The shots a new permit starts with. */
  preset?: string[];
  focusContact?: boolean;
  onClose: () => void;
  returnFocus: RefObject<HTMLElement | null>;
}) {
  const t = ctx.copy.preparation.panel;
  const [isNew] = useState(() => permit === null);
  const [start] = useState(() => permit ?? emptyPermit(preset));
  const [id, setId] = useState(start.id);
  const auto = useAutosave<PermitDraft, PermitRow, PermitPatch>({
    row: start,
    draftOf: permitDraft,
    patchOf: (field, draft, row) => {
      if (!row.id) {
        if (field !== 'entity' || !draft.entity.trim()) return { ok: true, patch: {} };
        return { ok: true, patch: permitBody(draft) };
      }
      const patch = fieldPatch(field, draft, permitDraft(row));
      return patch ? { ok: true, patch } : { ok: false, message: t.entityNeeded };
    },
    revisionOf: (row) => row.updated_at || undefined,
    save: (patch) =>
      ctx.write(() =>
        rowId.current
          ? ctx.api.updatePermit(ctx.slug, rowId.current, patch)
          : ctx.api.createPermit(ctx.slug, patch as PermitPatch & { entity: string }),
      ),
    reload: async () => {
      const doc = await ctx.api.project(ctx.slug);
      const row = permitRows(doc.permits, doc.shots).find((p) => p.id === rowId.current);
      if (!row) throw new ApiError({ status: 404 });
      return row;
    },
    describe: describer(ctx, t.nameTaken),
    onSaved: (row) => {
      rowId.current = row.id;
      setId(row.id);
      // What the server filled in (the day it was asked) shows at once.
      auto.controller.adopt({ ...row });
    },
  });
  const rowId = useRef(start.id);
  const { draft } = auto;
  // Memoised: `adopt` redraws, so a new object on each render would never settle.
  const stored = useMemo(
    () => permitRows(ctx.doc.permits, ctx.doc.shots).find((p) => p.id === id),
    [ctx.doc, id],
  );
  useEffect(() => {
    if (stored) auto.controller.adopt(stored);
  }, [stored, auto.controller]);
  useEditingPresence(ctx.slug, id && ctx.canEdit ? { kind: 'permit', id } : null);
  const set = auto.controller.set.bind(auto.controller);
  const flush = () => void auto.controller.flush();
  const off = !ctx.canEdit;
  const invalid = auto.invalid.entity;

  return (
    <Sheet
      ctx={ctx}
      auto={auto}
      title={draft.entity || t.newPermit}
      isNew={!id}
      deletion={
        id
          ? {
              kind: 'permits',
              name: draft.entity,
              run: () => ctx.api.deleteRows(ctx.slug, 'permits', [id]),
            }
          : null
      }
      onClose={onClose}
      returnFocus={returnFocus}
    >
      {isNew ? (
        <>
          <h2 className="font-display text-2xl">{t.newPermit}</h2>
          <Field label={t.entity}>
            <Input
              data-autofocus
              className="h-11"
              maxLength={200}
              value={draft.entity}
              placeholder={t.entityPlaceholder}
              onChange={(e) => set('entity', e.target.value, 'blur')}
              onBlur={flush}
              onKeyDown={(e) => e.key === 'Enter' && flush()}
            />
          </Field>
        </>
      ) : (
        <input
          className={titleInput}
          aria-label={t.entity}
          aria-invalid={invalid ? true : undefined}
          maxLength={200}
          disabled={off}
          value={draft.entity}
          onChange={(e) => set('entity', e.target.value, 'blur')}
          onBlur={flush}
          onKeyDown={(e) => e.key === 'Enter' && flush()}
        />
      )}
      {invalid ? (
        <p role="alert" className="text-destructive text-sm">
          {invalid}
        </p>
      ) : null}
      {isNew ? (
        <Segmented
          legend={t.kind}
          value={draft.kind}
          disabled={off}
          options={PERMIT_KINDS.map((k) => ({ id: k, label: t.kinds[k] }))}
          onChange={(k) => set('kind', k, true)}
        />
      ) : (
        <>
          <Segmented
            legend={t.status}
            value={draft.status}
            disabled={off}
            options={PERMIT_STATUSES.map((s) => ({
              id: s,
              label: ctx.copy.enums.permitStatus[s],
            }))}
            onChange={(s) => set('status', s, true)}
          />
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label={t.requestedOn}>
              <DateInput
                className="h-11"
                disabled={off}
                value={draft.requested_on}
                onValue={(v) => set('requested_on', v)}
                onBlur={flush}
              />
            </Field>
            <Field label={t.onDate}>
              <DateInput
                className="h-11"
                disabled={off}
                value={draft.on_date}
                onValue={(v) => set('on_date', v)}
                onBlur={flush}
              />
            </Field>
          </div>
        </>
      )}
      <Field label={t.scope}>
        <Input
          className="h-11"
          disabled={off}
          value={draft.scope}
          placeholder={off ? undefined : t.scopePlaceholder}
          onChange={(e) => set('scope', e.target.value)}
          onBlur={flush}
        />
      </Field>
      {isNew && !id ? null : (
        <>
          <Field label={t.contact}>
            <Input
              data-autofocus={focusContact || undefined}
              className="h-11"
              disabled={off}
              value={draft.contact}
              placeholder={off ? undefined : t.contactPlaceholder}
              onChange={(e) => set('contact', e.target.value)}
              onBlur={flush}
            />
          </Field>
          <Field label={t.notes}>
            <Textarea
              className="min-h-28"
              disabled={off}
              value={draft.notes}
              onChange={(e) => set('notes', e.target.value)}
              onBlur={flush}
            />
          </Field>
        </>
      )}
      <ShotsField
        ctx={ctx}
        label={t.shots}
        value={draft.shots}
        onChange={(codes) => set('shots', codes, true)}
      />
    </Sheet>
  );
}

export function PersonSheet({
  ctx,
  person,
  people,
  blank,
  onClose,
  returnFocus,
}: {
  ctx: Ctx;
  person: ProjectPerson | null;
  /** Every person, to follow the one just created. */
  people: ProjectPerson[];
  blank: ProjectPerson;
  onClose: () => void;
  returnFocus: RefObject<HTMLElement | null>;
}) {
  const t = ctx.copy.preparation.panel;
  const roles: Messages['preparation']['roles'] = ctx.copy.preparation.roles;
  const [isNew] = useState(() => person === null);
  const [start] = useState(() => person ?? blank);
  const [id, setId] = useState(start.id);
  const auto = useAutosave<PersonDraft, ProjectPerson, PersonPatch>({
    row: start,
    draftOf: personDraft,
    patchOf: (field, draft, row) => {
      if (!row.id) {
        if (field !== 'name' || !draft.name.trim()) return { ok: true, patch: {} };
        const shots = draft.shots.length ? { shots: draft.shots } : {};
        return { ok: true, patch: { ...personBody(draft), ...shots } };
      }
      const patch = fieldPatch(field, draft, personDraft(row));
      return patch ? { ok: true, patch } : { ok: false, message: t.entityNeeded };
    },
    revisionOf: (row) => row.updated_at,
    save: (patch) =>
      ctx.write(async () => {
        if (rowId.current) return ctx.api.updatePerson(ctx.slug, rowId.current, patch);
        // The list endpoint takes no shots: they follow in a patch. The id is kept at once, so a
        // retry after a failure there never creates the person twice.
        const { shots, ...body } = patch;
        const [made] = await ctx.api.addPeople(ctx.slug, [body as PersonPatch & { name: string }]);
        if (!made) throw new ApiError({ status: 500 });
        rowId.current = made.id;
        return shots ? ctx.api.updatePerson(ctx.slug, made.id, { shots }) : made;
      }),
    reload: async () => {
      const row = (await ctx.api.people(ctx.slug)).find((p) => p.id === rowId.current);
      if (!row) throw new ApiError({ status: 404 });
      return row;
    },
    describe: describer(ctx, ctx.copy.preparation.saveFailed),
    onSaved: (row) => {
      rowId.current = row.id;
      setId(row.id);
      auto.controller.adopt({ ...row, shots: row.shots ?? [] });
    },
  });
  const rowId = useRef(start.id);
  const { draft } = auto;
  const stored = people.find((p) => p.id === id);
  useEffect(() => {
    if (stored) auto.controller.adopt(stored);
  }, [stored, auto.controller]);
  const set = auto.controller.set.bind(auto.controller);
  const flush = () => void auto.controller.flush();
  const off = !ctx.canEdit;
  const invalid = auto.invalid.name;

  return (
    <Sheet
      ctx={ctx}
      auto={auto}
      title={draft.name || t.newPerson}
      isNew={!id}
      deletion={
        id
          ? {
              kind: 'people',
              name: draft.name,
              run: () => ctx.api.deleteRows(ctx.slug, 'people', [id]),
            }
          : null
      }
      onClose={onClose}
      returnFocus={returnFocus}
    >
      {isNew ? (
        <>
          <h2 className="font-display text-2xl">{t.newPerson}</h2>
          <Field label={t.name}>
            <Input
              data-autofocus
              className="h-11"
              maxLength={200}
              value={draft.name}
              onChange={(e) => set('name', e.target.value, 'blur')}
              onBlur={flush}
              onKeyDown={(e) => e.key === 'Enter' && flush()}
            />
          </Field>
        </>
      ) : (
        <input
          className={titleInput}
          aria-label={t.name}
          aria-invalid={invalid ? true : undefined}
          maxLength={200}
          disabled={off}
          value={draft.name}
          onChange={(e) => set('name', e.target.value, 'blur')}
          onBlur={flush}
          onKeyDown={(e) => e.key === 'Enter' && flush()}
        />
      )}
      {invalid ? (
        <p role="alert" className="text-destructive text-sm">
          {invalid}
        </p>
      ) : null}
      <Segmented
        legend={t.role}
        value={draft.role}
        disabled={off}
        options={PERSON_ROLES.map((r) => ({ id: r, label: roles[r] }))}
        onChange={(r) => set('role', r, true)}
      />
      {draft.role === 'character' ? (
        <Segmented
          legend={t.release}
          value={draft.image_release}
          disabled={off}
          options={RELEASES.map((r) => ({ id: r, label: ctx.copy.preparation.release[r] }))}
          onChange={(r) => set('image_release', r, true)}
        />
      ) : null}
      <Field label={t.contact}>
        <Input
          className="h-11"
          disabled={off}
          value={draft.contact}
          placeholder={off ? undefined : t.contactPlaceholder}
          onChange={(e) => set('contact', e.target.value)}
          onBlur={flush}
        />
      </Field>
      <Field label={t.notes}>
        <Textarea
          className="min-h-24"
          disabled={off}
          value={draft.notes}
          onChange={(e) => set('notes', e.target.value)}
          onBlur={flush}
        />
      </Field>
      <ShotsField
        ctx={ctx}
        label={t.personShots}
        value={draft.shots}
        onChange={(codes) => set('shots', codes, true)}
      />
    </Sheet>
  );
}
