// SPDX-License-Identifier: AGPL-3.0-or-later
// E81a–E81e · The project brief: paste it, let the assistant PROPOSE the fields, accept them one by
// one, or write them by hand. Nothing the assistant reads is written until a block is accepted.
import { Check, ClipboardPaste, EyeOff, LayoutDashboard, Pencil, Sparkles, X } from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import {
  BLOCKS,
  type Block,
  type Brief,
  type BriefFields,
  type BriefPatch,
  formatCost,
  isWritten,
  type OrganizeEstimate,
  patchFor,
  proposalKey,
  proposedBlocks,
  readStoredProposal,
  type StoredProposal,
} from '../../lib/brief.ts';
import { formatDateTime } from '../../lib/format.ts';
import { fmt, type Locale, plural } from '../../lib/i18n/index.ts';
import { type LeaveRef, mayLeave } from '../../lib/leaveGuard.ts';
import type { LibraryReference } from '../../lib/references.ts';
import { createAssistantClient } from '../assistant/assistantClient.ts';
import { parseRedacted } from '../assistant/masked.ts';
import { useLiveRefresh } from '../live/useLive.ts';
import { Button } from '../ui/button.tsx';
import { Label, Textarea } from '../ui/input.tsx';
import BlockEditor from './BlockEditor.tsx';
import { BlockView, type BriefCopy, type View } from './BlockView.tsx';

const ESTIMATE_STEP = 400;

function errorText(copy: BriefCopy, e: unknown, fallback: 'generic' | 'saveFailed' = 'generic') {
  const t = copy.brief.errors;
  if (e instanceof ApiError) {
    switch (e.code) {
      case 'assistant_cap':
        return t.cap;
      case 'assistant_off':
        return t.off;
      case 'assistant_unpriced':
        return t.unpriced;
      case 'spend_owner_only':
      case 'spend_user_cap':
        return t.spend;
      case 'stale':
        return t.stale;
      case 'guardrail_blocked':
        return copy.quality.guardrail.askBlocked;
      case 'guardrail_error':
        return copy.quality.guardrail.askFailed;
      case 'provider_error':
        return t.provider;
    }
    if (e.status === 502) return t.provider;
    if (e.kind === 'conflict') return t.stale;
    return copy.errors[e.kind] ?? t[fallback];
  }
  return t[fallback];
}

