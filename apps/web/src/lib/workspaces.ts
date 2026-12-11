// SPDX-License-Identifier: AGPL-3.0-or-later
// Pure logic of the workspace switcher (Pen E98): who is listed, the initials, the project count,
// and what the «Crear espacio» row does. No DOM and no fetch, so it is unit-tested.
import type { Role } from './types.ts';

export interface WorkspaceItem {
  id: string;
  name: string;
  role: Role;
  active: boolean;
  /** Projects (not archived) the person sees in it. */
  project_count: number;
  /** An operator suspended it (ADR-054): shown, and entering it is refused. */
  suspended?: boolean;
}

/** Where «Ver ediciones» goes: the public description of the editions. */
export const EDITIONS_URL =
  'https://github.com/martincollado/lightwake/blob/develop/docs/configuration.md#editions-and-extensions';

/** One workspace (or none, or the list failed): there is nothing to switch to, so no switcher. */
export const showSwitcher = (items: readonly WorkspaceItem[] | null | undefined): boolean =>
  (items?.length ?? 0) > 1;

/** The workspace this session acts in; falls back to the one the `/v1/me` names. */
export function currentWorkspace(
  items: readonly WorkspaceItem[],
  currentId: string | null | undefined,
): WorkspaceItem | null {
  return items.find((w) => w.active) ?? items.find((w) => w.id === currentId) ?? null;
}

/**
 * Two letters for the square: the first letter of the first two significant words («Estudio
 * Quirós» → EQ, «Ruta del faro · cliente» → RF); a single word gives its first two letters.
 */
export function workspaceInitials(name: string): string {
  const words = name.split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  // connectors like «del» or «of» (short and lowercase) are not part of a monogram
  const significant = words.filter((w, i) => i === 0 || !(w.length <= 3 && w === w.toLowerCase()));
  const picked = significant.length > 1 ? significant : words;
  const [first = '', second = ''] = picked;
  const letters =
    picked.length > 1
      ? `${[...first][0] ?? ''}${[...second][0] ?? ''}`
      : [...first].slice(0, 2).join('');
  return (letters || '?').toUpperCase();
}

/** «1 proyecto» / «6 proyectos» from the two templates of the copy (`{n}` is replaced). */
export function projectCountLabel(n: number, copy: { one: string; other: string }): string {
  return (n === 1 ? copy.one : copy.other).replace('{n}', String(n));
}

export type CreateRow =
  | { kind: 'hidden' }
  | { kind: 'available' }
  | { kind: 'locked'; edition: string };

/**
 * What the last row of the menu does. Only an owner creates a workspace, so for anybody else the
 * row is not offered. For an owner the API says whether the edition still allows one
 * (`can_create_workspace`); when it does not, the row is dimmed with the reason.
 */
export function createRow(input: {
  role: Role | null | undefined;
  canCreate: boolean | null | undefined;
  edition: string | null | undefined;
}): CreateRow {
  if (input.role !== 'owner') return { kind: 'hidden' };
  if (input.canCreate) return { kind: 'available' };
  return { kind: 'locked', edition: input.edition ?? 'community' };
}

/** Trims and collapses the spaces of a name, as the API does; empty means "not yet". */
export const cleanName = (raw: string): string => raw.replace(/\s+/g, ' ').trim();

/** `single`: one workspace, shown as an always-visible row; `multi`: the selector of two or more. */
export type SwitcherMode = 'single' | 'multi';

/** What clicking the row does: open the menu, open the create dialog, or nothing (informative). */
export type RowAction = 'menu' | 'dialog' | 'none';

/**
 * With ONE workspace the row is a button only if the person can create another one: a compact menu
 * on desktop, the create dialog straight away on a phone (Pen E98c, M98c). Otherwise it only
 * informs (E98g). With 2+ workspaces it is always today's selector.
 */
export function rowAction(mode: SwitcherMode, create: CreateRow, mobile: boolean): RowAction {
  if (mode === 'multi') return 'menu';
  if (create.kind !== 'available') return 'none';
  return mobile ? 'dialog' : 'menu';
}

export interface SwitcherModel {
  mode: SwitcherMode;
  current: WorkspaceItem;
  items: WorkspaceItem[];
  create: CreateRow;
}

/**
 * What the sidebars hand to the switcher; `null` only when the list failed or is empty. With one
 * workspace the row is still shown (mode `single`), and there the create row is either
 * available or not offered at all (a locked edition makes the row informative, no lock row).
 */
export function switcherModel(
  items: readonly WorkspaceItem[] | null | undefined,
  me: {
    role: Role;
    workspace: { id: string };
    edition?: string;
    can_create_workspace?: boolean;
  } | null,
): SwitcherModel | null {
  if (!items || items.length === 0) return null;
  const current = currentWorkspace(items, me?.workspace.id);
  if (!current) return null;
  const mode: SwitcherMode = showSwitcher(items) ? 'multi' : 'single';
  const create = createRow({
    role: me?.role,
    canCreate: me?.can_create_workspace,
    edition: me?.edition,
  });
  return {
    mode,
    current,
    items: [...items],
    create: mode === 'single' && create.kind === 'locked' ? { kind: 'hidden' } : create,
  };
}
