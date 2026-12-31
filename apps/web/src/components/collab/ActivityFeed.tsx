// SPDX-License-Identifier: AGPL-3.0-or-later
// The project's activity page (DESIGN.md §6g · E79a): the audit trail of the project by day, with
// the person, type and period filters, «Cargar 20 más», entity links and field detail. It never shows
// anyone's assistant conversations. The first page comes from the server; filters ask again.
import {
  ArrowUpRight,
  Calendar,
  CircleCheck,
  CircleDollarSign,
  Clapperboard,
  Diamond,
  Folder,
  LayoutGrid,
  MapPin,
  MessageSquare,
  UserCheck,
} from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  activityDetail,
  activitySentence,
  entityHref,
  entityLabel,
} from '../../lib/activityText.ts';
import { browserApi } from '../../lib/api.ts';
import {
  ACTIVITY_TYPES,
  type ActivityItem,
  type ActivityPage,
  type ActivityType,
  dayLabel,
  groupByDay,
} from '../../lib/collab.ts';
import { fmt } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { PersonAvatar } from '../access/Avatar.tsx';
import { useLiveRefresh } from '../live/useLive.ts';
import { Button } from '../ui/button.tsx';
import { Select } from '../ui/input';
import type { CollabCopy } from './shared.ts';

export const TYPE_ICON: Record<ActivityType, typeof Clapperboard> = {
  plano: Clapperboard,
  sitio: MapPin,
  comentario: MessageSquare,
  hilo_resuelto: CircleCheck,
  gasto: CircleDollarSign,
  acceso: UserCheck,
  propuesta: Diamond,
  lienzo: LayoutGrid,
  proyecto: Folder,
};
export const TYPE_TONE: Record<ActivityType, string> = {
  plano: 'text-fg-muted',
  sitio: 'text-fg-muted',
  comentario: 'text-fg-muted',
  hilo_resuelto: 'text-ok',
  gasto: 'text-fg-muted',
  acceso: 'text-fg-muted',
  propuesta: 'text-ok',
  lienzo: 'text-fg-muted',
  proyecto: 'text-fg-muted',
};

export function wordsOf(copy: CollabCopy) {
  return {
    sentences: copy.activity.sentences as Record<string, string>,
    you: copy.activity.you,
    someone: copy.activity.someone,
    system: copy.activity.system,
    canvas: copy.activity.canvas,
    roles: copy.roles as Record<string, string>,
  };
}

type Period = 'd7' | 'd30' | 'all';
const since = (period: Period, now: Date): string =>
  period === 'all'
    ? ''
    : new Date(now.getTime() - (period === 'd7' ? 7 : 30) * 86400_000).toISOString();

export default function ActivityFeed({
  slug,
  copy,
  locale,
  meId,
  people,
  initial,
}: {
  slug: string;
  copy: CollabCopy;
  locale: 'es' | 'en';
  meId: string | null;
  people: { member_id: string; name: string | null; email: string }[];
  initial: ActivityPage;
}) {
  const api = useMemo(() => browserApi(), []);
  const a = copy.activity;
  const [page, setPage] = useState(initial);
  const [type, setType] = useState<ActivityType | 'all'>('all');
  const [person, setPerson] = useState('');
  const [period, setPeriod] = useState<Period>('d7');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const first = useRef(true);
  const now = new Date();

  const query = useCallback(
    (cursor?: string) => ({
      ...(type === 'all' ? {} : { types: type }),
      person,
      since: since(period, new Date()),
      limit: '20',
      cursor: cursor ?? '',
    }),
    [type, person, period],
  );
  const reload = useCallback(async () => {
    try {
      setPage(await api.activity(slug, query()));
      setError(false);
    } catch {
      setError(true);
    }
  }, [api, slug, query]);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      // the server already rendered «last 7 days, everyone, everything»
      return;
    }
    void reload();
  }, [reload]);
  useLiveRefresh(slug, ['comments'], () => void reload());

  const more = async () => {
    if (!page.next) return;
    setLoading(true);
    try {
      const next = await api.activity(slug, query(page.next));
      setPage({ ...next, items: [...page.items, ...next.items] });
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  };

  const groups = groupByDay(page.items, now);
  const chipClass = (on: boolean) =>
    cn(
      'focus-visible:ring-accent inline-flex h-9 items-center gap-1.5 rounded-md border px-3 text-sm outline-none focus-visible:ring-2',
      on
        ? 'border-accent bg-accent-soft text-accent'
        : 'border-control-border text-fg hover:bg-surface-2',
    );
  const select =
    'border-control-border bg-surface text-fg focus-visible:ring-accent h-9 rounded-md border px-2.5 text-sm outline-none focus-visible:ring-2';

  return (
    <div className="flex flex-col gap-5">
      <fieldset className="m-0 flex min-w-0 flex-wrap items-center gap-2 border-0 p-0">
        <legend className="sr-only">{a.typesLabel}</legend>
        <Select
          aria-label={a.peopleLabel}
          value={person}
          onChange={(e) => setPerson(e.target.value)}
          className={select}
        >
          <option value="">{a.people}</option>
          {people.map((p) => (
            <option key={p.member_id} value={p.member_id}>
              {p.name ?? p.email}
            </option>
          ))}
        </Select>
        <span className="bg-border mx-1 hidden h-6 w-px sm:block" aria-hidden="true" />
        <button
          type="button"
          aria-pressed={type === 'all'}
          className={chipClass(type === 'all')}
          onClick={() => setType('all')}
        >
          {a.all}
          <span className="font-mono text-[0.6875rem]">{page.counts.all}</span>
        </button>
        {ACTIVITY_TYPES.filter((k) => (page.counts[k] ?? 0) > 0 || type === k).map((k) => (
          <button
            key={k}
            type="button"
            aria-pressed={type === k}
            className={chipClass(type === k)}
            onClick={() => setType(k)}
          >
            {a.types[k]}
            <span className="font-mono text-[0.6875rem]">{page.counts[k]}</span>
          </button>
        ))}
        <span className="flex-1" />
        <span className="relative inline-flex items-center">
          <Calendar
            className="text-fg-muted pointer-events-none absolute left-2.5 size-4"
            aria-hidden="true"
          />
          <Select
            aria-label={a.periodLabel}
            value={period}
            onChange={(e) => setPeriod(e.target.value as Period)}
            className={cn(select, 'pl-8')}
          >
            <option value="d7">{a.period.d7}</option>
            <option value="d30">{a.period.d30}</option>
            <option value="all">{a.period.all}</option>
          </Select>
        </span>
      </fieldset>

      {error ? (
        <p role="alert" className="text-destructive text-sm">
          {copy.errors.load}
        </p>
      ) : null}
      {groups.length === 0 ? (
        <p className="text-fg-muted border-border rounded-lg border border-dashed px-4 py-10 text-center text-sm">
          {a.empty}
        </p>
      ) : null}
      {groups.map((g) => {
        const date = dayLabel(g.day, locale);
        return (
          <section
            key={g.day}
            aria-label={
              g.kind === 'today'
                ? fmt(a.today, { date })
                : g.kind === 'yesterday'
                  ? fmt(a.yesterday, { date })
                  : date
            }
          >
            <h2 className="label-mono border-border mb-1 flex items-center gap-3 text-[0.6875rem]">
              <span>
                {g.kind === 'today'
                  ? fmt(a.today, { date })
                  : g.kind === 'yesterday'
                    ? fmt(a.yesterday, { date })
                    : date}
              </span>
              <span className="bg-border h-px flex-1" aria-hidden="true" />
            </h2>
            <ol className="divide-border divide-y">
              {g.items.map((item) => (
                <Entry
                  key={item.id}
                  item={item}
                  slug={slug}
                  copy={copy}
                  locale={locale}
                  meId={meId}
                />
              ))}
            </ol>
          </section>
        );
      })}
      {page.next ? (
        <div>
          <Button type="button" variant="outline" disabled={loading} onClick={() => void more()}>
            {a.loadMore}
          </Button>
        </div>
      ) : null}
      <p className="text-fg-muted flex items-start gap-2 font-mono text-xs">{a.exclusion}</p>
    </div>
  );
}

