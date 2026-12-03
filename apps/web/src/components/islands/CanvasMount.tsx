// SPDX-License-Identifier: AGPL-3.0-or-later
// The project canvas (ADR-009): @lightwake/canvas-ui mounted as a client-only island and wired to
// the API through the same-origin proxy. The canvas is a layout layer; the API stays the truth.
// Canvas first (Pen E40a/E40b): it fills the Board layout; the board sidebar, the Sitios complement
// and the shot inspector float over it, and the canvas keeps clear of them through `insets`.
import {
  type AgentWrite,
  type CanvasHandle,
  type CanvasPeer,
  defaultMessages,
  type Locale,
  type PinAnchor,
  ProjectCanvas,
} from '@lightwake/canvas-ui';
import '@lightwake/canvas-ui/style.css';
import { useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, assetUrl, browserApi } from '../../lib/api.ts';
import { boardCopy } from '../../lib/board.ts';
import { createCanvasApi } from '../../lib/canvasApi.ts';
import { anchorOfThread, createInputFor, pinsFromThreads } from '../../lib/collab.ts';
import { fmt, type Messages, plural } from '../../lib/i18n/index.ts';
import { decodeReferenceDrag, referencesClient } from '../../lib/references.ts';
import { dropOutcome, refusalKind, sortDropped } from '../../lib/scouting.ts';
import { pendingSentenceKey } from '../../lib/templates.ts';
import { dockedWidthOf } from '../assistant/assistantStore.ts';
import { useAssistant } from '../assistant/useAssistant.ts';
import { ReferencesPanel } from '../board/ReferencesPanel.tsx';
import { ShotInspector } from '../board/ShotInspector.tsx';
import { SitesPanel } from '../board/SitesPanel.tsx';
import { COMMENTS_STATE, COMMENTS_TOGGLE } from '../collab/CommentsButton.tsx';
import CommentsPanel from '../collab/CommentsPanel.tsx';
import { type CollabCopy, errorText, type Viewer } from '../collab/shared.ts';
import ThreadView from '../collab/ThreadView.tsx';
import { useThreads } from '../collab/useThreads.ts';
import { useLive } from '../live/useLive.ts';
import FrameBatchFlow, { type FrameBatchCopy } from './FrameBatchFlow.tsx';

interface Props {
  slug: string;
  locale: Locale;
  /** Texts of the file drop (E26). */
  copy: Pick<Messages, 'scouting' | 'references'> & FrameBatchCopy;
  /** E25: the project has no parts, shots or places, so the canvas asks for one sentence. */
  emptyProject?: boolean;
  /** Comments (ADR-038 v2): the texts and who is looking. Without it the canvas has no comment tool. */
  collab?: { copy: CollabCopy; viewer: Viewer };
}

const enc = encodeURIComponent;

// Chrome geometry, kept in step with Board.astro and BoardSidebar.astro.
const MARGIN = 12;
const SIDEBAR_LEFT = { expanded: 264, collapsed: 76 } as const;
const PANEL_WIDTH = 340;
const INSPECTOR_WIDTH = 340;
const PANEL_RIGHT = 336;
/** The top-right row (assistant badge and actions): the toolbar and the inspector start below it. */
const TOP_ROW = 56;
const readPendingSentence = (slug: string): string | undefined => {
  try {
    return window.sessionStorage.getItem(pendingSentenceKey(slug)) ?? undefined;
  } catch {
    return undefined;
  }
};
const sidebarCollapsed = () =>
  typeof document !== 'undefined' && document.documentElement.dataset.boardSidebar === 'collapsed';

