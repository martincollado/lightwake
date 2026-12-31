// SPDX-License-Identifier: AGPL-3.0-or-later
// The quick picker of a shot's site: a combobox over «My sites» and the project's sites that also
// adds what is not there, without leaving the sheet. Focus stays in the input while the arrows walk
// the list (aria-activedescendant). The panel floats under the field when its card is wide enough
// and sits inline on a phone. The logic is lib/places.ts.
import { Plus, Search } from 'lucide-react';
import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import {
  addLabel,
  type PickerList,
  type PlaceOption,
  pickerKey,
  type Role,
} from '../../lib/places.ts';
import type { SiteSetting } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import { Input } from '../ui/input.tsx';
import { SettingIcon, SettingToggle } from './SettingToggle.tsx';

export interface ComboboxCopy {
  shotSites: Messages['shotSites'];
  settings: Messages['sitesEdit']['fields'];
}

interface PanelProps {
  id: string;
  list: PickerList;
  active: number;
  query: string;
  role: Role;
  setting: SiteSetting;
  busy: boolean;
  placesFailed: boolean;
  shared?: boolean;
  /** The text of the add button when it is not the one of a single shot. */
  addText?: string;
  onSetting: (setting: SiteSetting) => void;
  onPick: (option: PlaceOption) => void;
  onAdd: () => void;
  onRetry: () => void;
  copy: ComboboxCopy;
  /** Keep the list in the flow instead of floating it under the field. */
  inline?: boolean;
}

export const optionId = (listId: string, option: PlaceOption) =>
  `${listId}-${option.group}-${option.id}`;

/** The popup of the combobox: the list, and «Add «X»» when the name is new. */
export function PickerPanel({
  id,
  list,
  active,
  query,
  role,
  setting,
  busy,
  placesFailed,
  shared = false,
  addText,
  onSetting,
  onPick,
  onAdd,
  onRetry,
  copy,
  inline = false,
}: PanelProps) {
  const t = copy.shotSites;
  const groups = (['mine', 'project'] as const)
    .map((group) => ({
      group,
      label: group === 'mine' ? t.mine : t.inProject,
      options: list.options.filter((o) => o.group === group),
    }))
    .filter((g) => g.options.length > 0);
  const activeOption = list.options[active];
  return (
    // Pressing inside the popup must not take the focus (and the phone's keyboard) off the field.
    // biome-ignore lint/a11y/noStaticElementInteractions: only keeps the focus where it is.
    <div
      className={cn(
        'mt-2 flex flex-col',
        !inline &&
          '@min-[360px]:absolute @min-[360px]:inset-x-0 @min-[360px]:top-full @min-[360px]:z-30 @min-[360px]:overflow-hidden @min-[360px]:rounded-md @min-[360px]:border @min-[360px]:border-control-border @min-[360px]:bg-surface @min-[360px]:shadow-[0_20px_60px_rgb(0_0_0/0.5)]',
      )}
      onMouseDown={(event) => event.preventDefault()}
    >
      <div
        id={id}
        role="listbox"
        aria-label={t.list}
        className="max-h-[min(20rem,50dvh)] overflow-y-auto"
      >
        {groups.map(({ group, label, options }) => (
          // biome-ignore lint/a11y/useSemanticElements: a group of options inside a listbox.
          <div key={group} role="group" aria-labelledby={`${id}-${group}`}>
            <div id={`${id}-${group}`} className="px-3 pt-2.5 pb-1 text-xs text-fg-muted">
              {label}
            </div>
            {options.map((option) => (
              // biome-ignore lint/a11y/useKeyWithClickEvents: the keys are handled by the input.
              // biome-ignore lint/a11y/useFocusableInteractive: focus stays in the input.
              <div
                key={option.id}
                id={optionId(id, option)}
                role="option"
                aria-selected={option === activeOption}
                onClick={() => !busy && onPick(option)}
                className={cn(
                  'flex min-h-12 cursor-pointer items-center gap-3 rounded-sm px-3 py-2 text-sm hover:bg-surface-2 @min-[360px]:min-h-9 @min-[360px]:rounded-none pointer-coarse:min-h-11',
                  option === activeOption && 'bg-accent-soft hover:bg-accent-soft',
                )}
              >
                <SettingIcon setting={option.setting} className="text-fg-muted" />
                <span className="min-w-0 flex-1 break-words">
                  {option.name}
                  {shared && option.details ? (
                    <span className="block text-xs text-fg-muted">{t.sharesDetails}</span>
                  ) : null}
                </span>
                {option.setting ? (
                  <span className="shrink-0 text-xs text-fg-muted">
                    {copy.settings[option.setting]}
                  </span>
                ) : null}
              </div>
            ))}
          </div>
        ))}
      </div>

      {placesFailed ? (
        <div className="flex flex-wrap items-center gap-2 px-3 py-2">
          <p role="alert" className="text-sm text-warn">
            {t.placesFailed}
          </p>
          <Button type="button" variant="outline" size="sm" onClick={onRetry}>
            {t.retry}
          </Button>
        </div>
      ) : null}

      {list.canAdd ? (
        <div
          className={cn(
            'flex flex-col gap-2 py-2 @min-[360px]:p-3',
            list.options.length > 0 && 'border-t border-border',
          )}
        >
          <p className="flex min-w-0 items-center gap-2 text-sm font-medium">
            <Plus className="size-4 shrink-0 text-accent" aria-hidden="true" />
            <span className="min-w-0 break-words">{fmt(t.add, { name: query.trim() })}</span>
          </p>
          <SettingToggle value={setting} onChange={onSetting} copy={copy.settings} hideLegend />
          <Button
            type="button"
            className="h-12 w-full @min-[360px]:h-10"
            disabled={busy}
            onClick={onAdd}
          >
            {addText ?? (role === 'primary' ? t.addToShot : t.addAsPlanB)}
          </Button>
          <p className="text-xs text-fg-muted">{t.privacy}</p>
        </div>
      ) : list.taken ? (
        <p className="px-3 py-2 text-sm text-fg-muted">{t.alreadyHere}</p>
      ) : query.trim() === '' ? (
        <p
          className={cn(
            'flex items-center gap-3 px-3 py-2.5 text-xs text-fg-muted',
            list.options.length > 0 && 'border-t border-border',
          )}
        >
          <Plus className="size-4 shrink-0 text-accent" aria-hidden="true" />
          {t.typeToAdd}
        </p>
      ) : null}
    </div>
  );
}