function Entry({
  item,
  slug,
  copy,
  locale,
  meId,
}: {
  item: ActivityItem;
  slug: string;
  copy: CollabCopy;
  locale: 'es' | 'en';
  meId: string | null;
}) {
  const a = copy.activity;
  const Icon = TYPE_ICON[item.type];
  const href = entityHref(item, slug);
  const detail = activityDetail(item, a.detailKeys as Record<string, string>);
  const time = new Intl.DateTimeFormat(locale, { hour: '2-digit', minute: '2-digit' }).format(
    new Date(item.at),
  );
  const tag = a.typeTags[item.type];
  return (
    <li className="flex gap-3 py-3" data-testid="activity-entry" data-type={item.type}>
      <time
        dateTime={item.at}
        className="text-fg-muted w-11 shrink-0 pt-0.5 font-mono text-[0.6875rem]"
      >
        {time}
      </time>
      <PersonAvatar
        id={item.actor?.member_id ?? item.id}
        name={item.actor?.name ?? null}
        size={32}
      />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium break-words">
          {activitySentence(item, wordsOf(copy), meId, locale)}
        </p>
        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
          {href && entityLabel(item, wordsOf(copy)) ? (
            <a
              href={href}
              aria-label={fmt(a.openEntity, { label: entityLabel(item, wordsOf(copy)) })}
              className="bg-surface-2 hover:bg-control-border focus-visible:ring-accent inline-flex max-w-full items-center gap-1.5 rounded-md px-2 py-1 text-xs outline-none focus-visible:ring-2"
            >
              <Icon className="size-3.5 shrink-0" aria-hidden="true" />
              <span className="truncate">{entityLabel(item, wordsOf(copy))}</span>
              <ArrowUpRight className="size-3 shrink-0" aria-hidden="true" />
            </a>
          ) : null}
          {item.pending ? (
            <span className="text-warn font-mono text-[0.6875rem] tracking-[1.2px]">
              {a.pending}
            </span>
          ) : null}
          {detail.quote ? (
            <span className="text-fg-muted min-w-0 text-xs [overflow-wrap:anywhere]">
              {detail.quote}
            </span>
          ) : null}
          {detail.pairs.map((p) => (
            <span
              key={p.key}
              className="text-fg-muted min-w-0 font-mono text-xs [overflow-wrap:anywhere]"
            >
              {p.key} <span className="text-fg">{p.value}</span>
            </span>
          ))}
        </div>
      </div>
      <span
        className={cn(
          'hidden shrink-0 items-center gap-1.5 self-start pt-0.5 font-mono text-[0.6875rem] tracking-[1.5px] sm:flex',
          item.pending ? 'text-warn' : TYPE_TONE[item.type],
        )}
      >
        <Icon className="size-3.5" aria-hidden="true" />
        {tag}
      </span>
    </li>
  );
}