export default function BriefPage({
  slug,
  locale,
  initial,
  copy,
  canEdit,
}: {
  slug: string;
  locale: Locale;
  initial: Brief;
  copy: BriefCopy;
  canEdit: boolean;
}) {
  const t = copy.brief;
  const api = useMemo(() => browserApi(), []);
  const [brief, setBrief] = useState(initial);
  const [pasted, setPasted] = useState(initial.raw_text ?? '');
  const [manual, setManual] = useState(false);
  const [proposal, setProposal] = useState<StoredProposal | null>(null);
  const [editing, setEditing] = useState<Block | null>(null);
  const editorLeaving: LeaveRef = useRef(null);
  /** The brief as the server last answered: the next write reads its revision from here. */
  const briefRef = useRef(initial);
  const paint = useCallback((next: Brief) => {
    briefRef.current = next;
    setBrief(next);
  }, []);
  /** One editor at a time, and what is typed in it is saved before it closes. */
  const openBlock = async (next: Block | null) => {
    if (await mayLeave(editorLeaving)) setEditing(next);
  };
  const [busy, setBusy] = useState<'save' | 'organize' | 'structure' | 'canvas' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [estimate, setEstimate] = useState<OrganizeEstimate | null>(null);
  const [library, setLibrary] = useState<LibraryReference[]>([]);
  const statusRef = useRef<HTMLParagraphElement>(null);

  // the proposal survives a reload of the page (it is kept in this tab only)
  useEffect(() => {
    setProposal(readStoredProposal(sessionStorage.getItem(proposalKey(slug))));
  }, [slug]);
  const remember = useCallback(
    (next: StoredProposal | null) => {
      setProposal(next);
      if (next) sessionStorage.setItem(proposalKey(slug), JSON.stringify(next));
      else sessionStorage.removeItem(proposalKey(slug));
    },
    [slug],
  );

  // the references of the library: names for the chips and the picker of «Tono y referencias»
  useEffect(() => {
    let live = true;
    fetch('/api/v1/references', { headers: { accept: 'application/json' } })
      .then((r) => (r.ok ? r.json() : []))
      .then((rows: LibraryReference[]) => live && setLibrary(rows))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, []);
  const referenceNames = brief.reference_ids
    .map((id) => library.find((r) => r.id === id)?.title || t.references.untitled)
    .filter(Boolean);

  // someone else wrote the brief (the MCP, a second tab): read it again unless I am editing
  useLiveRefresh(slug, ['brief'], () => {
    if (editing) return;
    api.brief(slug).then(paint, () => {});
  });

  // the price of «Ordenar con el asistente», before anything is sent (it moves with the text length)
  const bucket = Math.ceil(pasted.length / ESTIMATE_STEP) * ESTIMATE_STEP;
  useEffect(() => {
    if (!canEdit) return;
    let live = true;
    api.briefEstimate(slug, Math.min(bucket, 20000)).then(
      (e) => live && setEstimate(e),
      () => live && setEstimate(null),
    );
    return () => {
      live = false;
    };
  }, [api, slug, bucket, canEdit]);

  const costLabel =
    estimate?.paid && estimate.estimated_cost !== null
      ? fmt(t.paste.costPrefix, {
          cost: formatCost(locale, estimate.estimated_cost, estimate.unit),
        })
      : null;

  async function save(patch: BriefPatch) {
    // what is typed in an open block goes first, or this write would leave its revision behind
    if (!(await mayLeave(editorLeaving))) return null;
    setBusy('save');
    setError(null);
    try {
      const next = await api.patchBrief(slug, {
        ...patch,
        expected_updated_at: briefRef.current.updated_at,
      });
      paint(next);
      return next;
    } catch (e) {
      setError(errorText(copy, e, 'saveFailed'));
      return null;
    } finally {
      setBusy(null);
    }
  }

  async function pasteFromClipboard() {
    try {
      const text = await navigator.clipboard.readText();
      if (text.trim()) setPasted(text);
    } catch {
      // the browser did not allow it: the person pastes into the box with the keyboard
      document.getElementById('brief-paste')?.focus();
    }
  }

  async function organize() {
    const text = pasted.trim();
    if (!text || !(await mayLeave(editorLeaving))) return;
    setBusy('organize');
    setError(null);
    setNote(null);
    try {
      // the pasted text is the person's own input: it is kept as the original brief
      const saved = await api.patchBrief(slug, {
        raw_text: text,
        expected_updated_at: briefRef.current.updated_at,
      });
      paint(saved);
      const out = await api.organizeBrief(slug, text, locale);
      const fields: BriefFields = out.fields;
      if (proposedBlocks(fields).length === 0) {
        remember(null);
        setNote(t.paste.nothingFound);
        return;
      }
      remember({
        fields,
        decided: {},
        generatedAt: out.generated_at,
        cost: out.cost,
        offline: out.offline,
        redacted: parseRedacted(out.redacted),
      });
      setManual(true);
    } catch (e) {
      setError(errorText(copy, e));
    } finally {
      setBusy(null);
    }
  }

  const pending = proposal
    ? proposedBlocks(proposal.fields).filter((b) => !proposal.decided[b])
    : [];
  const hidden = parseRedacted(proposal?.redacted);

  async function accept(blocks: Block[]) {
    if (!proposal || blocks.length === 0) return;
    // the blocks of one proposal never share a key, so merging them is a plain assign
    const patch: BriefPatch = Object.assign(
      {},
      ...blocks.map((b) => patchFor(b, proposal.fields, brief)),
    );
    const saved = await save(patch);
    if (!saved) return;
    const decided = { ...proposal.decided };
    for (const b of blocks) decided[b] = 'accepted';
    remember({ ...proposal, decided });
  }

  function discard(blocks: Block[]) {
    if (!proposal) return;
    const decided = { ...proposal.decided };
    for (const b of blocks) decided[b] = 'discarded';
    remember({ ...proposal, decided });
  }

  async function structure() {
    setBusy('structure');
    setError(null);
    setNote(null);
    try {
      const prompt = await api.briefStructurePrompt(slug, locale);
      const result = await createAssistantClient({ base: '/api' }).send(slug, 'writer', {
        text: prompt.text,
        context: { screen: 'canvas', selection: [] },
        locale,
      });
      if (!result.ok) {
        setError(errorText(copy, new ApiError({ status: 409, code: assistantCode(result.code) })));
        return;
      }
      if (result.message.cards.length === 0) {
        setNote(fmt(t.structure.noCards, { reply: result.message.text }));
        return;
      }
      window.location.assign(`/p/${encodeURIComponent(slug)}/lienzo`);
    } catch (e) {
      setError(errorText(copy, e));
    } finally {
      setBusy(null);
    }
  }

  async function placeOnCanvas() {
    setBusy('canvas');
    setError(null);
    try {
      const root = `/v1/projects/${encodeURIComponent(slug)}/canvas`;
      // one Brief node is enough: a second click only says it is already there
      const board = (await (await api.raw(root)).json()) as {
        nodes?: { kind?: string; content?: { view?: string } | null }[];
      };
      if (board.nodes?.some((n) => n.kind === 'view' && n.content?.view === 'brief')) {
        setNote(t.canvas.already);
        return;
      }
      await api.raw(`${root}/nodes`, {
        method: 'POST',
        body: JSON.stringify([
          { kind: 'view', x: 40, y: -380, width: 380, height: 340, content: { view: 'brief' } },
        ]),
      });
      setNote(t.canvas.placed);
    } catch (e) {
      setError(errorText(copy, e));
    } finally {
      setBusy(null);
    }
  }

  const hasContent = brief.written.length > 0 || Boolean(brief.raw_text);
  const showPaste = canEdit && !hasContent && !manual && !proposal;
  const own = brief.self_initiated;
  const label = (b: Block) => t.fields[b];
  const stamp = brief.updated_at
    ? brief.updated_by_name
      ? fmt(t.updatedBy, {
          when: formatDateTime(locale, brief.updated_at),
          name: brief.updated_by_name,
        })
      : fmt(t.updated, { when: formatDateTime(locale, brief.updated_at) })
    : null;

  const pasteBox = (
    <div className="flex flex-col gap-3">
      <div>
        <Label htmlFor="brief-paste" className="sr-only">
          {t.paste.label}
        </Label>
        <Textarea
          id="brief-paste"
          rows={showPaste ? 8 : 7}
          value={pasted}
          placeholder={t.paste.placeholder}
          onChange={(e) => setPasted(e.target.value)}
          readOnly={!canEdit}
        />
      </div>
      {canEdit ? (
        <div className="flex flex-wrap items-center gap-3">
          <Button
            type="button"
            onClick={() => void organize()}
            disabled={busy !== null || !pasted.trim()}
          >
            <Sparkles aria-hidden="true" />
            {busy === 'organize'
              ? t.paste.organizing
              : `${brief.raw_text ? t.paste.again : t.paste.organize}${costLabel ? ` · ${costLabel}` : ''}`}
          </Button>
          {showPaste ? (
            <>
              <Button type="button" variant="outline" onClick={() => void pasteFromClipboard()}>
                <ClipboardPaste aria-hidden="true" />
                {t.paste.fromClipboard}
              </Button>
              <Button type="button" variant="ghost" onClick={() => setManual(true)}>
                {t.paste.manual}
              </Button>
            </>
          ) : null}
        </div>
      ) : null}
      {canEdit ? <p className="text-fg-muted text-sm">{t.paste.onlyProposes}</p> : null}
      {estimate?.free ? <p className="text-fg-muted text-xs">{t.paste.offline}</p> : null}
      {estimate?.paid && estimate.estimated_cost === null ? (
        <p className="text-fg-muted text-xs">{t.paste.noPrice}</p>
      ) : null}
    </div>
  );

  return (
    <div className="flex w-full flex-col gap-5">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <h1 className="font-display text-2xl">{t.title}</h1>
          <p className="text-fg-muted mt-1 max-w-prose text-sm">{t.subtitle}</p>
        </div>
        {canEdit ? (
          <fieldset className="m-0 flex gap-1 border-0 p-0">
            <legend className="sr-only">{t.kind.label}</legend>
            {(
              [
                [false, t.kind.client],
                [true, t.kind.own],
              ] as const
            ).map(([value, text]) => (
              <button
                key={text}
                type="button"
                aria-pressed={own === value}
                disabled={busy !== null}
                onClick={() => own !== value && void save({ self_initiated: value })}
                className={`focus-visible:ring-accent min-h-9 rounded-md border px-3 text-sm outline-none focus-visible:ring-2 ${
                  own === value
                    ? 'border-fg bg-surface-2 text-fg font-medium'
                    : 'border-control-border text-fg-muted hover:bg-surface-2'
                }`}
              >
                {text}
              </button>
            ))}
          </fieldset>
        ) : (
          <p className="text-fg-muted text-sm">{own ? t.kind.own : t.kind.client}</p>
        )}
      </header>

      <p ref={statusRef} role="status" aria-live="polite" className="min-h-5 text-sm">
        {error ? <span className="text-destructive">{error}</span> : note}
      </p>

      {!canEdit ? <p className="text-fg-muted text-sm">{t.readOnlyNote}</p> : null}

      {showPaste ? (
        <div className="grid items-start gap-5 @3xl:grid-cols-[minmax(0,3fr)_minmax(16rem,2fr)]">
          <section
            aria-label={t.paste.title}
            className="border-border-strong bg-surface rounded-lg border border-dashed p-6"
          >
            <ClipboardPaste className="text-fg-muted mb-3 size-6" aria-hidden="true" />
            <h2 className="text-lg font-medium">{t.paste.title}</h2>
            <p className="text-fg-muted mt-1 mb-4 text-sm">{t.paste.body}</p>
            {pasteBox}
          </section>
          <section
            aria-label={fmt(t.checklist.title, { n: BLOCKS.length })}
            className="border-border bg-surface rounded-lg border p-4"
          >
            <h2 className="text-sm font-medium">{fmt(t.checklist.title, { n: BLOCKS.length })}</h2>
            <p className="text-fg-muted mt-0.5 mb-3 text-xs">{t.checklist.hint}</p>
            <ul className="divide-border divide-y text-sm">
              {BLOCKS.map((b) => (
                <li key={b} className="flex items-center justify-between gap-3 py-2">
                  <span>{label(b)}</span>
                  <span className="text-fg-muted text-xs">
                    {isWritten(brief, b) ? t.checklist.written : t.checklist.empty}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        </div>
      ) : (
        <div className="grid items-start gap-5 @3xl:grid-cols-[minmax(0,3fr)_minmax(16rem,1fr)]">
          <div className="flex min-w-0 flex-col gap-4">
            {own && canEdit && brief.written.length === 0 ? (
              <div className="border-border bg-surface rounded-lg border p-4">
                <p className="font-medium">{t.hints.ownBanner}</p>
                <p className="text-fg-muted mt-1 text-sm">{t.hints.ownBannerBody}</p>
              </div>
            ) : null}

            {proposal && pending.length > 0 ? (
              <section
                aria-label={plural(locale, t.proposals.title, pending.length)}
                className="border-border bg-surface flex flex-wrap items-center justify-between gap-3 rounded-lg border p-4"
              >
                <div className="min-w-0">
                  <h2 className="text-sm font-medium">
                    {plural(locale, t.proposals.title, pending.length)}
                  </h2>
                  <p className="text-fg-muted text-sm">{t.proposals.body}</p>
                  {hidden.length > 0 ? (
                    <p
                      role="note"
                      className="border-warn mt-2 flex items-start gap-2 rounded-md border px-2 py-1.5 text-xs"
                    >
                      <EyeOff aria-hidden="true" className="text-warn mt-0.5 size-3.5 shrink-0" />
                      {fmt(copy.quality.masked.briefNotice, {
                        what: hidden
                          .map((k) => copy.quality.masked.kinds[k].what)
                          .join(copy.quality.masked.briefJoin),
                      })}
                    </p>
                  ) : null}
                  {proposal.cost !== null ? (
                    <p className="text-fg-muted data-mono mt-1 text-xs">
                      {fmt(t.proposals.costLine, { cost: formatCost(locale, proposal.cost) })}
                    </p>
                  ) : null}
                </div>
                {canEdit ? (
                  <div className="flex flex-wrap gap-2">
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => discard(pending)}
                      disabled={busy !== null}
                    >
                      {t.proposals.discardAll}
                    </Button>
                    <Button size="sm" onClick={() => void accept(pending)} disabled={busy !== null}>
                      <Check aria-hidden="true" />
                      {plural(locale, t.proposals.acceptAll, pending.length)}
                    </Button>
                  </div>
                ) : null}
              </section>
            ) : null}

            <div className="border-border bg-surface divide-border divide-y rounded-lg border">
              {BLOCKS.map((b) => {
                const proposed = proposal && proposedBlocks(proposal.fields).includes(b);
                const decision = proposal?.decided[b];
                const open = proposed && !decision;
                const heading = `brief-${b}`;
                return (
                  <section
                    key={b}
                    aria-labelledby={heading}
                    className="grid gap-2 px-4 py-4 @2xl:grid-cols-[11rem_minmax(0,1fr)] @2xl:gap-6"
                  >
                    <h2 id={heading} className="label-mono pt-0.5">
                      {label(b)}
                    </h2>
                    <div className="flex min-w-0 flex-col gap-2">
                      {open && proposal ? (
                        <div className="border-accent bg-accent-soft rounded-md border border-dashed p-3">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="label-mono">{t.proposals.proposal}</span>
                            {canEdit ? (
                              <span className="flex gap-1.5">
                                <Button
                                  size="sm"
                                  disabled={busy !== null}
                                  aria-label={fmt(t.proposals.acceptField, { field: label(b) })}
                                  onClick={() => void accept([b])}
                                >
                                  <Check aria-hidden="true" />
                                  {t.proposals.accept}
                                </Button>
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  disabled={busy !== null}
                                  aria-label={fmt(t.proposals.discardField, { field: label(b) })}
                                  onClick={() => discard([b])}
                                >
                                  <X aria-hidden="true" />
                                  {t.proposals.discard}
                                </Button>
                              </span>
                            ) : null}
                          </div>
                          <div className="mt-2">
                            <BlockView
                              block={b}
                              v={proposalView(proposal.fields, brief, b)}
                              copy={copy}
                              locale={locale}
                              referenceNames={[]}
                            />
                          </div>
                          {isWritten(brief, b) ? (
                            <div className="text-fg-muted mt-2 border-t border-dashed pt-2 text-xs">
                              <span className="label-mono mr-1.5">{t.proposals.now}</span>
                              <BlockView
                                block={b}
                                v={brief}
                                copy={copy}
                                locale={locale}
                                referenceNames={referenceNames}
                              />
                            </div>
                          ) : null}
                        </div>
                      ) : editing === b ? (
                        <BlockEditor
                          block={b}
                          brief={brief}
                          copy={copy}
                          key={b}
                          library={library}
                          leaving={editorLeaving}
                          onDone={() => setEditing(null)}
                          onSave={async (patch) => {
                            const next = await api.patchBrief(slug, patch);
                            paint(next);
                            return next;
                          }}
                          reload={async () => {
                            const next = await api.brief(slug);
                            paint(next);
                            return next;
                          }}
                        />
                      ) : (
                        <div className="flex items-start justify-between gap-3">
                          <div className="min-w-0 flex-1">
                            <BlockView
                              block={b}
                              v={brief}
                              copy={copy}
                              locale={locale}
                              referenceNames={referenceNames}
                            />
                            {proposal &&
                            proposedBlocks(proposal.fields).length > 0 &&
                            !proposed &&
                            !isWritten(brief, b) ? (
                              <p className="text-fg-muted mt-1 text-xs">
                                {fmt(t.proposals.notMentioned, { field: label(b).toLowerCase() })}
                              </p>
                            ) : null}
                          </div>
                          <span className="flex shrink-0 items-center gap-2">
                            {decision ? (
                              <span className="label-mono text-fg-muted">
                                {decision === 'accepted'
                                  ? t.proposals.applied
                                  : t.proposals.discarded}
                              </span>
                            ) : null}
                            {canEdit ? (
                              <Button
                                variant="ghost"
                                size="icon"
                                aria-label={fmt(t.editField, { field: label(b) })}
                                onClick={() => void openBlock(b)}
                                disabled={busy !== null}
                              >
                                <Pencil aria-hidden="true" />
                              </Button>
                            ) : null}
                          </span>
                        </div>
                      )}
                    </div>
                  </section>
                );
              })}
            </div>
          </div>

          <aside className="flex min-w-0 flex-col gap-4">
            <section
              className="border-border bg-surface rounded-lg border p-4"
              aria-label={t.paste.original}
            >
              <h2 className="text-sm font-medium">{t.paste.original}</h2>
              {brief.raw_text_at ? (
                <p className="text-fg-muted data-mono mb-3 text-xs">
                  {fmt(t.paste.pastedOn, { when: formatDateTime(locale, brief.raw_text_at) })}
                </p>
              ) : null}
              {pasteBox}
            </section>
            <section
              className="border-border bg-surface rounded-lg border p-4"
              aria-label={t.structure.title}
            >
              <h2 className="text-sm font-medium">{t.structure.title}</h2>
              <p className="text-fg-muted mt-1 text-sm">
                {own ? t.structure.bodyOwn : t.structure.body}
              </p>
              {canEdit ? (
                <Button
                  className="mt-3 w-full"
                  variant="outline"
                  onClick={() => void structure()}
                  disabled={busy !== null || brief.written.length === 0}
                >
                  <Sparkles aria-hidden="true" />
                  {busy === 'structure' ? t.structure.working : t.structure.action}
                </Button>
              ) : null}
              {brief.written.length === 0 && canEdit ? (
                <p className="text-fg-muted mt-2 text-xs">{t.structure.needsBrief}</p>
              ) : null}
            </section>
            <section
              className="border-border bg-surface rounded-lg border p-4"
              aria-label={t.canvas.title}
            >
              <h2 className="text-sm font-medium">{t.canvas.title}</h2>
              <p className="text-fg-muted mt-1 text-sm">{t.canvas.body}</p>
              <div className="mt-3 flex flex-wrap gap-2">
                {canEdit ? (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => void placeOnCanvas()}
                    disabled={busy !== null}
                  >
                    <LayoutDashboard aria-hidden="true" />
                    {busy === 'canvas' ? t.canvas.placing : t.canvas.action}
                  </Button>
                ) : null}
                <Button variant="ghost" size="sm" asChild>
                  <a href={`/p/${encodeURIComponent(slug)}/lienzo`}>{t.canvas.open}</a>
                </Button>
              </div>
            </section>
            <p className="text-fg-muted data-mono text-xs">
              {fmt(t.fieldsWritten, { n: brief.written.length, total: brief.total_fields })}
              {stamp ? ` · ${stamp}` : ''}
            </p>
          </aside>
        </div>
      )}
    </div>
  );
}

/** What the page shows for a proposal: its fields over the written ones, so a constraint
 * proposal that names only a duration still shows the formats already there. */
function proposalView(fields: BriefFields, brief: Brief, block: Block): View {
  if (block === 'constraints') {
    return { constraints: { ...brief.constraints, ...fields.constraints } };
  }
  return fields;
}

/** The assistant client reports a code of its own; the page's error table speaks problem codes. */
function assistantCode(code: string): string {
  const table: Record<string, string> = {
    cap: 'assistant_cap',
    off: 'assistant_off',
    unpriced: 'assistant_unpriced',
    spendOwnerOnly: 'spend_owner_only',
    spendUserCap: 'spend_user_cap',
  };
  return table[code] ?? code;
}
