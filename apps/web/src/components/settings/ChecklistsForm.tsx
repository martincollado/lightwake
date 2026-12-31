// SPDX-License-Identifier: AGPL-3.0-or-later
// E90g · Template lists: three cards, one row per line (grip, text, remove), "add a line". The lists
// save themselves (a removed line can be taken back); apart, "apply the saved template to a project
// that already exists". Rows reorder by dragging the grip or with Alt+↑/↓. Only the owner edits;
// everybody else sees the lines read-only.
import { GripVertical, ListPlus, Plus, X } from 'lucide-react';
import { useCallback, useRef, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { describeSave } from '../../lib/autosaveError.ts';
import {
  type Checklists,
  checklistPatch,
  LINE_MAX,
  saveChecklists,
} from '../../lib/autosaveSettings.ts';
import { fmt, plural } from '../../lib/i18n/index.ts';
import { cleanRows, moveRow } from '../../lib/settings.ts';
import type { WorkspaceSettings } from '../../lib/types.ts';
import { useAutosave } from '../../lib/useAutosave.ts';
import { cn } from '../../lib/utils.ts';
import AutosaveBar, { FieldError } from '../ui/AutosaveBar.tsx';
import { Button } from '../ui/button.tsx';
import { Label, Select } from '../ui/input.tsx';
import UndoToast from '../ui/UndoToast.tsx';
import { Panel } from './Panel.tsx';
import { Feedback, type Message, type SettingsCopy } from './shared.tsx';

type Key = 'before_leaving' | 'sounds' | 'permits';
const KEYS: Key[] = ['before_leaving', 'sounds', 'permits'];

function ListCard({
  title,
  emptyHint,
  rows,
  canEdit,
  copy,
  locale,
  onChange,
  onRemove,
  onBlur,
  invalid,
}: {
  title: string;
  emptyHint: string;
  rows: string[];
  canEdit: boolean;
  copy: SettingsCopy;
  locale: 'es' | 'en';
  onChange: (rows: string[]) => void;
  onRemove: (index: number) => void;
  onBlur: () => void;
  invalid: string | undefined;
}) {
  const t = copy.settings.checklists;
  const inputs = useRef<(HTMLInputElement | null)[]>([]);
  const [dragging, setDragging] = useState<number | null>(null);
  const [over, setOver] = useState<number | null>(null);
  const count = cleanRows(rows).length;

  const focusRow = (index: number) => setTimeout(() => inputs.current[index]?.focus(), 0);

  return (
    <Panel
      title={title}
      aside={
        <span className="text-fg-muted text-[0.8125rem]">{plural(locale, t.lines, count)}</span>
      }
    >
      {rows.length === 0 ? (
        // Say what goes here, so an empty list is not just "0 lines".
        <p className="text-fg-muted text-[0.8125rem]">{emptyHint}</p>
      ) : null}
      <ul className="flex flex-col gap-2">
        {rows.map((row, index) => (
          <li
            // biome-ignore lint/suspicious/noArrayIndexKey: rows are positional and have no id
            key={index}
            onDragOver={(event) => {
              if (dragging === null) return;
              event.preventDefault();
              setOver(index);
            }}
            onDrop={(event) => {
              event.preventDefault();
              if (dragging !== null) onChange(moveRow(rows, dragging, index));
              setDragging(null);
              setOver(null);
            }}
            className={cn(
              'bg-bg border-control-border flex items-center gap-1 rounded-md border pr-1',
              over === index && dragging !== index && 'border-accent',
              dragging === index && 'opacity-50',
            )}
          >
            {canEdit ? (
              <span
                draggable
                aria-hidden="true"
                onDragStart={() => setDragging(index)}
                onDragEnd={() => {
                  setDragging(null);
                  setOver(null);
                }}
                className="text-fg-muted flex h-11 w-8 shrink-0 cursor-grab items-center justify-center"
              >
                <GripVertical className="size-4" />
              </span>
            ) : null}
            <input
              ref={(el) => {
                inputs.current[index] = el;
              }}
              value={row}
              disabled={!canEdit}
              placeholder={t.placeholder}
              maxLength={LINE_MAX}
              onBlur={onBlur}
              aria-label={fmt(t.rowLabel, { list: title, n: index + 1 })}
              onChange={(event) =>
                onChange(rows.map((r, i) => (i === index ? event.target.value : r)))
              }
              onKeyDown={(event) => {
                if (event.altKey && (event.key === 'ArrowUp' || event.key === 'ArrowDown')) {
                  event.preventDefault();
                  const to = index + (event.key === 'ArrowUp' ? -1 : 1);
                  onChange(moveRow(rows, index, to));
                  focusRow(Math.max(0, Math.min(rows.length - 1, to)));
                }
                if (event.key === 'Enter' && canEdit) {
                  event.preventDefault();
                  onChange([...rows.slice(0, index + 1), '', ...rows.slice(index + 1)]);
                  focusRow(index + 1);
                }
              }}
              className={cn(
                'placeholder:text-fg-muted h-11 min-w-0 flex-1 bg-transparent text-sm outline-none focus-visible:ring-2 focus-visible:ring-accent rounded-md',
                canEdit ? 'pl-0' : 'pl-3',
              )}
            />
            {canEdit ? (
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="size-9"
                aria-label={fmt(t.removeRow, { text: row || `${index + 1}` })}
                onClick={() => onRemove(index)}
              >
                <X aria-hidden="true" />
              </Button>
            ) : null}
          </li>
        ))}
      </ul>
      {canEdit ? (
        <Button
          type="button"
          variant="outline"
          className={cn(
            'w-full justify-start text-fg-muted',
            rows.length > 0 && 'mt-2',
            rows.length === 0 && 'mt-3',
          )}
          onClick={() => {
            onChange([...rows, '']);
            focusRow(rows.length);
          }}
        >
          <Plus aria-hidden="true" />
          {t.addLine}
        </Button>
      ) : null}
      <FieldError message={invalid} />
    </Panel>
  );
}

export default function ChecklistsForm({
  initial,
  projects,
  canEdit,
  locale,
  copy,
}: {
  initial: WorkspaceSettings['checklists'];
  projects: { slug: string; title: string }[];
  canEdit: boolean;
  locale: 'es' | 'en';
  copy: SettingsCopy;
}) {
  const t = copy.settings.checklists;
  const auto = useAutosave<Checklists, Checklists, Partial<Checklists>>({
    row: initial,
    draftOf: (row) => ({ ...row }),
    patchOf: (field, draft, row) => {
      const made = checklistPatch(field, draft, row);
      return made.ok ? made : { ok: false, message: t.tooLong };
    },
    revisionOf: () => undefined,
    save: saveChecklists,
    reload: async () => (await browserApi().settings()).checklists,
    describe: describeSave(copy.errors, copy.settings.saveFailed),
  });
  const { controller, draft: rows } = auto;
  const [removed, setRemoved] = useState<{ key: Key; index: number; text: string } | null>(null);
  const closeUndo = useCallback(() => setRemoved(null), []);
  const [slug, setSlug] = useState(projects[0]?.slug ?? '');
  const [applyBusy, setApplyBusy] = useState(false);
  const [applyMessage, setApplyMessage] = useState<Message>(null);
  const titles: Record<Key, string> = {
    before_leaving: t.beforeLeaving,
    sounds: t.sounds,
    permits: t.permits,
  };

  function remove(key: Key, index: number) {
    const text = rows[key][index] ?? '';
    if (text.trim()) setRemoved({ key, index, text });
    controller.set(
      key,
      rows[key].filter((_, i) => i !== index),
      true,
    );
  }

  function undo() {
    if (!removed) return;
    const next = [...controller.snapshot().draft[removed.key]];
    next.splice(removed.index, 0, removed.text);
    controller.set(removed.key, next, true);
    setRemoved(null);
  }

  async function apply() {
    setApplyBusy(true);
    setApplyMessage(null);
    try {
      // the template applied is the stored one: what is waiting is saved first
      if (!(await controller.flush())) return;
      const { added } = await browserApi().applyChecklistTemplate(slug);
      const n = Object.values(added).reduce((sum, value) => sum + value, 0);
      setApplyMessage({ tone: 'ok', text: n === 0 ? t.appliedNone : fmt(t.applied, { n }) });
    } catch (error) {
      const kind = error instanceof ApiError ? error.kind : 'unknown';
      setApplyMessage({ tone: 'error', text: copy.errors[kind] });
    } finally {
      setApplyBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-5">
      <div className="grid items-start gap-5 @3xl:grid-cols-3">
        {KEYS.map((key) => (
          <ListCard
            key={key}
            title={titles[key]}
            emptyHint={t.empty[key]}
            rows={rows[key]}
            canEdit={canEdit}
            copy={copy}
            locale={locale}
            invalid={auto.invalid[key]}
            onBlur={() => void controller.flush()}
            onRemove={(index) => remove(key, index)}
            onChange={(next) => {
              if (canEdit) controller.set(key, next);
            }}
          />
        ))}
      </div>

      {canEdit ? (
        <AutosaveBar auto={auto} copy={copy.common.autosave} />
      ) : (
        <p className="text-fg-muted text-sm">{copy.settings.ownerOnly}</p>
      )}
      {removed ? (
        <UndoToast
          message={t.removedRow}
          undoLabel={copy.common.undo}
          closeLabel={copy.common.close}
          onUndo={undo}
          onClose={closeUndo}
        />
      ) : null}

      {/* Its own block, after the save action: it works on the stored template. */}
      <div className="border-border border-t pt-6">
        <Panel>
          <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-4">
            <div className="min-w-0 flex-1 basis-60">
              <h3 className="font-display text-base font-medium">{t.applyTitle}</h3>
              <p className="text-fg-muted mt-0.5 text-[0.8125rem]">{t.applyBody}</p>
            </div>
            {projects.length === 0 ? (
              <p className="text-fg-muted text-sm">{t.noProjects}</p>
            ) : (
              <div className="flex flex-wrap items-center gap-3">
                <div className="min-w-52">
                  <Label htmlFor="tpl-project" className="sr-only">
                    {t.project}
                  </Label>
                  <Select
                    id="tpl-project"
                    value={slug}
                    onChange={(event) => setSlug(event.target.value)}
                  >
                    {projects.map((project) => (
                      <option key={project.slug} value={project.slug}>
                        {project.title}
                      </option>
                    ))}
                  </Select>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  disabled={slug === '' || applyBusy || Object.keys(auto.invalid).length > 0}
                  onClick={apply}
                >
                  <ListPlus aria-hidden="true" />
                  {t.apply}
                </Button>
              </div>
            )}
          </div>
          {applyMessage ? (
            <div className="mt-3">
              <Feedback message={applyMessage} />
            </div>
          ) : null}
        </Panel>
      </div>
    </div>
  );
}