export default function CanvasMount({ slug, locale, copy, emptyProject, collab }: Props) {
  // A sentence written on the new-project screen waits here (never in the URL) and is sent once.
  const [autoSentence] = useState(() => readPendingSentence(slug));
  useEffect(() => {
    try {
      window.sessionStorage.removeItem(pendingSentenceKey(slug));
    } catch {
      /* storage blocked */
    }
  }, [slug]);
  const t = copy.scouting;
  const [notice, setNotice] = useState<{
    tone: 'info' | 'error';
    text: string;
    title?: string;
    link?: boolean;
  } | null>(null);
  // E24: the shots a batch of frames is being prepared for (the flow asks before any cost).
  const [batchCodes, setBatchCodes] = useState<string[] | null>(null);
  const { client: liveClient, live } = useLive(slug);
  const api = useMemo(
    () => createCanvasApi(slug, { locale, ...(liveClient ? { live: liveClient } : {}) }),
    [slug, locale, liveClient],
  );
  // The others in the project, as the canvas draws them (cursor, selection, live move, follow). While
  // our own socket is down the last known list stays, so a follow does not end with «se ha ido»
  // just because WE lost the connection.
  const lastPeers = useRef<CanvasPeer[]>([]);
  const peers = useMemo<CanvasPeer[]>(() => {
    if (live.status === 'reconnecting') return lastPeers.current;
    const next: CanvasPeer[] = live.peers.map((p) => ({
      id: p.peer,
      user: p.user,
      name: p.name,
      image: p.image,
      color: p.color,
      // an agent (ADR-052) has no mouse: the canvas puts its cursor on the nodes it touches
      ...(p.kind === 'agent'
        ? {
            agent: {
              behalf: p.onBehalfOf?.name || null,
              activity: p.state.activity ?? null,
              updatedAt: p.activityAt ?? 0,
            },
          }
        : {}),
      cursor: p.state.cursor ?? null,
      selection: p.state.selection ?? [],
      viewport: p.state.viewport ?? null,
      moving: p.state.moving ?? null,
    }));
    lastPeers.current = next;
    return next;
  }, [live.peers, live.status]);
  // An agent's data event (ADR-052): the card text that changes next is revealed as typed and signed.
  const [agentWrites, setAgentWrites] = useState<AgentWrite[]>([]);
  const livePeers = useRef(live.peers);
  livePeers.current = live.peers;
  useEffect(() => {
    if (!liveClient) return;
    return liveClient.onEvent((event) => {
      const who = event.agent;
      if (!who) return;
      const behalf = livePeers.current.find((p) => p.peer === who.peer)?.onBehalfOf?.name ?? null;
      const at = Date.now();
      // the last few: several rows can change one after the other, each card looks for its own
      setAgentWrites((all) =>
        [
          ...all.filter((w) => at - w.at < 5000),
          { at, name: who.name, behalf, ids: event.ids },
        ].slice(-20),
      );
    });
  }, [liveClient]);
  const messages = useMemo(() => defaultMessages(locale), [locale]);
  const base = `/p/${enc(slug)}`;
  const board = useMemo(() => boardCopy(locale), [locale]);
  const [collapsed, setCollapsed] = useState(sidebarCollapsed);
  // One complement panel at a time in the left slot: Sitios or Referencias.
  const [leftPanel, setLeftPanel] = useState<'sites' | 'references' | null>(null);
  const sitesOpen = leftPanel === 'sites';
  const canvasHandle = useRef<CanvasHandle | null>(null);
  const [site, setSite] = useState<{ id: string; shotCodes: string[] } | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [dismissed, setDismissed] = useState<string | null>(null);
  const [proposalOpen, setProposalOpen] = useState(false);
  // The Director column covers the right edge: the canvas and the inspector move left of it.
  // Its width is the one the user dragged it to (0 when closed or floating as an overlay).
  const assistantRight = dockedWidthOf(useAssistant());

  // Comments (DESIGN.md §6g): the tool (key C), the draft, the open thread, the panel and the pins.
  const threads = useThreads(slug);
  const [commentMode, setCommentMode] = useState(false);
  const [draft, setDraft] = useState<PinAnchor | null>(null);
  const [openThread, setOpenThread] = useState<string | null>(null);
  const [panelOpen, setPanelOpen] = useState(false);
  const [showPins, setShowPins] = useState(true);
  const [commentError, setCommentError] = useState<string | null>(null);
  const [ignored, setIgnored] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const mountRef = useRef<HTMLDivElement>(null);
  const pins = useMemo(
    () =>
      pinsFromThreads(
        threads.threads,
        new Set(
          threads.threads.flatMap((t) =>
            t.anchor.kind === 'shot' && t.anchor.label ? [t.anchor.label] : [],
          ),
        ),
      ),
    [threads.threads],
  );
  const openCount = threads.threads.filter((t) => t.status === 'open').length;
  useEffect(() => {
    window.dispatchEvent(
      new CustomEvent(COMMENTS_STATE, { detail: { open: panelOpen, count: openCount } }),
    );
  }, [panelOpen, openCount]);
  useEffect(() => {
    const onToggle = () => setPanelOpen((v) => !v);
    window.addEventListener(COMMENTS_TOGGLE, onToggle);
    return () => window.removeEventListener(COMMENTS_TOGGLE, onToggle);
  }, []);
  const current = threads.threads.find((t) => t.id === openThread) ?? null;
  const closeThread = () => {
    setOpenThread(null);
    setDraft(null);
    setCommentError(null);
    setIgnored([]);
  };
  const openById = (id: string) => {
    setDraft(null);
    setCommentError(null);
    setIgnored([]);
    setOpenThread(id);
    void threads.open(id).catch(() => {});
  };
  const closeRef = useRef(closeThread);
  closeRef.current = closeThread;
  useEffect(() => {
    if (!openThread && !draft) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') closeRef.current();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [openThread, draft]);
  const run = async <T,>(job: () => Promise<T>): Promise<T | null> => {
    if (!collab) return null;
    setBusy(true);
    setCommentError(null);
    try {
      return await job();
    } catch (error) {
      setCommentError(errorText(error, collab.copy));
      return null;
    } finally {
      setBusy(false);
    }
  };
  const whereOf = (anchor: PinAnchor | null, label?: string | null, kind?: string) => {
    if (!collab) return '';
    if (anchor?.kind === 'shot') return `${collab.copy.panel.anchors.shot} ${anchor.code}`;
    if (anchor?.kind === 'node') {
      const tag = collab.copy.panel.anchors[anchor.type];
      return `${tag ?? ''} ${anchor.label ?? ''}`.trim();
    }
    if (anchor?.kind === 'canvas' || kind === 'canvas') return collab.copy.panel.anchorCanvas;
    const tag = collab.copy.panel.anchors[kind as keyof typeof collab.copy.panel.anchors];
    return label ? `${tag ?? ''} ${label}`.trim() : (tag ?? '');
  };
  // the open thread's window hangs from its anchor, on the canvas (it follows pan and zoom there)
  const windowAnchor: PinAnchor | null = draft ?? (current ? anchorOfThread(current) : null);
  const windowWhere = draft
    ? whereOf(draft)
    : whereOf(windowAnchor, current?.anchor.label, current?.anchor.kind);
  const canvasWindow =
    collab && (draft || current)
      ? {
          anchor: windowAnchor,
          label: fmt(collab.copy.thread.kicker, { where: windowWhere }),
          children: (
            <ThreadView
              copy={collab.copy}
              locale={locale}
              viewer={collab.viewer}
              people={threads.people}
              thread={draft ? null : current}
              where={windowWhere}
              busy={busy}
              error={commentError}
              ignored={ignored}
              onClose={closeThread}
              onCreate={async (body) => {
                if (!draft) return;
                const made = await run(() => threads.create(createInputFor(draft, body)));
                if (made) {
                  setDraft(null);
                  setOpenThread(made.id);
                  setIgnored(made.ignored_mentions ?? []);
                }
              }}
              onReply={async (body) => {
                if (!current) return;
                const done = await run(() => threads.reply(current.id, body));
                if (done) setIgnored(done.ignored_mentions ?? []);
              }}
              onResolve={async () => {
                if (current) await run(() => threads.resolve(current.id));
              }}
              onReopen={async () => {
                if (current) await run(() => threads.reopen(current.id));
              }}
            />
          ),
        }
      : null;

  useEffect(() => {
    const onFold = (event: Event) =>
      setCollapsed(Boolean((event as CustomEvent<{ collapsed: boolean }>).detail?.collapsed));
    const onPanel = (event: Event) => {
      const panel = (event as CustomEvent<{ panel: string }>).detail?.panel;
      if (panel === 'sites' || panel === 'references') {
        setLeftPanel((open) => (open === panel ? null : panel));
        if (panel !== 'sites') setSite(null);
      }
    };
    window.addEventListener('lightwake:board-sidebar', onFold);
    window.addEventListener('lightwake:board-panel', onPanel);
    return () => {
      window.removeEventListener('lightwake:board-sidebar', onFold);
      window.removeEventListener('lightwake:board-panel', onPanel);
    };
  }, []);

  // One shot selected opens its inspector; a proposal on the right takes the place instead.
  const single = selected.length === 1 ? (selected[0] ?? null) : null;
  const inspectorCode =
    single && single !== dismissed && !proposalOpen && !panelOpen ? single : null;
  const sidebarLeft = collapsed ? SIDEBAR_LEFT.collapsed : SIDEBAR_LEFT.expanded;
  const panelLeft = sidebarLeft;
  const insets = {
    top: TOP_ROW,
    left: sidebarLeft + (leftPanel ? PANEL_WIDTH + MARGIN : 0),
    right:
      assistantRight +
      (inspectorCode ? INSPECTOR_WIDTH + 2 * MARGIN : panelOpen ? PANEL_RIGHT + 2 * MARGIN : 0),
    bottom: 0,
  };
  const go = (path: string, codes: string[]) => {
    window.location.assign(`${base}/${path}?shots=${codes.map(enc).join(',')}`);
  };

  // E26: photos dropped on the canvas go through the scouting endpoint; a photo with GPS comes
  // back as a pending proposal that the canvas already draws as ghost nodes. A PDF of permits
  // would need AI to be read, so it is refused with that reason.
  const onDropFiles = async (files: File[], position: { x: number; y: number }) => {
    const sorted = sortDropped(files);
    const images = sorted.images.flatMap((i) => (files[i] ? [files[i]] : []));
    const skipped: string[] = [];
    if (sorted.pdfs.length > 0) skipped.push(t.canvas.pdfDisabled);
    if (sorted.other.length > 0) skipped.push(t.canvas.otherIgnored);
    if (images.length === 0) {
      setNotice({ tone: 'info', text: skipped.join(' '), title: t.canvas.pdfTooltip });
      return;
    }
    setNotice({ tone: 'info', text: fmt(t.canvas.uploading, { n: images.length }) });
    try {
      const { items } = await browserApi().uploadScouting(slug, images, position);
      const refused = items.filter((i) => i.error);
      const reasons = refused.map((i) =>
        fmt(t.refused, { name: i.name ?? '—', reason: t.refusedReason[refusalKind(i.error)] }),
      );
      const outcome = dropOutcome(items);
      const left = [
        outcome.proposals > 0 ? plural(locale, t.canvas.proposed, outcome.proposals) : null,
        outcome.without > 0 ? plural(locale, t.canvas.noProposal, outcome.without) : null,
      ].filter((line): line is string => line !== null);
      setNotice({
        tone: refused.length > 0 ? 'error' : 'info',
        text: [...left, ...reasons, ...skipped].join(' '),
        title: t.canvas.pdfTooltip,
        link: outcome.without > 0,
      });
    } catch {
      setNotice({ tone: 'error', text: t.uploadFailed });
    }
  };

  // A reference from the panel: saved to the library (noted on the shot when it lands on one),
  // then the canvas places the image node and, over a shot, the REFERENCE edge.
  const onDropReference = async (payload: string, target: { shotCode: string | null }) => {
    const drag = decodeReferenceDrag(payload);
    if (!drag) return null;
    const refs = copy.references;
    try {
      const saved = await referencesClient(browserApi()).save({
        provider: drag.provider,
        id: drag.id,
        project: slug,
        shot: target.shotCode ?? undefined,
      });
      setNotice({
        tone: 'info',
        text: target.shotCode
          ? fmt(refs.canvas.addedLinked, { code: target.shotCode })
          : refs.canvas.added,
      });
      return { asset: saved.reference.asset, caption: drag.caption || saved.reference.title };
    } catch (error) {
      const text =
        error instanceof ApiError
          ? error.status === 403
            ? refs.canvas.viewOnly
            : error.status === 429
              ? fmt(refs.rateLimited, { provider: refs.providers[drag.provider] })
              : (copy.errors[error.kind] ?? refs.saveFailed)
          : refs.saveFailed;
      setNotice({ tone: 'error', text });
      throw error;
    }
  };

  return (
    <>
      <div ref={mountRef} data-canvas-mount={slug} className="relative h-full w-full">
        <ProjectCanvas
          peers={peers}
          agentWrites={agentWrites}
          followingUser={live.following}
          onFollowChange={(user) => liveClient?.setFollowing(user)}
          onPresence={(patch) => liveClient?.sendPresence(patch)}
          insets={insets}
          highlightShots={site?.shotCodes}
          onSelectionChange={(codes) => {
            setSelected(codes);
            setDismissed(null);
          }}
          onProposalChange={setProposalOpen}
          api={api}
          locale={locale}
          messages={messages}
          getAssetUrl={assetUrl}
          emptyProject={emptyProject}
          autoSentence={emptyProject ? autoSentence : undefined}
          onDropFiles={(files, position) => void onDropFiles(files, position)}
          onDropReference={onDropReference}
          onReady={(handle) => {
            canvasHandle.current = handle;
          }}
          onOpenShot={(code) => window.location.assign(`${base}/planos/${enc(code)}`)}
          onShowMap={(codes) => go('sitios', codes)}
          onGuideWithThese={(codes) => go('exportar', codes)}
          onGenerateFrames={(codes) => setBatchCodes(codes)}
          {...(collab
            ? {
                commentPins: pins,
                commentDraft: draft ? { anchor: draft } : null,
                selectedPinId: openThread,
                showCommentPins: showPins,
                commentMode,
                onCommentModeChange: setCommentMode,
                onCommentAt: (anchor: PinAnchor) => {
                  setOpenThread(null);
                  setCommentError(null);
                  setDraft(anchor);
                  setCommentMode(false);
                },
                onPinOpen: openById,
                threadWindow: canvasWindow,
              }
            : {})}
        />
        {sitesOpen ? (
          <div
            className="absolute z-20 flex flex-col"
            style={{ left: panelLeft, top: TOP_ROW + MARGIN, bottom: MARGIN }}
          >
            <SitesPanel
              slug={slug}
              locale={locale}
              copy={board}
              selectedId={site?.id ?? null}
              onSelect={setSite}
              onClose={() => {
                setLeftPanel(null);
                setSite(null);
              }}
            />
          </div>
        ) : null}
        {leftPanel === 'references' ? (
          <div
            className="absolute z-20 flex flex-col"
            style={{ left: panelLeft, top: TOP_ROW + MARGIN, bottom: MARGIN }}
          >
            <ReferencesPanel
              slug={slug}
              copy={copy}
              shotCode={single}
              onAdd={async (payload) => {
                await canvasHandle.current?.addReference(payload);
              }}
              onClose={() => setLeftPanel(null)}
            />
          </div>
        ) : null}
        {collab && panelOpen ? (
          <div
            className="absolute z-20 flex flex-col"
            style={{ right: assistantRight + MARGIN, top: TOP_ROW + MARGIN, bottom: MARGIN }}
          >
            <CommentsPanel
              copy={collab.copy}
              locale={locale}
              viewer={collab.viewer}
              threads={threads.threads}
              selectedId={openThread}
              showPins={showPins}
              onShowPins={setShowPins}
              onOpen={openById}
              onClose={() => setPanelOpen(false)}
            />
          </div>
        ) : null}
        {inspectorCode ? (
          <div
            className="absolute z-20 flex flex-col"
            style={{ right: assistantRight + MARGIN, top: TOP_ROW + MARGIN, bottom: MARGIN }}
          >
            <ShotInspector
              key={inspectorCode}
              slug={slug}
              locale={locale}
              copy={board}
              code={inspectorCode}
              onClose={() => setDismissed(inspectorCode)}
            />
          </div>
        ) : null}
      </div>
      <FrameBatchFlow
        slug={slug}
        codes={batchCodes}
        locale={locale}
        copy={copy}
        onClose={(reload) => {
          setBatchCodes(null);
          if (reload) window.location.reload();
        }}
      />
      {notice ? (
        <p
          role={notice.tone === 'error' ? 'alert' : 'status'}
          title={notice.title}
          style={{ left: insets.left + MARGIN, bottom: 120 }}
          className={`border-border bg-surface absolute z-20 flex max-w-md items-center gap-2 rounded-md border px-3 py-2 text-sm ${notice.tone === 'error' ? 'text-destructive' : 'text-fg-muted'}`}
        >
          {notice.text}
          {notice.link ? (
            <a className="underline" href={`${base}/sitios/scouting`}>
              {t.canvas.openScouting}
            </a>
          ) : null}
          <button type="button" className="label-mono underline" onClick={() => setNotice(null)}>
            {'×'}
          </button>
        </p>
      ) : null}
    </>
  );
}