interface Props {
  /** The accessible name of the field. */
  label: string;
  role: Role;
  listFor: (query: string) => PickerList;
  busy: boolean;
  placesFailed: boolean;
  shared?: boolean;
  /** How many shots a choice reaches (the bulk bar); one when absent. */
  shots?: number;
  onRetry: () => void;
  onPick: (option: PlaceOption) => void;
  onAdd: (name: string, setting: SiteSetting) => void;
  /** Present when the field replaces something («Change», plan B): Escape on a closed list goes back. */
  onCancel?: () => void;
  /** Open with the focus in the field. */
  autoFocus?: boolean;
  locale: Locale;
  copy: ComboboxCopy;
  inline?: boolean;
}

export default function PlaceCombobox({
  label,
  role,
  listFor,
  busy,
  placesFailed,
  shared,
  shots,
  onRetry,
  onPick,
  onAdd,
  onCancel,
  autoFocus = false,
  locale,
  copy,
  inline,
}: Props) {
  const t = copy.shotSites;
  const id = useId();
  const listId = `${id}-list`;
  const root = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  /** null: follow the exact match of what is typed. */
  const [highlighted, setHighlighted] = useState<number | null>(null);
  const [setting, setSetting] = useState<SiteSetting>('interior');
  const list = listFor(query);
  const active = highlighted ?? list.exact;
  const activeOption = open ? list.options[active] : undefined;
  const activeId = activeOption ? optionId(listId, activeOption) : undefined;

  useLayoutEffect(() => {
    if (autoFocus) input.current?.focus();
  }, [autoFocus]);

  // A click elsewhere closes the list. `click`, not `pointerdown`: on a phone the list is inline,
  // and closing it before the click lands would move the target under the finger.
  useEffect(() => {
    if (!open) return;
    const outside = (event: Event) => {
      if (root.current && !event.composedPath().includes(root.current)) setOpen(false);
    };
    document.addEventListener('click', outside, true);
    return () => document.removeEventListener('click', outside, true);
  }, [open]);

  useEffect(() => {
    if (activeId) document.getElementById(activeId)?.scrollIntoView({ block: 'nearest' });
  }, [activeId]);

  const add = () => {
    if (!busy && list.canAdd) onAdd(query, setting);
  };

  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: only watches the focus leave the widget.
    <div
      ref={root}
      className="relative"
      onBlur={(event) => {
        const next = event.relatedTarget;
        if (next && !root.current?.contains(next)) setOpen(false);
      }}
    >
      <div className="relative">
        <Search
          className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-fg-muted"
          aria-hidden="true"
        />
        <Input
          ref={input}
          type="text"
          role="combobox"
          aria-label={label}
          aria-expanded={open}
          aria-controls={open ? listId : undefined}
          aria-autocomplete="list"
          aria-activedescendant={activeId}
          autoComplete="off"
          autoCorrect="off"
          spellCheck={false}
          enterKeyHint="done"
          maxLength={300}
          placeholder={t.search}
          className="h-12 pl-9 text-base @min-[360px]:h-10 @min-[360px]:text-sm pointer-coarse:min-h-11 pointer-coarse:text-base"
          value={query}
          onFocus={() => setOpen(true)}
          onClick={() => setOpen(true)}
          onChange={(event) => {
            setQuery(event.target.value);
            setHighlighted(null);
            setOpen(true);
          }}
          onKeyDown={(event) => {
            const { key } = event;
            if (event.nativeEvent.isComposing) return;
            if (key === 'Escape') {
              event.preventDefault();
              if (open) setOpen(false);
              else if (query) setQuery('');
              else onCancel?.();
              return;
            }
            if (key !== 'ArrowDown' && key !== 'ArrowUp' && key !== 'Enter') return;
            event.preventDefault();
            if (!open) {
              setOpen(true);
              return;
            }
            const step = pickerKey(key, active, list);
            if (step.do === 'highlight') setHighlighted(step.active);
            else if (step.do === 'add') add();
            else if (step.do === 'pick' && !busy) {
              const option = list.options[step.index];
              if (option) onPick(option);
            }
          }}
        />
      </div>
      <p className="sr-only" role="status">
        {open && query.trim()
          ? [
              plural(locale, t.results, list.options.length),
              list.canAdd ? fmt(t.add, { name: query.trim() }) : '',
            ]
              .filter(Boolean)
              .join('. ')
          : ''}
      </p>
      {open ? (
        <PickerPanel
          inline={inline}
          id={listId}
          list={list}
          active={active}
          query={query}
          role={role}
          setting={setting}
          busy={busy}
          placesFailed={placesFailed}
          shared={shared}
          addText={addLabel(locale, t, role, shots)}
          onSetting={setSetting}
          onPick={onPick}
          onAdd={add}
          onRetry={onRetry}
          copy={copy}
        />
      ) : null}
    </div>
  );
}
