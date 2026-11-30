// SPDX-License-Identifier: AGPL-3.0-or-later
// E93b / M93a · The template gallery (`/nuevo`). Widths follow the page container, never the window:
// from `@3xl` the tiles sit beside a sticky preview panel, from `@xl` they are tiles without it, and
// narrower the templates are a radio list; below `@3xl` «Crear proyecto» is pinned to the bottom.
// The structure bars and the parts list come from the API (see lib/templates.ts), and every option
// is sent explicitly. «Desde una frase» creates nothing until the sentence is sent.
import { Check, FilePlus, Plus, Sparkles, Upload } from 'lucide-react';
import { useMemo, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { formatDuration, formatRange } from '../../lib/format.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import {
  BLANK_ID,
  DEFAULT_CHOICES,
  filterTemplates,
  pendingSentenceKey,
  selectionAfterFilter,
  splitCatalogue,
  structureBars,
  TEMPLATE_FILTERS,
  type TemplateChoices,
  type TemplateEntry,
  type TemplateFilter,
  titleFromSentence,
  toneOf,
  toOptions,
  validName,
  validSentence,
} from '../../lib/templates.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import { Input, Label, Textarea } from '../ui/input.tsx';

export type GalleryCopy = Pick<Messages, 'onboarding' | 'errors'>;

/** What «Crear proyecto» builds: a template, a blank project, or a blank one opened on the canvas. */
type Mode = { kind: 'template'; id: string } | { kind: 'blank' } | { kind: 'sentence' };

const TONE: Record<string, string> = {
  soft: 'bg-accent-soft',
  fg: 'bg-fg',
  warn: 'bg-warn',
  muted: 'bg-fg-muted',
};

function Bars({ entry, className }: { entry: TemplateEntry; className?: string }) {
  const bars = structureBars(entry);
  return (
    <div
      aria-hidden="true"
      className={cn('flex items-end gap-1 rounded-md bg-bg px-2.5 pt-2.5 pb-0', className)}
    >
      {bars.map((bar, index) => (
        <span
          // biome-ignore lint/suspicious/noArrayIndexKey: the bars are a fixed, ordered drawing
          key={index}
          className={cn('min-w-0 rounded-t-[2px]', TONE[bar.tone])}
          style={{ height: `${bar.height}%`, flex: `${bar.grow} 1 0` }}
        />
      ))}
    </div>
  );
}

/**
 * The template's cover: pre-optimised AVIF/WebP/JPEG under `public/plantillas` (made at build
 * time, never resized in the pod), laid over the structure bars, which stay as the fallback for a
 * template without a picture or an image that fails. Decorative: the name sits right under it.
 */
function Cover({
  entry,
  className,
  sizes,
}: {
  entry: TemplateEntry;
  className?: string;
  sizes: string;
}) {
  const base = `/plantillas/${entry.id}`;
  const set = (ext: string) => `${base}-480.${ext} 480w, ${base}-960.${ext} 960w`;
  return (
    <div className={cn('relative overflow-hidden', className)}>
      <Bars entry={entry} className="absolute inset-0 rounded-none" />
      <picture>
        <source type="image/avif" srcSet={set('avif')} sizes={sizes} />
        <source type="image/webp" srcSet={set('webp')} sizes={sizes} />
        <img
          src={`${base}-960.jpg`}
          srcSet={set('jpg')}
          sizes={sizes}
          width={960}
          height={536}
          alt=""
          loading="lazy"
          decoding="async"
          onError={(event) => {
            event.currentTarget.style.display = 'none';
          }}
          className="absolute inset-0 size-full object-cover"
        />
      </picture>
    </div>
  );
}

