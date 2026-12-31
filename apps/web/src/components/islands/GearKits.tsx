// SPDX-License-Identifier: AGPL-3.0-or-later
// E62 · Kits (ADR-031 §2): reusable cases. Applying a kit to a shot EXPANDS it: the shot keeps
// its pieces, so changing a kit later never rewrites shots already prepared.
import {
  Briefcase,
  ChevronDown,
  ChevronUp,
  Clapperboard,
  Pencil,
  Plus,
  Trash2,
  X,
} from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { browserApi } from '../../lib/api.ts';
import { describeSave } from '../../lib/autosaveError.ts';
import { kitPatch } from '../../lib/autosaveGear.ts';
import {
  addablePieces,
  checklistText,
  filterItems,
  type GearItem,
  type GearKit,
  groupByCategory,
  kitSubline,
  moveItem,
  specLine,
} from '../../lib/gear.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { type LeaveRef, mayLeave, useLeaveGuard } from '../../lib/leaveGuard.ts';
import type { ProjectSummary, Shot } from '../../lib/types.ts';
import { useAutosave } from '../../lib/useAutosave.ts';
import { cn } from '../../lib/utils.ts';
import { Feedback, type FeedbackMessage } from '../gear/Feedback.tsx';
import { CategoryIcon } from '../gear/GearBadges.tsx';
import { errorText } from '../gear/gearUi.ts';
import AutosaveBar, { FieldError } from '../ui/AutosaveBar.tsx';
import { Button } from '../ui/button.tsx';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog.tsx';
import { Input, Label, Select, Textarea } from '../ui/input.tsx';

export type GearKitsCopy = Pick<Messages, 'gear' | 'common' | 'errors'>;

type Modal = 'new' | 'edit' | 'delete' | 'add' | 'assign' | null;

