// SPDX-License-Identifier: AGPL-3.0-or-later
// E60 · Add a piece (ADR-031 §6): from the seed catalogue (POST gear/from-catalog) or by hand
// (POST gear). The catalogue only carries what the maker states; everything else is typed.
import { ExternalLink, Plus, Search, Sparkles } from 'lucide-react';
import { useEffect, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import {
  type CatalogModel,
  DRONE_CLASSES,
  type DroneClass,
  GEAR_CATEGORIES,
  type GearCategory,
  type GearItemBody,
  intOrNull,
} from '../../lib/gear.ts';
import {
  buttonWithCost,
  type EnrichAvailability,
  type GearModelSheet,
  modelCatalogKey,
} from '../../lib/gearEnrich.ts';
import { type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import EnrichBox, { reasonText } from '../gear/EnrichBox.tsx';
import { Feedback, type FeedbackMessage } from '../gear/Feedback.tsx';
import { CategoryIcon } from '../gear/GearBadges.tsx';
import GearModelReview from '../gear/GearModelReview.tsx';
import { errorText, useDebounced } from '../gear/gearUi.ts';
import { useEnrichment } from '../gear/useEnrichment.ts';
import { Button } from '../ui/button.tsx';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from '../ui/dialog.tsx';
import { Input, Label, Select, Textarea } from '../ui/input.tsx';

export type GearAddCopy = Pick<Messages, 'gear' | 'common' | 'errors'>;

type Tab = 'catalog' | 'manual';

export default function GearAddDialog({
  copy,
  locale,
  variant = 'default',
}: {
  copy: GearAddCopy;
  locale: Locale;
  variant?: 'default' | 'outline';
}) {
  const g = copy.gear;
  const t = g.add;
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<Tab>('catalog');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<FeedbackMessage | null>(null);

  // Catalogue search
  const [query, setQuery] = useState('');
  const [catalogCategory, setCatalogCategory] = useState('');
  const [results, setResults] = useState<CatalogModel[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [chosen, setChosen] = useState<CatalogModel | null>(null);
  const debounced = useDebounced(query);

  // AI spec-sheet search (ADR-031 §6 bis)
  const enrichment = useEnrichment('specs');
  const [availability, setAvailability] = useState<EnrichAvailability | null>(null);
  const [availabilityFailed, setAvailabilityFailed] = useState(false);
  const [reviewModel, setReviewModel] = useState<GearModelSheet | null>(null);
  const [reviewFailed, setReviewFailed] = useState(false);
  const phase = enrichment.phase;
  const reviewId = phase.kind === 'review' ? phase.modelId : null;

  // Shared fields
  const [name, setName] = useState('');
  const [serial, setSerial] = useState('');
  const [purchased, setPurchased] = useState('');
  const [quantity, setQuantity] = useState('1');

  // Manual-only fields
  const [category, setCategory] = useState<GearCategory>('camera');
  const [brand, setBrand] = useState('');
  const [model, setModel] = useState('');
  const [droneClass, setDroneClass] = useState<DroneClass | ''>('');
  const [weight, setWeight] = useState('');
  const [notes, setNotes] = useState('');

  useEffect(() => {
    if (!open || tab !== 'catalog') return;
    let alive = true;
    setSearching(true);
    browserApi()
      .gearCatalog(debounced.trim(), catalogCategory || undefined)
      .then((rows) => {
        if (alive) setResults(rows);
      })
      .catch(() => {
        if (alive) setResults([]);
      })
      .finally(() => {
        if (alive) setSearching(false);
      });
    return () => {
      alive = false;
    };
  }, [open, tab, debounced, catalogCategory]);

  // Whether the AI search can run (free to ask), for the category in the filter.
  useEffect(() => {
    if (!open || tab !== 'catalog') return;
    let alive = true;
    setAvailabilityFailed(false);
    browserApi()
      .enrichAvailability(catalogCategory || undefined)
      .then((row) => {
        if (alive) setAvailability(row);
      })
      .catch(() => {
        if (alive) setAvailabilityFailed(true);
      });
    return () => {
      alive = false;
    };
  }, [open, tab, catalogCategory]);

  // The proposed sheet to review, once the search finished.
  useEffect(() => {
    if (reviewId === null) {
      setReviewModel(null);
      setReviewFailed(false);
      return;
    }
    let alive = true;
    setReviewFailed(false);
    browserApi()
      .gearModel(reviewId)
      .then((row) => {
        if (alive) setReviewModel(row);
      })
      .catch(() => {
        if (alive) setReviewFailed(true);
      });
    return () => {
      alive = false;
    };
  }, [reviewId]);

  const qty = Math.max(1, Math.min(50, intOrNull(quantity) ?? 1));
  const queryOk = debounced.trim().length >= 2 && query.trim().length >= 2;
  const aiOff = availabilityFailed || (availability !== null && !availability.available);
  const aiPending = availability === null && !availabilityFailed;
  const aiReason = availabilityFailed ? null : (availability?.reason ?? null);

  function openChange(next: boolean) {
    if (!next && phase.kind === 'budgeted') void enrichment.discard();
    if (!next) enrichment.reset();
    setOpen(next);
  }

  /** Asks the API for a budget; a free match found meanwhile just refreshes the list. */
  function searchWithAi(force: boolean) {
    void enrichment.start(
      {
        query: query.trim(),
        ...(catalogCategory ? { category: catalogCategory } : {}),
        ...(force ? { force: true } : {}),
      },
      (found) => setResults(found),
    );
  }

  /** The sheet is in the catalogue: add the piece from it (or just carry on with it chosen). */
  async function afterReview(accepted: GearModelSheet, add: boolean) {
    const key = modelCatalogKey(accepted.id);
    if (add) {
      const created = await browserApi().createGearFromCatalog({ catalog_key: key, quantity: 1 });
      done(created.length);
      return;
    }
    enrichment.reset();
    setChosen({
      key,
      brand: accepted.brand,
      model: accepted.model,
      name: accepted.name,
      category: accepted.category,
      specs: accepted.specs,
      weight_g: accepted.weight_g,
      drone_class: (accepted.drone_class as DroneClass | null) ?? null,
      source_url: null,
      summary: accepted.summary,
      origin: 'instance',
      model_id: accepted.id,
      searched_at: accepted.searched_at,
    });
  }

  const aiBusy = phase.kind !== 'idle';
  const serialClash = qty > 1 && serial.trim() !== '';

  function done(count: number) {
    setMessage({ tone: 'ok', text: plural(locale, t.added, count) });
    setTimeout(() => window.location.reload(), 700);
  }

  async function submitCatalog(event: React.SyntheticEvent) {
    event.preventDefault();
    if (!chosen || serialClash) return;
    setBusy(true);
    setMessage(null);
    try {
      const created = await browserApi().createGearFromCatalog({
        catalog_key: chosen.key,
        ...(name.trim() ? { name: name.trim() } : {}),
        ...(serial.trim() ? { serial_number: serial.trim() } : {}),
        ...(purchased ? { purchased_on: purchased } : {}),
        quantity: qty,
      });
      done(created.length);
    } catch (error) {
      setMessage({ tone: 'error', text: errorText(copy.errors, error, t.failed) });
      setBusy(false);
    }
  }

  async function submitManual(event: React.SyntheticEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    const body: GearItemBody = {
      category,
      name: name.trim(),
      ...(brand.trim() ? { brand: brand.trim() } : {}),
      ...(model.trim() ? { model: model.trim() } : {}),
      ...(serial.trim() ? { serial_number: serial.trim() } : {}),
      ...(purchased ? { purchased_on: purchased } : {}),
      ...(notes.trim() ? { notes: notes.trim() } : {}),
      ...(category === 'drone' && droneClass ? { drone_class: droneClass } : {}),
      ...(category === 'drone' && intOrNull(weight) ? { weight_g: intOrNull(weight) } : {}),
    };
    try {
      await browserApi().createGear(body);
      done(1);
    } catch (error) {
      setMessage({ tone: 'error', text: errorText(copy.errors, error, t.failed) });
      setBusy(false);
    }
  }

  const tabButton = (key: Tab, label: string) => (
    <button
      type="button"
      role="tab"
      aria-selected={tab === key}
      onClick={() => setTab(key)}
      className={cn(
        '-mb-px border-b-2 px-0.5 pb-2 text-sm',
        tab === key ? 'border-accent text-fg' : 'border-transparent text-fg-muted hover:text-fg',
      )}
    >
      {label}
    </button>
  );

  return (
    <Dialog open={open} onOpenChange={openChange}>
      <DialogTrigger asChild>
        <Button variant={variant}>
          <Plus aria-hidden="true" />
          {g.actions.addPiece}
        </Button>
      </DialogTrigger>
      <DialogContent
        closeLabel={copy.common.close}
        className={cn('max-h-[90dvh] overflow-y-auto', phase.kind === 'review' && 'max-w-3xl')}
      >
        <DialogTitle>{t.title}</DialogTitle>
        <DialogDescription>{t.body}</DialogDescription>

        <div role="tablist" className="mt-4 flex gap-5 border-b border-border">
          {tabButton('catalog', t.tabCatalog)}
          {tabButton('manual', t.tabManual)}
        </div>

        {tab === 'catalog' ? (
          chosen ? (
            <form onSubmit={submitCatalog} className="mt-4 flex flex-col gap-4">
              <div className="rounded-md border border-border bg-surface-2 p-3">
                <p className="label-mono">{t.chosen}</p>
                <p className="mt-1 flex items-center gap-2 text-sm font-medium">
                  <CategoryIcon category={chosen.category} className="text-fg-muted" />
                  {chosen.name}
                </p>
                <p className="data-mono mt-1 text-xs text-fg-muted">
                  {[g.category[chosen.category], chosen.summary].filter(Boolean).join(' · ')}
                </p>
                {chosen.source_url ? (
                  <a
                    href={chosen.source_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="mt-2 inline-flex items-center gap-1.5 text-xs text-fg-muted underline hover:text-fg"
                  >
                    <ExternalLink className="size-3.5" aria-hidden="true" />
                    {t.source}
                  </a>
                ) : null}
                <div className="mt-2">
                  <Button type="button" variant="ghost" size="sm" onClick={() => setChosen(null)}>
                    {t.change}
                  </Button>
                </div>
              </div>
              <div className="grid grid-cols-[6rem_1fr] gap-4">
                <div>
                  <Label htmlFor="gear-qty">{t.quantity}</Label>
                  <Input
                    id="gear-qty"
                    type="number"
                    min={1}
                    max={50}
                    value={quantity}
                    onChange={(e) => setQuantity(e.target.value)}
                  />
                </div>
                <div>
                  <Label htmlFor="gear-name">{t.name}</Label>
                  <Input
                    id="gear-name"
                    value={name}
                    placeholder={chosen.name}
                    onChange={(e) => setName(e.target.value)}
                  />
                </div>
              </div>
              <p className="-mt-2 text-xs text-fg-muted">{t.nameHint}</p>
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <Label htmlFor="gear-serial">{t.serial}</Label>
                  <Input
                    id="gear-serial"
                    autoComplete="off"
                    value={serial}
                    onChange={(e) => setSerial(e.target.value)}
                  />
                </div>
                <div>
                  <Label htmlFor="gear-purchased">{t.purchased}</Label>
                  <Input
                    id="gear-purchased"
                    type="date"
                    value={purchased}
                    onChange={(e) => setPurchased(e.target.value)}
                  />
                </div>
              </div>
              {serialClash ? (
                <p role="alert" className="text-sm text-warn">
                  {t.serialMany}
                </p>
              ) : null}
              <Feedback message={message} />
              <div className="flex justify-end gap-2">
                <Button type="button" variant="ghost" onClick={() => openChange(false)}>
                  {copy.common.cancel}
                </Button>
                <Button type="submit" disabled={busy || serialClash}>
                  {busy ? t.adding : t.add}
                </Button>
              </div>
            </form>
          ) : phase.kind === 'review' ? (
            <div className="mt-4">
              {reviewModel ? (
                <GearModelReview
                  model={reviewModel}
                  gear={g}
                  locale={locale}
                  noValue={copy.common.noValue}
                  withAdd
                  onDone={afterReview}
                  onRejected={enrichment.reset}
                />
              ) : reviewFailed ? (
                <div>
                  <p role="alert" className="text-sm text-destructive">
                    {g.enrich.end.storeFailed}
                  </p>
                  <div className="mt-3 flex justify-end">
                    <Button type="button" variant="outline" size="sm" onClick={enrichment.reset}>
                      {g.enrich.end.back}
                    </Button>
                  </div>
                </div>
              ) : (
                <p className="text-sm text-fg-muted">{t.searching}</p>
              )}
            </div>
          ) : (
            <div className="mt-4 flex flex-col gap-3">
              <div className="grid items-end gap-3 sm:grid-cols-[1fr_11rem]">
                <div>
                  <Label htmlFor="gear-catalog-q">{g.enrich.queryLabel}</Label>
                  <div className="relative">
                    <Search
                      className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-fg-muted"
                      aria-hidden="true"
                    />
                    <Input
                      id="gear-catalog-q"
                      className="pl-9"
                      autoComplete="off"
                      maxLength={500}
                      disabled={aiBusy}
                      placeholder={g.enrich.queryPlaceholder}
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                    />
                  </div>
                </div>
                <div>
                  <Label htmlFor="gear-catalog-cat">{t.category}</Label>
                  <Select
                    id="gear-catalog-cat"
                    value={catalogCategory}
                    disabled={aiBusy}
                    onChange={(e) => setCatalogCategory(e.target.value)}
                  >
                    <option value="">{t.allCategories}</option>
                    {GEAR_CATEGORIES.map((value) => (
                      <option key={value} value={value}>
                        {g.category[value]}
                      </option>
                    ))}
                  </Select>
                </div>
              </div>
              {aiBusy ? (
                <EnrichBox
                  phase={phase}
                  mode="specs"
                  copy={g.enrich}
                  locale={locale}
                  query={query.trim()}
                  pollFailed={enrichment.pollFailed}
                  approveFailed={enrichment.approveFailed}
                  elapsedS={enrichment.elapsedS}
                  noValue={copy.common.noValue}
                  onApprove={enrichment.approve}
                  onDiscard={enrichment.discard}
                  onReset={enrichment.reset}
                />
              ) : (
                <>
                  <div
                    className="max-h-72 overflow-y-auto rounded-md border border-border"
                    aria-live="polite"
                  >
                    {searching && results === null ? (
                      <p className="p-4 text-sm text-fg-muted">{t.searching}</p>
                    ) : results && results.length === 0 ? (
                      <p className="p-4 text-sm text-fg-muted">{t.noResults}</p>
                    ) : (
                      <ul className="divide-y divide-border">
                        {(results ?? []).map((row) => (
                          <li key={row.key}>
                            <button
                              type="button"
                              onClick={() => setChosen(row)}
                              className="flex w-full items-center gap-3 px-3 py-2.5 text-left hover:bg-surface-2"
                            >
                              <CategoryIcon category={row.category} className="text-fg-muted" />
                              <span className="min-w-0 flex-1 truncate text-sm">{row.name}</span>
                              {row.origin === 'instance' ? (
                                <span className="shrink-0 rounded-sm border border-control-border px-1.5 py-0.5 text-xs text-fg-muted">
                                  {g.enrich.fromInstance}
                                </span>
                              ) : null}
                              <span className="data-mono shrink-0 text-xs text-fg-muted">
                                {row.summary}
                              </span>
                            </button>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                  {queryOk && results !== null && !searching ? (
                    <div className="flex flex-col gap-1.5">
                      <Button
                        type="button"
                        variant="outline"
                        className="self-start"
                        disabled={aiOff || aiPending}
                        onClick={() => searchWithAi(results.length > 0)}
                      >
                        <Sparkles aria-hidden="true" />
                        {results.length > 0
                          ? buttonWithCost(
                              g.enrich.searchAnyway,
                              g.enrich.searchAnywayPlain,
                              locale,
                              availability?.estimate,
                            )
                          : buttonWithCost(
                              g.enrich.searchWithAi,
                              g.enrich.searchWithAiPlain,
                              locale,
                              availability?.estimate,
                            )}
                      </Button>
                      {aiOff ? (
                        <p className="text-xs text-fg-muted">
                          {reasonText(g.enrich, aiReason)} {g.enrich.manualInstead}
                        </p>
                      ) : null}
                    </div>
                  ) : null}
                  <div className="flex justify-end">
                    <Button type="button" variant="ghost" onClick={() => openChange(false)}>
                      {copy.common.cancel}
                    </Button>
                  </div>
                </>
              )}
            </div>
          )
        ) : (
          <form onSubmit={submitManual} className="mt-4 flex flex-col gap-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <Label htmlFor="gear-m-category">{t.category}</Label>
                <Select
                  id="gear-m-category"
                  value={category}
                  onChange={(e) => setCategory(e.target.value as GearCategory)}
                >
                  {GEAR_CATEGORIES.map((value) => (
                    <option key={value} value={value}>
                      {g.category[value]}
                    </option>
                  ))}
                </Select>
              </div>
              <div>
                <Label htmlFor="gear-m-name">{t.name}</Label>
                <Input
                  id="gear-m-name"
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </div>
              <div>
                <Label htmlFor="gear-m-brand">{t.brand}</Label>
                <Input id="gear-m-brand" value={brand} onChange={(e) => setBrand(e.target.value)} />
              </div>
              <div>
                <Label htmlFor="gear-m-model">{t.model}</Label>
                <Input id="gear-m-model" value={model} onChange={(e) => setModel(e.target.value)} />
              </div>
              <div>
                <Label htmlFor="gear-m-serial">{t.serial}</Label>
                <Input
                  id="gear-m-serial"
                  autoComplete="off"
                  value={serial}
                  onChange={(e) => setSerial(e.target.value)}
                />
              </div>
              <div>
                <Label htmlFor="gear-m-purchased">{t.purchased}</Label>
                <Input
                  id="gear-m-purchased"
                  type="date"
                  value={purchased}
                  onChange={(e) => setPurchased(e.target.value)}
                />
              </div>
              {category === 'drone' ? (
                <>
                  <div>
                    <Label htmlFor="gear-m-class">{t.droneClass}</Label>
                    <Select
                      id="gear-m-class"
                      value={droneClass}
                      onChange={(e) => setDroneClass(e.target.value as DroneClass | '')}
                    >
                      <option value="">{t.noClass}</option>
                      {DRONE_CLASSES.map((value) => (
                        <option key={value} value={value}>
                          {g.droneClass[value]}
                        </option>
                      ))}
                    </Select>
                  </div>
                  <div>
                    <Label htmlFor="gear-m-weight">{t.weight}</Label>
                    <Input
                      id="gear-m-weight"
                      inputMode="numeric"
                      value={weight}
                      onChange={(e) => setWeight(e.target.value)}
                    />
                  </div>
                </>
              ) : null}
            </div>
            <div>
              <Label htmlFor="gear-m-notes">{t.notes}</Label>
              <Textarea
                id="gear-m-notes"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
              />
            </div>
            <Feedback message={message} />
            <div className="flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={() => openChange(false)}>
                {copy.common.cancel}
              </Button>
              <Button type="submit" disabled={busy || name.trim() === ''}>
                {busy ? t.adding : t.add}
              </Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
