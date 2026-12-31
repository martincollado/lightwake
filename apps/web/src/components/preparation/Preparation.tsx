// SPDX-License-Identifier: AGPL-3.0-or-later
// «Preparation»: what has to be settled before the shoot. The dates on top, then permits, people
// and lists. This island owns the data: every write reads it again, and so does a change made by
// someone else, without touching what is being typed.
import { ListPlus, Plus } from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { browserApi } from '../../lib/api.ts';
import type { GearItem } from '../../lib/gear.ts';
import { fmt, type Locale, plural } from '../../lib/i18n/index.ts';
import {
  emptyPerson,
  parseTab,
  permitRows,
  shownLists,
  TABS,
  type Tab,
  undoneLines,
  unsignedReleases,
} from '../../lib/preparation.ts';
import type { ChecklistRow, ProjectDoc, ProjectPerson } from '../../lib/types.ts';
import { useLiveRefresh, useLiveRefresher } from '../live/useLive.ts';
import { Button } from '../ui/button.tsx';
import { UnderlineTabs } from '../ui/UnderlineTabs.tsx';
import DatesCard from './DatesCard.tsx';
import ListsTab from './ListsTab.tsx';
import PeopleTab from './PeopleTab.tsx';
import PermitsTab from './PermitsTab.tsx';
import { type Ctx, errorText, type PrepCopy } from './shared.tsx';
import { PermitSheet, PersonSheet } from './sheets.tsx';

export interface PreparationData {
  doc: ProjectDoc;
  people: ProjectPerson[];
  checklists: ChecklistRow[];
  gear: GearItem[];
}

type DistributiveOmit<T, K extends string> = T extends unknown ? Omit<T, K> : never;

type OpenSheet =
  | { kind: 'permit'; id: string | null; preset?: string[]; focusContact?: boolean; n: number }
  | { kind: 'person'; id: string | null; n: number };