export default function GearKits({
  initialKits,
  items,
  selectedId,
  canEdit,
  locale,
  copy,
}: {
  initialKits: GearKit[];
  /** Every piece of the workspace, serial numbers masked: «Añadir piezas» picks from them. */
  items: GearItem[];
  selectedId: string | null;
  canEdit: boolean;
  locale: Locale;
  copy: GearKitsCopy;
}) {
  const g = copy.gear;
  const t = g.kits;
  const [kits, setKits] = useState<GearKit[]>(initialKits);
  const [selected, setSelected] = useState<string | null>(
    initialKits.find((k) => k.id === selectedId)?.id ?? initialKits[0]?.id ?? null,
  );
  const [modal, setModal] = useState<Modal>(null);
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  const [message, setMessage] = useState<FeedbackMessage | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setSlot(document.getElementById('gear-actions'));
  }, []);

  const kit = kits.find((k) => k.id === selected) ?? null;
  const replace = (next: GearKit) =>
    setKits((cur) =>
      cur.map((k) => (k.id === next.id ? next : k)).sort((a, b) => a.name.localeCompare(b.name)),
    );

  async function setPieces(target: GearKit, ids: string[]) {
    setBusy(true);
    setMessage(null);
    try {
      replace(await browserApi().patchGearKit(target.id, { item_ids: ids }));
    } catch (error) {
      setMessage({ tone: 'error', text: errorText(copy.errors, error, t.failed) });
    } finally {
      setBusy(false);
    }
  }

  const piecesLabel = (n: number) => plural(locale, t.pieces, n);

  return (
    <>
      {slot && canEdit
        ? createPortal(
            <Button onClick={() => setModal('new')}>
              <Plus aria-hidden="true" />
              {g.actions.newKit}
            </Button>,
            slot,
          )
        : null}

      {kits.length === 0 ? (
        <div className="rounded-lg border border-dashed border-control-border p-8 text-center">
          <h1 className="font-display text-xl">{t.emptyTitle}</h1>
          <p className="mx-auto mt-2 max-w-md text-sm text-fg-muted">{t.emptyBody}</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-6 @3xl:grid-cols-[minmax(0,18rem)_minmax(0,1fr)]">
          <nav
            aria-label={t.listLabel}
            className="h-fit rounded-lg border border-border bg-surface"
          >
            <ul className="divide-y divide-border">
              {kits.map((k) => (
                <li key={k.id}>
                  <button
                    type="button"
                    aria-current={k.id === selected ? 'true' : undefined}
                    onClick={() => setSelected(k.id)}
                    className={cn(
                      'relative flex w-full items-start gap-3 px-4 py-3 text-left hover:bg-surface-2',
                      k.id === selected && 'bg-accent-soft',
                    )}
                  >
                    {k.id === selected ? (
                      <span className="absolute top-2 bottom-2 left-0 w-0.5 rounded bg-accent" />
                    ) : null}
                    <Briefcase
                      className="mt-0.5 size-4 shrink-0 text-fg-muted"
                      aria-hidden="true"
                    />
                    <span className="min-w-0">
                      <span className="block truncate text-sm font-medium">{k.name}</span>
                      <span className="block truncate text-xs text-fg-muted">
                        {kitSubline(k, piecesLabel(k.items.length))}
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </nav>

          {kit ? (
            <section className="min-w-0" aria-label={kit.name}>
              <p className="label-mono">
                {[
                  fmt(t.header, { pieces: piecesLabel(kit.items.length) }),
                  plural(locale, t.usedIn, kit.used_in_shots),
                ].join(' · ')}
              </p>
              <div className="mt-1 flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <h1 className="font-display text-3xl">{kit.name}</h1>
                  {kit.description ? (
                    <p className="mt-1 text-sm text-fg-muted">{kit.description}</p>
                  ) : null}
                </div>
                {canEdit ? (
                  <div className="flex flex-wrap gap-2">
                    <Button
                      variant="outline"
                      disabled={kit.items.length === 0}
                      onClick={() => setModal('assign')}
                    >
                      <Clapperboard aria-hidden="true" />
                      {t.assign}
                    </Button>
                    <Button variant="outline" onClick={() => setModal('add')}>
                      <Plus aria-hidden="true" />
                      {t.addPieces}
                    </Button>
                  </div>
                ) : null}
              </div>
              {canEdit ? (
                <div className="mt-2 flex gap-1">
                  <Button variant="ghost" size="sm" onClick={() => setModal('edit')}>
                    <Pencil aria-hidden="true" />
                    {t.edit}
                  </Button>
                  <Button variant="ghost" size="sm" onClick={() => setModal('delete')}>
                    <Trash2 aria-hidden="true" />
                    {t.delete}
                  </Button>
                </div>
              ) : null}

              <div className="mt-5 grid grid-cols-1 gap-5 @6xl:grid-cols-[minmax(0,1fr)_minmax(0,0.9fr)]">
                <div className="h-fit rounded-lg border border-border bg-surface">
                  {kit.items.length === 0 ? (
                    <p className="px-4 py-4 text-sm text-fg-muted">{t.noPieces}</p>
                  ) : (
                    <ul className="divide-y divide-border">
                      {kit.items.map((piece, index) => {
                        const line = specLine(piece, g.inventory);
                        return (
                          <li
                            key={piece.id}
                            className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2.5"
                          >
                            <CategoryIcon category={piece.category} className="text-fg-muted" />
                            <span className="flex min-w-0 flex-1 basis-44 flex-wrap items-center gap-x-3 gap-y-1">
                              <a
                                href={`/material/${encodeURIComponent(piece.id)}`}
                                className="min-w-0 flex-1 basis-40 text-sm [overflow-wrap:anywhere] hover:underline pointer-coarse:flex pointer-coarse:min-h-11 pointer-coarse:items-center"
                              >
                                {piece.name}
                              </a>
                              <span className="data-mono text-xs text-fg-muted">
                                {line.text || g.inventory.noValue}
                              </span>
                            </span>
                            {canEdit ? (
                              <span className="ml-auto flex shrink-0 items-center">
                                <Button
                                  variant="ghost"
                                  size="icon"
                                  className="size-7"
                                  disabled={busy || index === 0}
                                  aria-label={fmt(t.moveUp, { name: piece.name })}
                                  onClick={() =>
                                    setPieces(
                                      kit,
                                      moveItem(kit.items, index, -1).map((p) => p.id),
                                    )
                                  }
                                >
                                  <ChevronUp aria-hidden="true" />
                                </Button>
                                <Button
                                  variant="ghost"
                                  size="icon"
                                  className="size-7"
                                  disabled={busy || index === kit.items.length - 1}
                                  aria-label={fmt(t.moveDown, { name: piece.name })}
                                  onClick={() =>
                                    setPieces(
                                      kit,
                                      moveItem(kit.items, index, 1).map((p) => p.id),
                                    )
                                  }
                                >
                                  <ChevronDown aria-hidden="true" />
                                </Button>
                                <Button
                                  variant="ghost"
                                  size="icon"
                                  className="size-7"
                                  disabled={busy}
                                  aria-label={fmt(t.remove, { name: piece.name })}
                                  onClick={() =>
                                    setPieces(
                                      kit,
                                      kit.items.filter((p) => p.id !== piece.id).map((p) => p.id),
                                    )
                                  }
                                >
                                  <X aria-hidden="true" />
                                </Button>
                              </span>
                            ) : null}
                          </li>
                        );
                      })}
                    </ul>
                  )}
                </div>

                {kit.checklist.length > 0 ? (
                  <section className="h-fit rounded-lg border border-border bg-surface">
                    <h2 className="label-mono border-b border-border px-4 py-3">
                      {t.checklistTitle}
                    </h2>
                    <ul className="flex flex-col gap-2.5 p-4">
                      {kit.checklist.map((line) => (
                        <li key={line.key} className="flex items-start gap-3 text-sm">
                          <span
                            className="mt-0.5 size-4 shrink-0 rounded-sm border border-control-border"
                            aria-hidden="true"
                          />
                          {checklistText(g.check, line)}
                        </li>
                      ))}
                    </ul>
                    <p className="border-t border-border px-4 py-3 text-xs text-fg-muted">
                      {t.checklistNote}
                    </p>
                  </section>
                ) : null}
              </div>
              <div className="mt-3">
                <Feedback message={message} />
              </div>
            </section>
          ) : null}
        </div>
      )}

      {modal === 'edit' && kit ? (
        <KitEditDialog
          key={kit.id}
          kit={kit}
          copy={copy}
          onChange={replace}
          onClose={() => setModal(null)}
        />
      ) : null}

      <KitFormDialog
        open={modal === 'new'}
        copy={copy}
        onClose={() => setModal(null)}
        onSaved={(saved) => {
          setKits((cur) =>
            [...cur.filter((k) => k.id !== saved.id), saved].sort((a, b) =>
              a.name.localeCompare(b.name),
            ),
          );
          setSelected(saved.id);
          setModal(null);
        }}
      />

      <Dialog open={modal === 'delete'} onOpenChange={(o) => !o && setModal(null)}>
        <DialogContent closeLabel={copy.common.close}>
          <DialogTitle>{t.deleteTitle}</DialogTitle>
          <DialogDescription>{t.deleteBody}</DialogDescription>
          <div className="mt-5 flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setModal(null)}>
              {copy.common.cancel}
            </Button>
            <Button
              variant="destructive"
              disabled={busy}
              onClick={async () => {
                if (!kit) return;
                setBusy(true);
                try {
                  await browserApi().deleteGearKit(kit.id);
                  const rest = kits.filter((k) => k.id !== kit.id);
                  setKits(rest);
                  setSelected(rest[0]?.id ?? null);
                  setModal(null);
                } catch (error) {
                  setModal(null);
                  setMessage({ tone: 'error', text: errorText(copy.errors, error, t.failed) });
                } finally {
                  setBusy(false);
                }
              }}
            >
              {t.deleteConfirm}
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {kit ? (
        <AddPiecesDialog
          open={modal === 'add'}
          kit={kit}
          items={items}
          copy={copy}
          locale={locale}
          onClose={() => setModal(null)}
          onAdd={async (ids) => {
            setModal(null);
            await setPieces(kit, [...kit.items.map((p) => p.id), ...ids]);
          }}
        />
      ) : null}

      {kit ? (
        <AssignDialog
          open={modal === 'assign'}
          kit={kit}
          copy={copy}
          onClose={() => setModal(null)}
        />
      ) : null}
    </>
  );
}

// ── Edit ─────────────────────────────────────────────────────────────────────

/** Name and description save themselves; the name once the field is left, as others see it. */
function KitEditDialog({
  kit,
  copy,
  onChange,
  onClose,
}: {
  kit: GearKit;
  copy: GearKitsCopy;
  onChange: (kit: GearKit) => void;
  onClose: () => void;
}) {
  const g = copy.gear;
  const t = g.kits;
  const leaving: LeaveRef = useRef(null);
  const auto = useAutosave<
    { name: string; description: string },
    GearKit,
    { name?: string; description?: string | null }
  >({
    row: kit,
    draftOf: (row) => ({ name: row.name, description: row.description ?? '' }),
    patchOf: (field, draft, row) => {
      const made = kitPatch(field, draft, row);
      return made.ok ? made : { ok: false, message: g.sheet.problem.name };
    },
    revisionOf: () => undefined,
    save: (patch) => browserApi().patchGearKit(kit.id, patch),
    reload: async () => kit,
    describe: describeSave(copy.errors, t.failed),
    onSaved: onChange,
  });
  const { controller } = auto;
  const guard = useLeaveGuard(controller, leaving);
  const done = async () => {
    if (await mayLeave(leaving)) onClose();
  };
  return (
    <Dialog open onOpenChange={(o) => !o && void done()}>
      <DialogContent closeLabel={copy.common.close}>
        <DialogTitle>{t.edit}</DialogTitle>
        <form
          noValidate
          onBlur={() => void controller.flush()}
          onSubmit={(event) => {
            event.preventDefault();
            void done();
          }}
          className="mt-5 flex flex-col gap-4"
        >
          <div>
            <Label htmlFor="kit-name">{t.name}</Label>
            <Input
              id="kit-name"
              required
              maxLength={200}
              aria-invalid={auto.invalid.name ? true : undefined}
              value={auto.draft.name}
              onChange={(e) => controller.set('name', e.target.value, 'blur')}
            />
            <FieldError message={auto.invalid.name} />
          </div>
          <div>
            <Label htmlFor="kit-desc">{t.description}</Label>
            <Textarea
              id="kit-desc"
              value={auto.draft.description}
              onChange={(e) => controller.set('description', e.target.value)}
            />
          </div>
          <AutosaveBar
            auto={auto}
            copy={copy.common.autosave}
            onDiscard={
              guard.unsaved
                ? () => {
                    guard.discard();
                    onClose();
                  }
                : undefined
            }
          >
            <Button type="submit" variant="outline">
              {copy.common.done}
            </Button>
          </AutosaveBar>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ── New ──────────────────────────────────────────────────────────────────────

function KitFormDialog({
  open,
  copy,
  onClose,
  onSaved,
}: {
  open: boolean;
  copy: GearKitsCopy;
  onClose: () => void;
  onSaved: (kit: GearKit) => void;
}) {
  const t = copy.gear.kits;
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<FeedbackMessage | null>(null);

  useEffect(() => {
    if (open) {
      setName('');
      setDescription('');
      setMessage(null);
    }
  }, [open]);

  async function submit(event: React.SyntheticEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    try {
      const body = { name: name.trim(), description: description.trim() || null };
      onSaved(await browserApi().createGearKit(body));
    } catch (error) {
      setMessage({ tone: 'error', text: errorText(copy.errors, error, t.failed) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent closeLabel={copy.common.close}>
        <DialogTitle>{t.newTitle}</DialogTitle>
        <form onSubmit={submit} className="mt-5 flex flex-col gap-4">
          <div>
            <Label htmlFor="kit-name">{t.name}</Label>
            <Input id="kit-name" required value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div>
            <Label htmlFor="kit-desc">{t.description}</Label>
            <Textarea
              id="kit-desc"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </div>
          <Feedback message={message} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              {copy.common.cancel}
            </Button>
            <Button type="submit" disabled={busy || name.trim() === ''}>
              {busy ? t.creating : t.create}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ── Add pieces ───────────────────────────────────────────────────────────────

function AddPiecesDialog({
  open,
  kit,
  items,
  copy,
  locale,
  onClose,
  onAdd,
}: {
  open: boolean;
  kit: GearKit;
  items: GearItem[];
  copy: GearKitsCopy;
  locale: Locale;
  onClose: () => void;
  onAdd: (ids: string[]) => void;
}) {
  const g = copy.gear;
  const t = g.kits;
  const [query, setQuery] = useState('');
  const [picked, setPicked] = useState<string[]>([]);

  useEffect(() => {
    if (open) {
      setQuery('');
      setPicked([]);
    }
  }, [open]);

  const available = addablePieces(
    items,
    kit.items.map((p) => p.id),
  );
  const groups = groupByCategory(filterItems(available, { q: query }));
  const toggle = (id: string) =>
    setPicked((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]));

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent closeLabel={copy.common.close} className="max-h-[90dvh] overflow-y-auto">
        <DialogTitle>{t.addTitle}</DialogTitle>
        {available.length === 0 ? (
          <p className="mt-4 text-sm text-fg-muted">{t.nothingToAdd}</p>
        ) : (
          <div className="mt-4 flex flex-col gap-3">
            <label className="sr-only" htmlFor="kit-add-q">
              {t.searchPieces}
            </label>
            <Input
              id="kit-add-q"
              autoComplete="off"
              placeholder={g.shotGear.searchPlaceholder}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <div className="max-h-72 overflow-y-auto rounded-md border border-border">
              {groups.length === 0 ? (
                <p className="p-4 text-sm text-fg-muted">{g.shotGear.noMatch}</p>
              ) : (
                groups.map(({ category, items: own }) => (
                  <div key={category}>
                    <p className="label-mono bg-surface-2 px-3 py-1.5">
                      {g.categoryPlural[category]}
                    </p>
                    <ul>
                      {own.map((piece) => (
                        <li key={piece.id}>
                          <label className="flex cursor-pointer items-center gap-3 px-3 py-2 text-sm hover:bg-surface-2">
                            <input
                              type="checkbox"
                              checked={picked.includes(piece.id)}
                              onChange={() => toggle(piece.id)}
                            />
                            <CategoryIcon category={piece.category} className="text-fg-muted" />
                            <span className="min-w-0 flex-1 truncate">{piece.name}</span>
                            <span className="data-mono text-xs text-fg-muted">
                              {specLine(piece, g.inventory).text}
                            </span>
                          </label>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))
              )}
            </div>
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>
            {copy.common.cancel}
          </Button>
          <Button type="button" disabled={picked.length === 0} onClick={() => onAdd(picked)}>
            {plural(locale, t.addConfirm, picked.length)}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

// ── Assign to a shot ─────────────────────────────────────────────────────────

function AssignDialog({
  open,
  kit,
  copy,
  onClose,
}: {
  open: boolean;
  kit: GearKit;
  copy: GearKitsCopy;
  onClose: () => void;
}) {
  const t = copy.gear.kits;
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [slug, setSlug] = useState('');
  const [shots, setShots] = useState<Shot[] | null>(null);
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<FeedbackMessage | null>(null);
  const [doneCode, setDoneCode] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setSlug('');
    setShots(null);
    setCode('');
    setMessage(null);
    setDoneCode(null);
    let alive = true;
    browserApi()
      .projects()
      .then((rows) => {
        if (alive) setProjects(rows);
      })
      .catch((error) => {
        if (alive) setMessage({ tone: 'error', text: errorText(copy.errors, error, t.failed) });
      });
    return () => {
      alive = false;
    };
  }, [open, copy.errors, t.failed]);

  async function pickProject(next: string) {
    setSlug(next);
    setCode('');
    setShots(null);
    if (!next) return;
    try {
      setShots((await browserApi().project(next)).shots);
    } catch (error) {
      setMessage({ tone: 'error', text: errorText(copy.errors, error, t.failed) });
    }
  }

  async function assign() {
    setBusy(true);
    setMessage(null);
    try {
      await browserApi().addKitToShot(slug, code, kit.id);
      setDoneCode(code);
    } catch (error) {
      setMessage({ tone: 'error', text: errorText(copy.errors, error, t.failed) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent closeLabel={copy.common.close}>
        <DialogTitle>{t.assignTitle}</DialogTitle>
        <DialogDescription>{t.assignBody}</DialogDescription>
        <div className="mt-5 flex flex-col gap-4">
          {projects && projects.length === 0 ? (
            <p className="text-sm text-fg-muted">{t.noProjects}</p>
          ) : (
            <>
              <div>
                <Label htmlFor="assign-project">{t.project}</Label>
                <Select
                  id="assign-project"
                  value={slug}
                  onChange={(e) => pickProject(e.target.value)}
                >
                  <option value="">{t.chooseProject}</option>
                  {(projects ?? []).map((p) => (
                    <option key={p.slug} value={p.slug}>
                      {p.title}
                    </option>
                  ))}
                </Select>
              </div>
              <div>
                <Label htmlFor="assign-shot">{t.shot}</Label>
                <Select
                  id="assign-shot"
                  disabled={!slug || shots === null}
                  value={code}
                  onChange={(e) => {
                    setCode(e.target.value);
                    setDoneCode(null);
                  }}
                >
                  <option value="">{slug && shots === null ? t.loadingShots : t.chooseShot}</option>
                  {(shots ?? []).map((s) => (
                    <option key={s.code} value={s.code}>
                      {s.code} · {s.what ?? ''}
                    </option>
                  ))}
                </Select>
              </div>
            </>
          )}
          <Feedback message={message} />
          {doneCode ? (
            <p role="status" className="text-sm text-ok">
              {fmt(t.assigned, { code: doneCode })}{' '}
              <a
                className="underline"
                href={`/p/${encodeURIComponent(slug)}/planos/${encodeURIComponent(doneCode)}`}
              >
                {fmt(t.openShot, { code: doneCode })}
              </a>
            </p>
          ) : null}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              {copy.common.close}
            </Button>
            <Button type="button" disabled={busy || !slug || !code} onClick={assign}>
              {busy ? t.assigning : t.assignConfirm}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