export default function TemplateGallery({
  templates: catalogue,
  loadFailed,
  copy,
  locale,
  initialMode,
}: {
  templates: TemplateEntry[];
  loadFailed: boolean;
  copy: GalleryCopy;
  locale: Locale;
  /** `sentence` opens on «Desde una frase» (the welcome's third path). */
  initialMode?: 'sentence' | null;
}) {
  const t = copy.onboarding.gallery;
  const { templates } = useMemo(() => splitCatalogue(catalogue), [catalogue]);
  const [filter, setFilter] = useState<TemplateFilter>('all');
  const visible = useMemo(() => filterTemplates(templates, filter), [templates, filter]);
  const [mode, setMode] = useState<Mode>(
    initialMode === 'sentence'
      ? { kind: 'sentence' }
      : templates[0]
        ? { kind: 'template', id: templates[0].id }
        : { kind: 'blank' },
  );
  const [sentence, setSentence] = useState('');
  const [choices, setChoices] = useState<TemplateChoices>(DEFAULT_CHOICES);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const entry =
    mode.kind === 'template' ? (templates.find((item) => item.id === mode.id) ?? null) : null;
  const isPhoto = entry?.kind === 'photo';

  const label = (item: TemplateEntry) => t.templates[item.id]?.name ?? item.name;
  const blurb = (item: TemplateEntry) => t.templates[item.id]?.description ?? item.description;
  const shotsWord = (item: TemplateEntry, n = item.shots) =>
    plural(locale, item.kind === 'photo' ? t.takesCount : t.shotsCount, n);
  const meta = (item: TemplateEntry) =>
    [
      item.kind === 'photo' ? t.metaPhoto : t.metaVideo,
      plural(locale, t.partsCount, item.parts),
      shotsWord(item),
    ].join(' · ');

  function applyFilter(next: TemplateFilter) {
    setFilter(next);
    const nextVisible = filterTemplates(templates, next);
    if (mode.kind === 'template') {
      const keep = selectionAfterFilter(nextVisible, mode.id);
      if (keep) setMode({ kind: 'template', id: keep });
    }
  }

  const isSentence = mode.kind === 'sentence';
  const canSubmit = isSentence ? validSentence(sentence) : validName(name);

  async function create() {
    if (busy) return;
    if (!canSubmit) {
      // Two fields share the state (one per container width): focus the one that is showing.
      const selector = isSentence ? 'textarea[id^="tpl-sentence"]' : 'input[id^="tpl-name"]';
      for (const field of document.querySelectorAll<HTMLElement>(selector)) {
        if (field.offsetParent !== null) field.focus();
      }
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const api = browserApi();
      const project = await api.createFromTemplate({
        template_id: mode.kind === 'template' ? mode.id : BLANK_ID,
        name: isSentence ? titleFromSentence(sentence, t.untitled) : name.trim(),
        locale,
        options: toOptions(choices),
      });
      const base = `/p/${encodeURIComponent(project.slug)}`;
      if (isSentence) {
        // The empty canvas sends the sentence by itself (kept here, never in the URL).
        try {
          window.sessionStorage.setItem(pendingSentenceKey(project.slug), sentence.trim());
        } catch {
          /* storage blocked: the canvas asks again */
        }
        window.location.assign(`${base}/lienzo`);
      } else {
        // A template lands on the summary, where «Primeros pasos» is.
        window.location.assign(base);
      }
    } catch (caught) {
      const kind = caught instanceof ApiError ? caught.kind : 'unknown';
      setError(copy.errors[kind] ?? t.failed);
      setBusy(false);
    }
  }

  const set = (key: keyof TemplateChoices) => (event: React.ChangeEvent<HTMLInputElement>) =>
    setChoices((current) => ({ ...current, [key]: event.target.checked }));
  const brings: { key: keyof TemplateChoices | 'canvas'; text: string; locked?: boolean }[] = [
    { key: 'brief', text: t.brings.brief },
    ...(entry
      ? [
          {
            key: 'examples' as const,
            text: fmt(t.brings.examples, { shots: shotsWord(entry) }),
          },
        ]
      : []),
    { key: 'criteria', text: t.brings.criteria },
    { key: 'checklists', text: t.brings.checklists },
    { key: 'canvas', text: t.brings.canvas, locked: true },
    ...(isPhoto ? [] : [{ key: 'voice' as const, text: t.brings.voice }]),
  ];

  const nameField = (id: string, className?: string) => (
    <div className={className}>
      <Label htmlFor={id}>{t.nameLabel}</Label>
      <Input
        id={id}
        maxLength={300}
        placeholder={t.namePlaceholder}
        value={name}
        onChange={(event) => setName(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === 'Enter') void create();
        }}
      />
    </div>
  );

  const sentenceField = (id: string) => (
    <div>
      <Label htmlFor={id}>{t.sentenceLabel}</Label>
      <Textarea
        id={id}
        rows={4}
        maxLength={2000}
        placeholder={t.sentencePlaceholder}
        value={sentence}
        onChange={(event) => setSentence(event.target.value)}
      />
      <p className="text-fg-muted mt-2 text-xs">{t.sentenceHint}</p>
    </div>
  );

  if (loadFailed) {
    return (
      <p role="alert" className="border-destructive text-destructive rounded-lg border p-4 text-sm">
        {t.loadFailed}
      </p>
    );
  }

  const otherWays: { mode: Mode; title: string; body: string; Icon: typeof FilePlus }[] = [
    { mode: { kind: 'blank' }, title: t.blank.title, body: t.blank.body, Icon: FilePlus },
    { mode: { kind: 'sentence' }, title: t.sentence.title, body: t.sentence.body, Icon: Sparkles },
  ];

  return (
    <div className="@container flex flex-col gap-6">
      <div className="max-w-[56rem]">
        <h1 className="font-display text-3xl @3xl:text-4xl">{t.title}</h1>
        <p className="text-fg-muted mt-2 text-sm @3xl:text-base">{t.lead}</p>
      </div>

      <div className="grid gap-6 @3xl:grid-cols-[minmax(0,1fr)_18.75rem] @3xl:items-start">
        <div className="flex min-w-0 flex-col gap-6">
          <div className="@3xl:hidden">
            {isSentence ? sentenceField('tpl-sentence-narrow') : nameField('tpl-name-narrow')}
          </div>

          <fieldset className="m-0 hidden min-w-0 flex-wrap gap-2 border-0 p-0 @xl:flex">
            <legend className="sr-only">{t.filtersLabel}</legend>
            {TEMPLATE_FILTERS.map((key) => (
              <button
                key={key}
                type="button"
                aria-pressed={filter === key}
                onClick={() => applyFilter(key)}
                className={cn(
                  'inline-flex h-9 items-center rounded-full border px-4 text-sm',
                  filter === key
                    ? 'border-fg bg-surface-2 text-fg'
                    : 'border-control-border text-fg-muted hover:text-fg',
                )}
              >
                {
                  {
                    all: t.filterAll,
                    video: t.filterVideo,
                    photo: t.filterPhoto,
                  }[key]
                }
              </button>
            ))}
          </fieldset>

          {/* Wide container: tiles with their structure drawn as bars. */}
          <div
            role="radiogroup"
            aria-label={t.title}
            className="hidden grid-cols-[repeat(auto-fill,minmax(10.25rem,1fr))] gap-4 @xl:grid"
          >
            {visible.length === 0 && <p className="text-fg-muted text-sm">{t.empty}</p>}
            {visible.map((item) => {
              const chosen = mode.kind === 'template' && mode.id === item.id;
              return (
                // biome-ignore lint/a11y/useSemanticElements: a card-sized button that behaves as a radio
                <button
                  key={item.id}
                  type="button"
                  role="radio"
                  aria-checked={chosen}
                  onClick={() => setMode({ kind: 'template', id: item.id })}
                  className={cn(
                    'bg-surface flex min-h-44 flex-col overflow-hidden rounded-lg border text-left outline-none focus-visible:ring-2 focus-visible:ring-accent',
                    chosen ? 'border-accent border-2' : 'border-border hover:bg-surface-2',
                  )}
                >
                  {/* The photo bleeds to the card's top, left and right edges. */}
                  <Cover
                    entry={item}
                    sizes="(min-width: 1280px) 16rem, 12rem"
                    className="aspect-video w-full shrink-0"
                  />
                  <span className="flex flex-1 flex-col gap-3 p-3">
                    <span className="font-display text-base">{label(item)}</span>
                    <span className="text-fg-muted text-[0.8125rem] leading-snug">
                      {blurb(item)}
                    </span>
                    <span className="label-mono mt-auto text-[0.625rem]">{meta(item)}</span>
                    {chosen && (
                      <span className="text-accent inline-flex items-center gap-1.5 text-[0.8125rem]">
                        <Check className="size-3.5" aria-hidden="true" />
                        {t.chosen}
                      </span>
                    )}
                  </span>
                </button>
              );
            })}
          </div>

          {/* Narrow container (M93a): a radio list. */}
          <div role="radiogroup" aria-label={t.title} className="flex flex-col gap-2.5 @xl:hidden">
            {templates.map((item) => {
              const chosen = mode.kind === 'template' && mode.id === item.id;
              return (
                // biome-ignore lint/a11y/useSemanticElements: a card-sized button that behaves as a radio
                <button
                  key={item.id}
                  type="button"
                  role="radio"
                  aria-checked={chosen}
                  onClick={() => setMode({ kind: 'template', id: item.id })}
                  className={cn(
                    'bg-surface flex min-h-16 items-center gap-3 rounded-lg border p-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-accent',
                    chosen ? 'border-accent border-2' : 'border-border',
                  )}
                >
                  <Cover entry={item} sizes="3.5rem" className="h-10 w-14 shrink-0 rounded-sm" />
                  <span className="min-w-0 flex-1">
                    <span className="font-display block text-base">{label(item)}</span>
                    <span className="label-mono mt-0.5 block text-[0.5625rem] tracking-[1px]">
                      {meta(item)}
                    </span>
                  </span>
                  <span
                    aria-hidden="true"
                    className={cn(
                      'flex size-6 shrink-0 items-center justify-center rounded-full border-2',
                      chosen ? 'border-accent' : 'border-control-border',
                    )}
                  >
                    {chosen && <span className="bg-accent size-2.5 rounded-full" />}
                  </span>
                </button>
              );
            })}
          </div>

          <section aria-labelledby="tpl-other" className="flex flex-col gap-3">
            <h2 id="tpl-other" className="label-mono text-[0.625rem]">
              {t.otherWayTitle}
            </h2>
            <div className="grid grid-cols-2 gap-3 @3xl:grid-cols-3">
              {otherWays.map(({ mode: target, title, body, Icon }) => {
                const chosen = mode.kind === target.kind;
                return (
                  <button
                    key={target.kind}
                    type="button"
                    aria-pressed={chosen}
                    onClick={() => setMode(target)}
                    className={cn(
                      'bg-surface flex min-h-11 items-center gap-3 rounded-lg border p-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-accent @3xl:items-start',
                      chosen ? 'border-accent border-2' : 'border-border hover:bg-surface-2',
                    )}
                  >
                    <Icon className="size-4 shrink-0 @3xl:mt-0.5" aria-hidden="true" />
                    <span className="min-w-0">
                      <span className="block text-sm font-medium">{title}</span>
                      <span className="text-fg-muted mt-0.5 hidden text-xs leading-snug @3xl:block">
                        {body}
                      </span>
                    </span>
                  </button>
                );
              })}
              {/* Import has no screen of its own yet: the MCP and Settings are the way in. */}
              <a
                href="/ajustes"
                className="bg-surface border-border hover:bg-surface-2 hidden min-h-11 items-start gap-3 rounded-lg border p-3 @xl:flex"
              >
                <Upload className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                <span className="min-w-0">
                  <span className="block text-sm font-medium">{t.import.title}</span>
                  <span className="text-fg-muted mt-0.5 block text-xs leading-snug">
                    {t.import.body}
                  </span>
                </span>
              </a>
            </div>
          </section>
        </div>

        {/* Wide container: the sticky preview panel. */}
        <aside
          aria-label={entry ? fmt(t.previewTitle, { name: label(entry) }) : t.nameLabel}
          className="bg-surface border-border sticky top-20 hidden flex-col gap-5 rounded-lg border p-5 @3xl:flex"
        >
          {entry ? (
            <>
              <div>
                <p className="label-mono text-[0.625rem]">
                  {fmt(t.previewTitle, { name: label(entry) })}
                </p>
                <ol className="mt-3 flex flex-col gap-2.5">
                  {(entry.structure ?? []).map((part, index) => (
                    <li key={part.order} className="flex items-center gap-3">
                      <span
                        aria-hidden="true"
                        className={cn(
                          'h-8 w-1 shrink-0 rounded-full',
                          TONE[toneOf(part.tone, index)],
                        )}
                      />
                      <span className="min-w-0 flex-1">
                        <span className="label-mono text-fg block text-[0.625rem] tracking-[1px]">
                          {fmt(t.partLabel, { n: part.order })} · {part.name}
                        </span>
                        {part.start_s != null && (
                          <span className="data-mono text-fg-muted text-[0.625rem]">
                            {formatRange(part.start_s, part.end_s)}
                          </span>
                        )}
                      </span>
                      <span className="text-fg-muted shrink-0 text-xs">
                        {plural(
                          locale,
                          entry.kind === 'photo' ? t.takesCount : t.shotsCount,
                          part.shots,
                        )}
                      </span>
                    </li>
                  ))}
                </ol>
                {entry.duration_hint_s != null && (
                  <p className="text-fg-muted mt-3 text-xs">
                    {fmt(t.previewDuration, { duration: formatDuration(entry.duration_hint_s) })}
                  </p>
                )}
              </div>
              <div className="border-border border-t pt-4">
                <p className="label-mono text-[0.625rem]">{t.bringsTitle}</p>
                <ul className="mt-3 flex flex-col gap-2.5">
                  {brings.map((item) => (
                    <li key={item.key}>
                      <label className="flex items-start gap-3 text-sm">
                        <input
                          type="checkbox"
                          checked={item.locked ? true : choices[item.key as keyof TemplateChoices]}
                          disabled={item.locked || (item.key === 'voice' && !choices.examples)}
                          onChange={set(item.key as keyof TemplateChoices)}
                          className="mt-0.5"
                        />
                        <span>{item.text}</span>
                      </label>
                    </li>
                  ))}
                </ul>
              </div>
            </>
          ) : isSentence ? null : (
            <p className="text-fg-muted text-sm">{t.blankHint}</p>
          )}
          <div className={cn(entry && 'border-border border-t pt-4')}>
            {isSentence ? sentenceField('tpl-sentence') : nameField('tpl-name')}
            {entry && <p className="text-fg-muted mt-2 text-xs">{t.nameHint}</p>}
          </div>
          {error && (
            <p role="alert" className="text-destructive text-sm">
              {error}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="outline" asChild>
              <a href="/">{t.cancel}</a>
            </Button>
            <Button onClick={create} disabled={busy || !canSubmit}>
              <Plus aria-hidden="true" />
              {busy ? t.creating : isSentence ? t.propose : t.create}
            </Button>
          </div>
        </aside>
      </div>

      {/* Narrow container: the action is pinned to the bottom edge. */}
      <div className="border-border bg-bg sticky bottom-0 z-20 -mx-6 -mb-8 border-t px-4 pt-3 pb-6 md:-mx-10 @3xl:hidden">
        {error && (
          <p role="alert" className="text-destructive mb-2 text-sm">
            {error}
          </p>
        )}
        <Button className="h-12 w-full" onClick={create} disabled={busy || !canSubmit}>
          <Plus aria-hidden="true" />
          {busy ? t.creating : isSentence ? t.propose : t.create}
        </Button>
      </div>
    </div>
  );
}