export default function Preparation({
  slug,
  canEdit,
  locale,
  initial,
  initialTab,
  copy,
}: {
  slug: string;
  canEdit: boolean;
  locale: Locale;
  initial: PreparationData;
  initialTab: Tab;
  copy: PrepCopy;
}) {
  const t = copy.preparation;
  const api = useMemo(() => browserApi(), []);
  const [data, setData] = useState(initial);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [tab, setTab] = useState(initialTab);
  const [sheet, setSheet] = useState<OpenSheet | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const reads = useRef(0);
  const writing = useRef(0);
  const opened = useRef(0);
  const returnFocus = useRef<HTMLElement | null>(null);

  // The newest read wins, and none that started before a write of ours: it would undo it on screen.
  const load = useCallback(async () => {
    const mine = ++reads.current;
    try {
      const [doc, people, checklists, gear] = await Promise.all([
        api.project(slug),
        api.people(slug),
        api.checklists(slug),
        api.gearChecklist(slug).then(
          (g) => g.items,
          () => null,
        ),
      ]);
      if (mine !== reads.current || writing.current > 0) return;
      setData((now) => ({ doc, people, checklists, gear: gear ?? now.gear }));
      setLoadError(null);
    } catch (error) {
      if (mine === reads.current) setLoadError(errorText(copy, error));
    }
  }, [api, slug, copy]);

  const write = useCallback(
    async <T,>(run: () => Promise<T>): Promise<T> => {
      writing.current += 1;
      reads.current += 1;
      try {
        return await run();
      } finally {
        writing.current -= 1;
        void load();
      }
    },
    [load],
  );

  useLiveRefresh(slug, ['preparation'], () => void load());
  useLiveRefresher(slug, ['preparation'], load);

  const setRows = useCallback(
    (change: (rows: ChecklistRow[]) => ChecklistRow[]) =>
      setData((now) => ({ ...now, checklists: change(now.checklists) })),
    [],
  );

  // The tab lives in the address: it can be linked, and survives a reload and «Back».
  useEffect(() => {
    const back = () => {
      setSheet(null);
      setTab(parseTab(new URLSearchParams(window.location.search).get('tab')));
    };
    window.addEventListener('popstate', back);
    return () => window.removeEventListener('popstate', back);
  }, []);
  const choose = (next: Tab) => {
    if (next === tab) return;
    const url = new URL(window.location.href);
    if (next === 'permits') url.searchParams.delete('tab');
    else url.searchParams.set('tab', next);
    window.history.pushState(window.history.state, '', url);
    setTab(next);
    setNotice(null);
  };
  useEffect(() => {
    // The breadcrumb is drawn by the page, not by React.
    const crumb = document.querySelector('.topbar-lead [aria-current="page"]');
    if (crumb) crumb.textContent = t.tabs[tab];
  }, [tab, t]);

  const [slots, setSlots] = useState<{ actions: Element | null; bar: Element | null }>({
    actions: null,
    bar: null,
  });
  useEffect(() => {
    setSlots({
      actions: document.getElementById('prep-actions'),
      bar: document.getElementById('prep-bar-action'),
    });
  }, []);

  const rows = useMemo(() => permitRows(data.doc.permits, data.doc.shots), [data.doc]);
  const ctx: Ctx = { slug, canEdit, locale, copy, doc: data.doc, api, write };

  const open = (next: DistributiveOmit<OpenSheet, 'n'>) => {
    returnFocus.current = document.activeElement as HTMLElement | null;
    opened.current += 1;
    setSheet({ ...next, n: opened.current } as OpenSheet);
  };
  const newPermit = (preset?: string[]) => open({ kind: 'permit', id: null, preset });
  const newPerson = () => open({ kind: 'person', id: null });

  const bringTemplate = async () => {
    setNotice(null);
    try {
      const { added } = await write(() =>
        api.applyChecklistTemplate(slug, shownLists(data.doc.project.kind)),
      );
      const n = Object.values(added).reduce((sum, count) => sum + count, 0);
      setNotice(n ? plural(locale, t.lists.templateAdded, n) : t.lists.templateNothing);
    } catch (error) {
      setNotice(errorText(copy, error));
    }
  };

  const counts: Record<Tab, number> = {
    permits: rows.filter((r) => r.status === 'not_requested').length,
    people: unsignedReleases(data.people),
    lists: undoneLines(data.checklists, data.doc.project.kind),
  };
  const addLabel = tab === 'permits' ? t.permits.add : tab === 'people' ? t.people.add : null;
  const add = () => (tab === 'permits' ? newPermit() : newPerson());
  const firstList = () =>
    document.querySelector<HTMLInputElement>('[data-add-line="before_leaving"]')?.focus();
  // With no dates, setting them is the screen's main action.
  const dated = Boolean(data.doc.project.shoot_from || data.doc.project.shoot_to);

  const permit = sheet?.kind === 'permit' ? (rows.find((r) => r.id === sheet.id) ?? null) : null;
  const person =
    sheet?.kind === 'person' ? (data.people.find((p) => p.id === sheet.id) ?? null) : null;

  return (
    <div className="@container flex flex-col gap-5">
      <div>
        <h1 className="font-display text-3xl">{t.title}</h1>
        <p className="text-fg-muted mt-1 text-sm max-md:hidden">{t.subtitle}</p>
      </div>
      <DatesCard ctx={ctx} />
      <UnderlineTabs
        label={t.tabsLabel}
        value={tab}
        onChange={choose}
        tabClassName="max-md:flex-1 max-md:justify-center"
        tabs={TABS.map((id) => ({
          id,
          label: t.tabs[id],
          count: counts[id] ? (
            <>
              <span className="font-sans @xl:hidden">{counts[id]}</span>
              <span className="hidden font-sans @xl:inline">
                {plural(locale, t.tabNotes[id], counts[id])}
              </span>
            </>
          ) : undefined,
        }))}
      />
      {loadError ? (
        <div className="flex flex-wrap items-center gap-2">
          <p role="alert" className="text-destructive text-sm">
            {t.loadFailed} {loadError}
          </p>
          <Button type="button" variant="outline" onClick={() => void load()}>
            {t.retry}
          </Button>
        </div>
      ) : null}
      {notice ? (
        <p role="status" className="text-sm">
          {notice}
        </p>
      ) : null}
      <div role="tabpanel" aria-label={t.tabs[tab]}>
        {tab === 'permits' ? (
          <PermitsTab
            ctx={ctx}
            rows={rows}
            onOpen={(id, focusContact) => open({ kind: 'permit', id, focusContact })}
            onNew={newPermit}
          />
        ) : tab === 'people' ? (
          <PeopleTab
            ctx={ctx}
            people={data.people}
            onOpen={(id) => open({ kind: 'person', id })}
            onNew={newPerson}
          />
        ) : (
          <ListsTab ctx={ctx} rows={data.checklists} setRows={setRows} gear={data.gear} />
        )}
      </div>

      {sheet?.kind === 'permit' && (sheet.id === null || permit) ? (
        <PermitSheet
          key={sheet.n}
          ctx={ctx}
          permit={permit}
          preset={sheet.preset}
          focusContact={sheet.focusContact}
          onClose={() => setSheet(null)}
          returnFocus={returnFocus}
        />
      ) : null}
      {sheet?.kind === 'person' && (sheet.id === null || person) ? (
        <PersonSheet
          key={sheet.n}
          ctx={ctx}
          person={person}
          people={data.people}
          blank={emptyPerson()}
          onClose={() => setSheet(null)}
          returnFocus={returnFocus}
        />
      ) : null}

      {canEdit && slots.actions
        ? createPortal(
            addLabel ? (
              <Button
                type="button"
                variant={tab === 'permits' && !dated ? 'outline' : 'default'}
                className="max-md:hidden"
                onClick={add}
              >
                <Plus aria-hidden="true" />
                {addLabel}
              </Button>
            ) : (
              <Button type="button" variant="outline" onClick={() => void bringTemplate()}>
                <ListPlus aria-hidden="true" />
                {t.lists.fromTemplate}
              </Button>
            ),
            slots.actions,
          )
        : null}
      {canEdit && slots.bar
        ? createPortal(
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="text-fg size-11"
              aria-label={addLabel ?? fmt(t.lists.addTo, { list: t.lists.before_leaving })}
              onClick={addLabel ? add : firstList}
            >
              <Plus className="size-5" aria-hidden="true" />
            </Button>,
            slots.bar,
          )
        : null}
    </div>
  );
}
