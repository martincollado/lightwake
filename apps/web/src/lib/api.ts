// SPDX-License-Identifier: AGPL-3.0-or-later
// API client. Server side it talks to API_URL forwarding the session cookie (or the dev bypass
// token); in the browser, islands call the same-origin proxy under /api/v1.

import type { DeletionPreview } from './accountDeletion.ts';
import type { AudioTimeline, CuePatch, SegmentBody, SegmentPatch } from './audio.ts';
import type { RunResponse } from './audioGenerate.ts';
import type { BatchOut, BatchQueuedOut } from './batch.ts';
import type { Brief, BriefPatch, OrganizeEstimate, OrganizeResult } from './brief.ts';
import type { Chain } from './chain.ts';
import type {
  ActivityPage,
  AnchorKind,
  NotificationList,
  NotificationPref,
  ProjectChanges,
  ThreadCounts,
  ThreadOut,
} from './collab.ts';
import type { DayPlan, ProgressResult } from './dayPlan.ts';
import type { FrameStylePreset, StyleEstimate, StyleProposal } from './frameStyles.ts';
import type { BudgetedGeneration, FrameVersion } from './frames.ts';
import type {
  CatalogModel,
  DroneCheck,
  GearAlert,
  GearChecklist,
  GearDocument,
  GearDocumentBody,
  GearItem,
  GearItemBody,
  GearItemDetail,
  GearItemPatchBody,
  GearKit,
  GearMaintenance,
  GearPhotoJob,
  ImportLine,
  MaintenanceKind,
} from './gear.ts';
import type {
  EnrichAvailability,
  EnrichRequest,
  EnrichResponse,
  EnrichStatusBody,
  GearModelSheet,
  ModelReviewBody,
} from './gearEnrich.ts';
import type { Narrator, NarratorBody } from './narrators.ts';
import type { ProjectNarratorResult, ProjectNarratorWrite } from './narratorVoice.ts';
import type { VoiceBlockWrite } from './pasteScript.ts';
import type { PermitItem, PermitRow, ReleaseItem } from './preparation.ts';
import type { ProjectDeletionPreview } from './projectDeletion.ts';
import type { SetOut } from './spendBulk.ts';
import type { SetQueuedOut } from './spendRun.ts';
import type {
  SupportDesk,
  SupportKind,
  SupportMessage,
  SupportThread,
  SupportTicket,
} from './support.ts';
import type { TemplateEntry, TemplateOptionsBody } from './templates.ts';
import type {
  ChecklistRow,
  CoordinatesPatch,
  DroneBriefing,
  IntegrationInfo,
  IntegrationTestResult,
  Invitation,
  LocationSun,
  LocationTides,
  McpTokenCreated,
  McpTokenInfo,
  Me,
  Member,
  NewProject,
  Pending,
  PermitPatch,
  PersonPatch,
  Place,
  PlaceWrite,
  ProjectAccess,
  ProjectDoc,
  ProjectDocument,
  ProjectPerson,
  ProjectSummary,
  ProjectWeather,
  ProviderKeyInfo,
  RestoreReport,
  Role,
  ScoutingPhoto,
  ScoutingUploadItem,
  SettingsSection,
  ShotGearLinks,
  ShotPatch,
  ShotsPlaceBody,
  ShotsPlaced,
  ShotsUndo,
  ShotsUndone,
  ShotUnlinked,
  SiteLocation,
  SiteWrite,
  Snapshot,
  SpaceKeyCreated,
  SpaceKeyInfo,
  SpendPolicy,
  SpendRow,
  SpendSummary,
  Sun,
  Team,
  WorkspaceSettings,
} from './types.ts';
import type { WorkspaceItem } from './workspaces.ts';

export const DEV_BYPASS_TOKEN = 'dev-bypass-token';

export type ErrorKind =
  | 'network'
  | 'unauthorized'
  | 'forbidden'
  | 'not_found'
  | 'conflict'
  | 'validation'
  | 'server'
  | 'unknown';

/** Error raised for every non-2xx answer and for a failed connection (status 0). */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string | null;
  readonly title: string | null;
  readonly type: string | null;
  /** The problem's `context` (the API stringifies every value): `reason` for an unavailable AI search. */
  readonly context: Record<string, string>;
  /** A `stale` conflict (409) carries the row as it is now, as real JSON (ADR-038 §3). */
  readonly current: Record<string, unknown> | null;

  constructor(init: {
    status: number;
    code?: string | null;
    title?: string | null;
    type?: string | null;
    context?: Record<string, string> | null;
    current?: Record<string, unknown> | null;
    message?: string;
  }) {
    super(init.message ?? init.title ?? `HTTP ${init.status}`);
    this.name = 'ApiError';
    this.status = init.status;
    this.code = init.code ?? null;
    this.title = init.title ?? null;
    this.type = init.type ?? null;
    this.context = init.context ?? {};
    this.current = init.current ?? null;
  }

  get kind(): ErrorKind {
    return errorKind(this.status);
  }
}

/** Maps an HTTP status to the kind used to pick a message from the catalogue. */
export function errorKind(status: number): ErrorKind {
  if (status === 0) return 'network';
  if (status === 401) return 'unauthorized';
  if (status === 403) return 'forbidden';
  if (status === 404) return 'not_found';
  if (status === 409 || status === 412) return 'conflict';
  if (status === 400 || status === 422) return 'validation';
  if (status >= 500) return 'server';
  return 'unknown';
}

interface Problem {
  type?: unknown;
  title?: unknown;
  status?: unknown;
  code?: unknown;
  context?: unknown;
  current?: unknown;
}

const str = (value: unknown): string | null => (typeof value === 'string' ? value : null);

/** Keeps only the string entries of a problem's `context`. */
function stringRecord(value: unknown): Record<string, string> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {};
  const out: Record<string, string> = {};
  for (const [key, entry] of Object.entries(value)) if (typeof entry === 'string') out[key] = entry;
  return out;
}

/** Builds an ApiError from a response (problem+json when present, plain status otherwise). */
export async function errorFromResponse(response: Response): Promise<ApiError> {
  let problem: Problem = {};
  const contentType = response.headers.get('content-type') ?? '';
  if (contentType.includes('json')) {
    try {
      const body: unknown = await response.json();
      if (body && typeof body === 'object') problem = body as Problem;
    } catch {
      // Not parseable: fall back to the bare status.
    }
  }
  return new ApiError({
    status: response.status,
    code: str(problem.code),
    title: str(problem.title),
    type: str(problem.type),
    context: stringRecord(problem.context),
    current:
      problem.current && typeof problem.current === 'object' && !Array.isArray(problem.current)
        ? (problem.current as Record<string, unknown>)
        : null,
  });
}

export interface ApiOptions {
  /** Base URL: the real API server side, the same-origin `/api` proxy in the browser. */
  base: string;
  /** Extra headers (Cookie / Authorization when running on the server). */
  headers?: Record<string, string>;
  fetch?: typeof fetch;
}

/** A query string from the entries that have a value. */
const qs = (query: Record<string, string>): string => {
  const entries = Object.entries(query).filter(([, v]) => v !== '');
  return entries.length ? `?${new URLSearchParams(entries).toString()}` : '';
};

/** Path segments are URL-encoded: shot codes such as `1.1` and project refs travel safely. */
const seg = (value: string) => encodeURIComponent(value);

export function createApi(options: ApiOptions) {
  const doFetch = options.fetch ?? fetch;

  async function raw(path: string, init: RequestInit = {}): Promise<Response> {
    let response: Response;
    try {
      response = await doFetch(`${options.base}${path}`, {
        ...init,
        headers: {
          accept: 'application/json',
          ...(init.body && typeof init.body === 'string'
            ? { 'content-type': 'application/json' }
            : {}),
          ...options.headers,
          ...((init.headers as Record<string, string> | undefined) ?? {}),
        },
      });
    } catch {
      throw new ApiError({ status: 0, title: 'network' });
    }
    if (!response.ok) throw await errorFromResponse(response);
    return response;
  }

  async function json<T>(path: string, init?: RequestInit): Promise<T> {
    const response = await raw(path, init);
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  }

  /** A save of a form that saves itself: it must arrive even if the page is being left. */
  const leaving = (body: unknown): RequestInit => ({ ...send('PATCH', body), keepalive: true });
  const send = (method: string, body?: unknown): RequestInit => ({
    method,
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });

  return {
    raw,
    me: () => json<Me>('/v1/me'),
    updateMe: (patch: { language?: string; theme?: string }) =>
      json<Me>('/v1/me', send('PATCH', patch)),
    projects: () => json<ProjectSummary[]>('/v1/projects'),
    /** The workspaces the person belongs to (`active` marks the one this session acts in). */
    workspaces: () => json<WorkspaceItem[]>('/v1/workspaces'),
    /** Creates a workspace owned by the caller; it is not activated (switch with the next call). */
    createWorkspace: (name: string) =>
      json<WorkspaceItem>('/v1/workspaces', send('POST', { name })),
    activateWorkspace: (workspaceId: string) =>
      json<{ workspace_id: string; role: Role }>(
        '/v1/workspaces/active',
        send('POST', { workspace_id: workspaceId }),
      ),
    removeReference: (id: string) => json<void>(`/v1/references/${seg(id)}`, send('DELETE')),
    spendToday: () =>
      json<{ people: { member_id: string | null; user_id: string; spent: number }[] }>(
        '/v1/spend/today',
      ),
    createProject: (project: NewProject) =>
      json<ProjectSummary>('/v1/projects', send('POST', project)),
    templates: (locale: string) => json<TemplateEntry[]>(`/v1/templates?locale=${seg(locale)}`),
    createFromTemplate: (body: {
      template_id: string;
      name: string;
      locale: string;
      options: TemplateOptionsBody;
    }) => json<ProjectSummary>('/v1/projects/from-template', send('POST', body)),
    /** The v0 importer: how the invented example project is restored. */
    importV0: (document: unknown) => json<ProjectSummary>('/v1/import/v0', send('POST', document)),
    /** Deletes every shot still marked as a template example (an automatic snapshot first). */
    deleteExampleShots: (ref: string) =>
      json<{ deleted: string[]; missing: string[]; snapshot_id: string | null }>(
        `/v1/projects/${seg(ref)}/shots/examples`,
        send('DELETE'),
      ),
    // ── Archive, recover, delete (docs/project-deletion.md) ──
    archiveProject: (ref: string) =>
      json<ProjectSummary>(`/v1/projects/${seg(ref)}/archive`, send('POST')),
    recoverProject: (ref: string) =>
      json<ProjectSummary>(`/v1/projects/${seg(ref)}/recover`, send('POST')),
    projectDeletion: (ref: string) =>
      json<ProjectDeletionPreview>(`/v1/projects/${seg(ref)}/deletion`),
    deleteProject: (ref: string, confirm: string) =>
      json<void>(`/v1/projects/${seg(ref)}?confirm=${seg(confirm)}`, send('DELETE')),
    project: (ref: string) => json<ProjectDoc>(`/v1/projects/${seg(ref)}`),
    createDocument: (ref: string, body: { kind?: string; title: string; body_md: string }) =>
      json<ProjectDocument>(`/v1/projects/${seg(ref)}/documents`, send('POST', body)),
    updateDocument: (
      ref: string,
      id: string,
      patch: { title?: string; body_md?: string; expected_updated_at?: string },
    ) =>
      json<ProjectDocument>(`/v1/projects/${seg(ref)}/documents/${seg(id)}`, send('PATCH', patch)),
    deleteDocument: (ref: string, id: string, expectedUpdatedAt: string) =>
      json<unknown>(
        `/v1/projects/${seg(ref)}/documents/${seg(id)}?expected_updated_at=${seg(expectedUpdatedAt)}`,
        send('DELETE'),
      ),
    /** Upserts voice blocks by code; a field left out keeps what the block has. */
    putVoiceBlocks: (ref: string, items: (VoiceBlockWrite & { author?: string })[]) =>
      json<{ count: number }>(`/v1/projects/${seg(ref)}/voice-blocks`, send('PUT', items)),
    /** Who narrates the whole project (ADR-058); `narrator_id: null` clears it. */
    setProjectNarrator: (ref: string, body: ProjectNarratorWrite) =>
      json<ProjectNarratorResult>(`/v1/projects/${seg(ref)}/narrator`, send('PUT', body)),
    /** Makes an image the project already uses its cover; `null` clears it. */
    setCover: (ref: string, assetId: string | null) =>
      assetId === null
        ? json<ProjectSummary>(`/v1/projects/${seg(ref)}/cover`, send('DELETE'))
        : json<ProjectSummary>(
            `/v1/projects/${seg(ref)}/cover`,
            send('PUT', { asset_id: assetId }),
          ),
    patchProject: (ref: string, patch: Record<string, unknown>) =>
      json<unknown>(`/v1/projects/${seg(ref)}`, send('PATCH', patch)),
    putShots: (ref: string, shots: ShotPatch[]) =>
      json<unknown>(`/v1/projects/${seg(ref)}/shots`, send('PUT', shots)),
    /** Deletes rows of the project (ADR-036): an automatic snapshot is taken first. */
    deleteRows: (
      ref: string,
      kind: 'shots' | 'parts' | 'locations' | 'permits' | 'documents' | 'people',
      refs: string[],
      withShots = false,
    ) =>
      json<{ deleted: string[]; missing: string[]; snapshot_id: string | null }>(
        `/v1/projects/${seg(ref)}/${kind}`,
        send('DELETE', kind === 'parts' ? { refs, with_shots: withShots } : { refs }),
      ),
    orderShots: (ref: string, order: string[]) =>
      json<unknown>(`/v1/projects/${seg(ref)}/shots/order`, send('POST', { order })),
    putReality: (
      ref: string,
      code: string,
      reality: { status: string; note: string | null; checked_on?: string | null },
    ) => json<unknown>(`/v1/projects/${seg(ref)}/shots/${seg(code)}/reality`, send('PUT', reality)),
    chain: (ref: string) => json<Chain>(`/v1/projects/${seg(ref)}/chain`),
    pending: (ref: string) => json<Pending>(`/v1/projects/${seg(ref)}/pending`),
    snapshots: (ref: string) => json<Snapshot[]>(`/v1/projects/${seg(ref)}/snapshots`),
    createSnapshot: (ref: string, label: string) =>
      json<Snapshot>(`/v1/projects/${seg(ref)}/snapshots`, send('POST', { label })),
    restoreSnapshot: (ref: string, id: string) =>
      json<RestoreReport>(`/v1/projects/${seg(ref)}/snapshots/${seg(id)}/restore`, send('POST')),
    exportGuide: (ref: string) =>
      raw(`/v1/projects/${seg(ref)}/exports/guide`, { method: 'POST', headers: { accept: '*/*' } }),
    sun: (query: { lat: number; lon: number; date: string; tz?: string | null }) => {
      const params = new URLSearchParams({
        lat: String(query.lat),
        lon: String(query.lon),
        date: query.date,
      });
      if (query.tz) params.set('tz', query.tz);
      return json<Sun>(`/v1/sun?${params.toString()}`);
    },
    audio: (ref: string) => json<AudioTimeline>(`/v1/projects/${seg(ref)}/audio`),
    setActiveTake: (ref: string, block: string, takeId: string) =>
      json<AudioTimeline>(
        `/v1/projects/${seg(ref)}/audio/blocks/${seg(block)}/active-take`,
        send('PUT', { take_id: takeId }),
      ),
    /** The block's narrator (E110f): a live narrator of the workspace, or null to unlink. */
    setBlockNarrator: (ref: string, block: string, narratorId: string | null) =>
      json<AudioTimeline>(
        `/v1/projects/${seg(ref)}/audio/blocks/${seg(block)}/narrator`,
        send('PUT', { narrator_id: narratorId }),
      ),
    /** Use this sound file for the cue (a generated candidate): the explicit «use this one». */
    setCueAsset: (ref: string, cueId: string, assetId: string) =>
      json<AudioTimeline>(
        `/v1/projects/${seg(ref)}/audio/cues/${seg(cueId)}/asset`,
        send('PUT', { asset_id: assetId }),
      ),
    /** Makes one music piece (by name) the active one; the others are switched off. */
    activateMusicPiece: (ref: string, name: string) =>
      json<AudioTimeline>(
        `/v1/projects/${seg(ref)}/audio/music`,
        send('PUT', [{ name, active: true }]),
      ),
    patchCue: (ref: string, cueId: string, patch: CuePatch) =>
      json<AudioTimeline>(
        `/v1/projects/${seg(ref)}/audio/cues/${seg(cueId)}`,
        send('PATCH', patch),
      ),
    addSegment: (ref: string, body: SegmentBody) =>
      json<AudioTimeline>(`/v1/projects/${seg(ref)}/audio/segments`, send('POST', body)),
    patchSegment: (ref: string, id: string, patch: SegmentPatch) =>
      json<AudioTimeline>(
        `/v1/projects/${seg(ref)}/audio/segments/${seg(id)}`,
        send('PATCH', patch),
      ),
    deleteSegment: (ref: string, id: string) =>
      json<AudioTimeline>(`/v1/projects/${seg(ref)}/audio/segments/${seg(id)}`, send('DELETE')),
    /**
     * One-click fixes for the mix warnings `mix.head_silence` and `mix.tail_silence`:
     * `cover-with-music` stretches the music over the silent head and/or tail; `trim-to-content`
     * ends the project at the last sound. Both answer with the fresh timeline.
     */
    coverWithMusic: (ref: string, edge: 'head' | 'tail') =>
      json<AudioTimeline>(
        `/v1/projects/${seg(ref)}/audio/mix/cover-with-music`,
        send('POST', { head: edge === 'head', tail: edge === 'tail' }),
      ),
    trimToContent: (ref: string) =>
      json<AudioTimeline>(`/v1/projects/${seg(ref)}/audio/mix/trim-to-content`, send('POST')),
    locations: (ref: string) => json<SiteLocation[]>(`/v1/projects/${seg(ref)}/locations`),
    location: (ref: string, key: string) =>
      json<SiteLocation>(`/v1/projects/${seg(ref)}/locations/${seg(key)}`),
    locationSun: (ref: string, key: string, date?: string) =>
      json<LocationSun>(
        `/v1/projects/${seg(ref)}/locations/${seg(key)}/sun${date ? `?date=${seg(date)}` : ''}`,
      ),
    /** Predicted tides of one local day (default today in the site's zone), or why there are none. */
    locationTides: (ref: string, key: string, date?: string) =>
      json<LocationTides>(
        `/v1/projects/${seg(ref)}/locations/${seg(key)}/tides${date ? `?date=${seg(date)}` : ''}`,
      ),
    /** Aerset's drone briefing of a place (stored answer, or asked when an editor opens it). */
    locationDroneBriefing: (ref: string, key: string, date?: string) =>
      json<DroneBriefing>(
        `/v1/projects/${seg(ref)}/locations/${seg(key)}/drone-briefing${date ? `?date=${seg(date)}` : ''}`,
      ),
    /** Asks Aerset again (one briefing of the studio's allowance). */
    refreshDroneBriefing: (ref: string, key: string, date?: string) =>
      json<DroneBriefing>(
        `/v1/projects/${seg(ref)}/locations/${seg(key)}/drone-briefing/refresh${date ? `?date=${seg(date)}` : ''}`,
        send('POST'),
      ),
    /** Sends exactly name, lat and lon: the service keeps every other field as it is. */
    putCoordinates: (ref: string, items: CoordinatesPatch[]) =>
      json<unknown>(`/v1/projects/${seg(ref)}/locations`, send('PUT', items)),
    /** Upserts whole places by name (coordinates, zone, notes); the example's shoot day uses it. */
    putLocations: (ref: string, items: Record<string, unknown>[]) =>
      json<unknown>(`/v1/projects/${seg(ref)}/locations`, send('PUT', items)),
    /** Writes of one site (E10, E11): create, patch by id, delete with the automatic snapshot, link. */
    createLocation: (ref: string, body: SiteWrite) =>
      json<SiteLocation>(`/v1/projects/${seg(ref)}/locations`, send('POST', body)),
    updateLocation: (
      ref: string,
      key: string,
      patch: Partial<SiteWrite> & { expected_updated_at?: string },
    ) => json<SiteLocation>(`/v1/projects/${seg(ref)}/locations/${seg(key)}`, leaving(patch)),
    deleteLocation: (ref: string, key: string) =>
      json<{ deleted: string[]; missing: string[]; snapshot_id: string | null }>(
        `/v1/projects/${seg(ref)}/locations/${seg(key)}`,
        send('DELETE'),
      ),
    /** «My sites»: the person's own places. */
    places: () => json<Place[]>('/v1/places'),
    createPlace: (body: Partial<PlaceWrite>) => json<Place>('/v1/places', send('POST', body)),
    updatePlace: (id: string, patch: Partial<PlaceWrite> & { expected_updated_at?: string }) =>
      json<Place>(`/v1/places/${seg(id)}`, leaving(patch)),
    deletePlace: (id: string) => json<void>(`/v1/places/${seg(id)}`, send('DELETE')),
    /** Puts one site on some shots, all or nothing; answers what each had, for «Undo». */
    putShotsPlace: (ref: string, body: ShotsPlaceBody) =>
      json<ShotsPlaced>(`/v1/projects/${seg(ref)}/shots/place`, send('PUT', body)),
    /** Exactly these sites for these shots; a 409 `stale` if they are not as `expected`. */
    setShotLocations: (ref: string, body: ShotsUndo) =>
      json<ShotsUndone>(`/v1/projects/${seg(ref)}/shots/locations`, send('PUT', body)),
    linkShot: (ref: string, key: string, code: string, role: 'primary' | 'alternative') =>
      json<SiteLocation>(
        `/v1/projects/${seg(ref)}/locations/${seg(key)}/shots/${seg(code)}`,
        send('PUT', { role }),
      ),
    unlinkShot: (ref: string, key: string, code: string) =>
      json<ShotUnlinked>(
        `/v1/projects/${seg(ref)}/locations/${seg(key)}/shots/${seg(code)}`,
        send('DELETE'),
      ),
    weather: (ref: string, opts: { date?: string; next?: boolean } = {}) => {
      const params = new URLSearchParams();
      if (opts.date) params.set('date', opts.date);
      if (opts.next) params.set('next', 'true');
      const query = params.toString();
      return json<ProjectWeather>(`/v1/projects/${seg(ref)}/weather${query ? `?${query}` : ''}`);
    },
    scouting: (ref: string) => json<ScoutingPhoto[]>(`/v1/projects/${seg(ref)}/scouting`),
    locationScouting: (id: string) => json<ScoutingPhoto[]>(`/v1/locations/${seg(id)}/scouting`),
    /** Several photos in one multipart request; `at` is where a canvas drop fell (flow coordinates). */
    uploadScouting: (ref: string, files: File[], at?: { x: number; y: number }) => {
      const body = new FormData();
      for (const file of files) body.append('files', file, file.name);
      if (at) {
        body.append('x', String(at.x));
        body.append('y', String(at.y));
      }
      return json<{ items: ScoutingUploadItem[] }>(`/v1/projects/${seg(ref)}/scouting`, {
        method: 'POST',
        body,
      });
    },
    patchScoutingPhoto: (
      ref: string,
      id: string,
      patch: { location_id?: string; clear_location?: boolean; timezone?: string },
    ) => json<ScoutingPhoto>(`/v1/projects/${seg(ref)}/scouting/${seg(id)}`, send('PATCH', patch)),
    acceptProposal: (ref: string, id: string) =>
      json<unknown>(`/v1/projects/${seg(ref)}/proposals/${seg(id)}/accept`, send('POST', {})),
    discardProposal: (ref: string, id: string) =>
      json<unknown>(`/v1/projects/${seg(ref)}/proposals/${seg(id)}/discard`, send('POST')),
    dayPlan: (ref: string, date?: string) =>
      json<DayPlan>(`/v1/projects/${seg(ref)}/day-plan${date ? `?date=${seg(date)}` : ''}`),
    importGuideProgress: (ref: string, body: unknown) =>
      json<ProgressResult>(`/v1/projects/${seg(ref)}/guide-progress`, send('POST', body)),
    brief: (ref: string) => json<Brief>(`/v1/projects/${seg(ref)}/brief`),
    patchBrief: (ref: string, patch: BriefPatch) =>
      json<Brief>(`/v1/projects/${seg(ref)}/brief`, send('PATCH', patch)),
    briefEstimate: (ref: string, chars: number) =>
      json<OrganizeEstimate>(`/v1/projects/${seg(ref)}/brief/organize/estimate?chars=${chars}`),
    organizeBrief: (ref: string, text: string, locale: string) =>
      json<OrganizeResult>(
        `/v1/projects/${seg(ref)}/brief/organize`,
        send('POST', { text, locale }),
      ),
    /** What each frame style preset adds to the prompt (E101), from the server. */
    frameStyles: () =>
      json<{ presets: { key: FrameStylePreset; prompt: string }[] }>('/v1/frame-styles'),
    /** «Mejorar con IA» of a custom frame style (E101b): its price first, then the proposal. */
    frameStyleEstimate: (ref: string, chars: number) =>
      json<StyleEstimate>(`/v1/projects/${seg(ref)}/frame-style/improve/estimate?chars=${chars}`),
    improveFrameStyle: (ref: string, text: string, locale: string) =>
      json<StyleProposal>(
        `/v1/projects/${seg(ref)}/frame-style/improve`,
        send('POST', { text, locale }),
      ),
    briefStructurePrompt: (ref: string, locale: string) =>
      json<{ text: string; truncated: boolean }>(
        `/v1/projects/${seg(ref)}/brief/structure-prompt?locale=${seg(locale)}`,
      ),
    /** Settings, Assistant: the state of the traces and the thumbs of the last days. */
    assistantQuality: () => json<unknown>('/v1/assistant/quality'),
    members: () => json<Member[]>('/v1/members'),
    // ── Deleting your own account (docs/account-deletion.md) ──
    accountDeletion: () => json<DeletionPreview>('/v1/me/deletion'),
    deleteAccount: (confirmEmail: string) =>
      json<void>('/v1/me', send('DELETE', { confirm_email: confirmEmail })),
    invite: (invitation: {
      email: string;
      role: Role;
      team_id?: string;
      project_id?: string;
      project_role?: Role;
    }) => json<Invitation>('/v1/invitations', send('POST', invitation)),
    invitations: () => json<Invitation[]>('/v1/invitations'),
    revokeInvitation: (id: string) =>
      json<void>(`/v1/invitations/${seg(id)}`, { method: 'DELETE' }),
    acceptInvitation: (token: string) =>
      json<unknown>('/v1/invitations/accept', send('POST', { token })),
    setMemberRole: (memberId: string, role: Role) =>
      json<Member>(`/v1/members/${seg(memberId)}`, send('PATCH', { role })),
    teams: () => json<Team[]>('/v1/teams'),
    createTeam: (name: string) => json<Team>('/v1/teams', send('POST', { name })),
    renameTeam: (id: string, name: string) =>
      json<Team>(`/v1/teams/${seg(id)}`, send('PATCH', { name })),
    deleteTeam: (id: string) => json<void>(`/v1/teams/${seg(id)}`, { method: 'DELETE' }),
    addTeamMember: (teamId: string, memberId: string) =>
      json<Team>(`/v1/teams/${seg(teamId)}/members/${seg(memberId)}`, { method: 'PUT' }),
    removeTeamMember: (teamId: string, memberId: string) =>
      json<Team>(`/v1/teams/${seg(teamId)}/members/${seg(memberId)}`, { method: 'DELETE' }),
    // ── Comments, notifications and activity (ADR-038 v2) ──
    threads: (ref: string, query: Record<string, string> = {}) =>
      json<ThreadOut[]>(`/v1/projects/${seg(ref)}/comments${qs(query)}`),
    threadCounts: (ref: string) => json<ThreadCounts>(`/v1/projects/${seg(ref)}/comments/counts`),
    getThread: (ref: string, id: string) =>
      json<ThreadOut>(`/v1/projects/${seg(ref)}/comments/${seg(id)}`),
    createThread: (
      ref: string,
      body: {
        anchor_kind: AnchorKind;
        body: string;
        target_ref?: string;
        field?: string;
        canvas_x?: number;
        canvas_y?: number;
      },
    ) => json<ThreadOut>(`/v1/projects/${seg(ref)}/comments`, send('POST', body)),
    replyToThread: (ref: string, id: string, body: string) =>
      json<ThreadOut>(
        `/v1/projects/${seg(ref)}/comments/${seg(id)}/replies`,
        send('POST', { body }),
      ),
    resolveThread: (ref: string, id: string) =>
      json<ThreadOut>(`/v1/projects/${seg(ref)}/comments/${seg(id)}/resolve`, send('POST')),
    reopenThread: (ref: string, id: string) =>
      json<ThreadOut>(`/v1/projects/${seg(ref)}/comments/${seg(id)}/reopen`, send('POST')),
    editComment: (ref: string, id: string, body: string) =>
      json<ThreadOut>(
        `/v1/projects/${seg(ref)}/comment-messages/${seg(id)}`,
        send('PATCH', { body }),
      ),
    deleteComment: (ref: string, id: string) =>
      json<ThreadOut>(`/v1/projects/${seg(ref)}/comment-messages/${seg(id)}`, send('DELETE')),
    projectChanges: (ref: string, since: string) =>
      json<ProjectChanges>(`/v1/projects/${seg(ref)}/changes${qs({ since })}`),
    activity: (ref: string, query: Record<string, string> = {}) =>
      json<ActivityPage>(`/v1/projects/${seg(ref)}/activity${qs(query)}`),
    notifications: (query: Record<string, string> = {}) =>
      json<NotificationList>(`/v1/notifications${qs(query)}`),
    unreadCount: () => json<{ unread: number }>('/v1/notifications/unread-count'),
    markNotificationsRead: (ids: string[]) =>
      json<{ marked: number }>('/v1/notifications/read', send('POST', { ids })),
    markAllNotificationsRead: () =>
      json<{ marked: number }>('/v1/notifications/read-all', send('POST')),
    notificationPrefs: () => json<NotificationPref[]>('/v1/notifications/prefs'),
    supportDesk: () => json<SupportDesk>('/v1/support'),
    supportTickets: () => json<SupportTicket[]>('/v1/support/tickets'),
    openSupportTicket: (data: {
      kind: SupportKind;
      subject: string;
      body: string;
      path: string | null;
      locale: 'es' | 'en';
    }) => json<SupportTicket>('/v1/support/tickets', send('POST', data)),
    /** Opening a thread marks staff's answers as read. */
    supportThread: (id: string) => json<SupportThread>(`/v1/support/tickets/${seg(id)}`),
    replySupport: (id: string, body: string) =>
      json<SupportMessage>(`/v1/support/tickets/${seg(id)}/messages`, send('POST', { body })),
    setNotificationPref: (kind: string, patch: { in_app?: boolean; email?: boolean }) =>
      json<NotificationPref>(`/v1/notifications/prefs/${seg(kind)}`, send('PUT', patch)),
    approveRequest: (id: string) =>
      json<{ id: string; status: string; project_slug: string | null }>(
        `/v1/notifications/${seg(id)}/approve`,
        send('POST'),
      ),
    rejectRequest: (id: string) =>
      json<{ id: string; status: string }>(`/v1/notifications/${seg(id)}/reject`, send('POST')),
    requestApproval: (ref: string, id: string) =>
      json<{ id: string | null; status: string; already: boolean }>(
        `/v1/projects/${seg(ref)}/generations/${seg(id)}/request-approval`,
        send('POST'),
      ),
    projectAccess: (ref: string) => json<ProjectAccess>(`/v1/projects/${seg(ref)}/members`),
    addProjectAccess: (ref: string, body: { role: Role; member_id?: string; team_id?: string }) =>
      json<{ id: string; role: Role }>(`/v1/projects/${seg(ref)}/members`, send('POST', body)),
    setProjectAccessRole: (ref: string, entryId: string, role: Role) =>
      json<{ id: string; role: Role }>(
        `/v1/projects/${seg(ref)}/members/${seg(entryId)}`,
        send('PATCH', { role }),
      ),
    removeProjectAccess: (ref: string, entryId: string) =>
      json<void>(`/v1/projects/${seg(ref)}/members/${seg(entryId)}`, { method: 'DELETE' }),
    putSpendPolicy: (body: SpendPolicy) =>
      json<unknown>('/v1/settings/spend-policy', send('PUT', body)),
    spendSummary: (month?: string) =>
      json<SpendSummary>(`/v1/spend/summary${month ? `?month=${seg(month)}` : ''}`),
    spendGenerations: (month?: string) =>
      json<SpendRow[]>(`/v1/spend/generations${month ? `?month=${seg(month)}` : ''}`),
    setMonthlyCap: (cap: number | null) =>
      json<{ monthly_cap_usd: number | null }>(
        '/v1/settings/monthly-cap',
        send('PUT', { monthly_cap_usd: cap }),
      ),
    settings: () => json<WorkspaceSettings>('/v1/settings'),
    putSettings: (section: SettingsSection, body: unknown) =>
      json<unknown>(`/v1/settings/${section}`, send('PUT', body)),
    /** Without `lists`, every list of the template. */
    applyChecklistTemplate: (ref: string, lists?: string[]) =>
      json<{ added: Record<string, number> }>(
        `/v1/projects/${seg(ref)}/checklists/apply-template`,
        send('POST', lists ? { lists } : {}),
      ),
    checklists: (ref: string) => json<ChecklistRow[]>(`/v1/projects/${seg(ref)}/checklists`),
    addChecklist: (ref: string, list: string, texts: string[]) =>
      json<{ count: number; items: ChecklistRow[] }>(
        `/v1/projects/${seg(ref)}/checklists`,
        send('POST', { list, texts }),
      ),
    updateChecklist: (ref: string, id: string, patch: { done?: boolean; text?: string }) =>
      json<unknown>(`/v1/projects/${seg(ref)}/checklists/${seg(id)}`, leaving(patch)),
    orderChecklist: (ref: string, list: string, ids: string[]) =>
      json<unknown>(`/v1/projects/${seg(ref)}/checklists/order`, send('PUT', { list, ids })),
    deleteChecklist: (ref: string, id: string) =>
      json<unknown>(`/v1/projects/${seg(ref)}/checklists/${seg(id)}`, send('DELETE')),
    createPermit: (ref: string, body: PermitPatch & { entity: string }) =>
      json<PermitRow>(`/v1/projects/${seg(ref)}/permits`, {
        ...send('POST', body),
        keepalive: true,
      }),
    updatePermit: (ref: string, id: string, patch: PermitPatch) =>
      json<PermitRow>(`/v1/projects/${seg(ref)}/permits/${seg(id)}`, leaving(patch)),
    updatePermits: (ref: string, items: PermitItem[]) =>
      json<unknown>(`/v1/projects/${seg(ref)}/permits`, send('PATCH', { items })),
    people: (ref: string) => json<ProjectPerson[]>(`/v1/projects/${seg(ref)}/people`),
    addPeople: (ref: string, people: (PersonPatch & { name: string })[]) =>
      json<ProjectPerson[]>(`/v1/projects/${seg(ref)}/people`, {
        ...send('POST', people),
        keepalive: true,
      }),
    updatePerson: (ref: string, id: string, patch: PersonPatch) =>
      json<ProjectPerson>(`/v1/projects/${seg(ref)}/people/${seg(id)}`, leaving(patch)),
    updatePeople: (ref: string, items: ReleaseItem[]) =>
      json<unknown>(`/v1/projects/${seg(ref)}/people`, send('PATCH', { items })),
    integrations: () => json<IntegrationInfo[]>('/v1/integrations'),
    setIntegrationEnabled: (id: string, enabled: boolean) =>
      json<IntegrationInfo>(`/v1/integrations/${seg(id)}/state`, send('PUT', { enabled })),
    /** `acceptedTermsVersion` is the BYOK notice the owner ticked (lib/byok.ts); the API refuses without it. */
    setIntegrationCredential: (id: string, secret: string, acceptedTermsVersion: string) =>
      json<IntegrationInfo>(
        `/v1/integrations/${seg(id)}/credential`,
        send('PUT', { secret, accepted_terms_version: acceptedTermsVersion }),
      ),
    removeIntegrationCredential: (id: string) =>
      json<IntegrationInfo>(`/v1/integrations/${seg(id)}/credential`, send('DELETE')),
    /** «Probar conexión»: with `secret`, the pasted key is checked first and stored only when the
     *  provider accepts it; without it, the stored key (or the instance) is tested and kept. */
    testIntegration: (id: string, secret?: string, acceptedTermsVersion?: string) =>
      json<{
        result: IntegrationTestResult;
        status: number | null;
        saved: boolean;
        integration: IntegrationInfo;
      }>(
        `/v1/integrations/${seg(id)}/test`,
        send(
          'POST',
          secret === undefined ? {} : { secret, accepted_terms_version: acceptedTermsVersion },
        ),
      ),
    providerKeys: () => json<ProviderKeyInfo[]>('/v1/settings/provider-keys'),
    setProviderKey: (provider: string, apiKey: string, acceptedTermsVersion: string) =>
      json<ProviderKeyInfo>(
        `/v1/settings/provider-keys/${seg(provider)}`,
        send('PUT', { api_key: apiKey, accepted_terms_version: acceptedTermsVersion }),
      ),
    /** E20b: one free read-only call with the stored key; nothing is generated or billed. */
    testProviderKey: (provider: string) =>
      json<{
        provider: string;
        result:
          | 'ok'
          | 'invalid'
          | 'unreachable'
          | 'network_off'
          | 'vertex_permission'
          | 'vertex_quota'
          | 'vertex_model_unavailable';
        status: number | null;
      }>(`/v1/settings/provider-keys/${seg(provider)}/test`, send('POST', {})),
    removeProviderKey: (provider: string) =>
      json<void>(`/v1/settings/provider-keys/${seg(provider)}`, send('DELETE')),
    mcpTokens: () => json<McpTokenInfo[]>('/v1/settings/mcp-tokens'),
    createMcpToken: (name: string) =>
      json<McpTokenCreated>('/v1/settings/mcp-tokens', send('POST', { name })),
    revokeMcpToken: (id: string) =>
      json<void>(`/v1/settings/mcp-tokens/${seg(id)}`, send('DELETE')),
    spaceKeys: () => json<SpaceKeyInfo[]>('/v1/settings/space-keys'),
    createSpaceKey: (name: string, monthly_quota: number) =>
      json<SpaceKeyCreated>('/v1/settings/space-keys', send('POST', { name, monthly_quota })),
    revokeSpaceKey: (id: string) =>
      json<void>(`/v1/settings/space-keys/${seg(id)}`, send('DELETE')),
    frames: (ref: string, code: string) =>
      json<FrameVersion[]>(`/v1/projects/${seg(ref)}/shots/${seg(code)}/frames`),
    /** Multipart upload; the browser sets the boundary, so no content-type here. */
    uploadAsset: (ref: string, file: File, kind = 'frame') => {
      const body = new FormData();
      body.set('file', file);
      body.set('kind', kind);
      return json<{ id: string; kind: string; mime: string; bytes: number; sha256?: string }>(
        `/v1/projects/${seg(ref)}/assets`,
        { method: 'POST', body },
      );
    },
    addFrame: (ref: string, code: string, assetId: string, activate?: boolean) =>
      json<FrameVersion>(
        `/v1/projects/${seg(ref)}/shots/${seg(code)}/frames`,
        send(
          'POST',
          activate === undefined ? { asset_id: assetId } : { asset_id: assetId, activate },
        ),
      ),
    activateFrame: (ref: string, code: string, version: number) =>
      json<FrameVersion>(
        `/v1/projects/${seg(ref)}/shots/${seg(code)}/frames/${version}/activate`,
        send('POST'),
      ),
    /** Estimates and records only: nothing is sent to a provider, nothing is spent. */
    budgetGeneration: (
      ref: string,
      body: {
        kind: string;
        provider: string;
        target: Record<string, unknown>;
        params: Record<string, unknown>;
      },
    ) => json<BudgetedGeneration>(`/v1/projects/${seg(ref)}/generations`, send('POST', body)),
    approveGeneration: (ref: string, id: string) =>
      json<unknown>(`/v1/projects/${seg(ref)}/generations/${seg(id)}/approve`, send('POST')),
    discardGeneration: (ref: string, id: string) =>
      json<unknown>(`/v1/projects/${seg(ref)}/generations/${seg(id)}/discard`, send('POST')),
    runGeneration: (ref: string, id: string) =>
      json<RunResponse>(`/v1/projects/${seg(ref)}/generations/${seg(id)}/run`, send('POST')),
    /** E24 · One budget for N shots (estimates only): nothing is sent, nothing is spent. */
    budgetBatch: (
      ref: string,
      body: {
        shots: string[];
        reference_asset_ids: string[];
        provider?: string;
        aspect_ratio?: string;
      },
    ) => json<BatchOut>(`/v1/projects/${seg(ref)}/generations/batch`, send('POST', body)),
    batch: (ref: string, id: string) =>
      json<BatchOut>(`/v1/projects/${seg(ref)}/generations/batch/${seg(id)}`),
    /** The one explicit yes for the batch, or for its first image only (the test). */
    approveBatch: (ref: string, id: string, firstOnly = false) =>
      json<BatchOut>(
        `/v1/projects/${seg(ref)}/generations/batch/${seg(id)}/approve`,
        send('POST', { first_only: firstOnly }),
      ),
    /** Queues what is approved (202); refused unless the instance allows the network. */
    runBatch: (ref: string, id: string) =>
      json<BatchQueuedOut>(
        `/v1/projects/${seg(ref)}/generations/batch/${seg(id)}/run`,
        send('POST'),
      ),
    discardBatch: (ref: string, id: string) =>
      json<BatchOut>(`/v1/projects/${seg(ref)}/generations/batch/${seg(id)}/discard`, send('POST')),
    /** E18 · The one explicit yes for the budgeted ones among `ids` (one project). */
    approveSet: (ref: string, ids: string[]) =>
      json<SetOut>(`/v1/projects/${seg(ref)}/generations/approve`, send('POST', { ids })),
    /** Queues the approved ones among `ids` for the worker (202); poll the rows for progress. */
    runSet: (ref: string, ids: string[]) =>
      json<SetQueuedOut>(`/v1/projects/${seg(ref)}/generations/run`, send('POST', { ids })),
    /** «Reintentar»: the yes again for the failed ones among `ids` (cap as an approval), queued. */
    retrySet: (ref: string, ids: string[]) =>
      json<SetQueuedOut>(`/v1/projects/${seg(ref)}/generations/retry`, send('POST', { ids })),
    discardSet: (ref: string, ids: string[]) =>
      json<SetOut>(`/v1/projects/${seg(ref)}/generations/discard`, send('POST', { ids })),
    // ── Gear catalogue (ADR-031) ────────────────────────────────────────────
    gearItems: (filter: { category?: string; status?: string; q?: string } = {}) => {
      const params = new URLSearchParams();
      for (const [key, value] of Object.entries(filter)) if (value) params.set(key, value);
      const query = params.toString();
      return json<GearItem[]>(`/v1/gear${query ? `?${query}` : ''}`);
    },
    gearItem: (id: string) => json<GearItemDetail>(`/v1/gear/${seg(id)}`),
    createGear: (body: GearItemBody) => json<GearItem>('/v1/gear', send('POST', body)),
    createGearFromCatalog: (body: {
      catalog_key: string;
      name?: string | null;
      serial_number?: string | null;
      purchased_on?: string | null;
      quantity?: number;
    }) => json<GearItem[]>('/v1/gear/from-catalog', send('POST', body)),
    patchGear: (id: string, patch: GearItemPatchBody) =>
      json<GearItem>(`/v1/gear/${seg(id)}`, send('PATCH', patch)),
    deleteGear: (id: string) => json<void>(`/v1/gear/${seg(id)}`, send('DELETE')),
    gearCatalog: (q = '', category?: string) => {
      const params = new URLSearchParams();
      if (q) params.set('q', q);
      if (category) params.set('category', category);
      const query = params.toString();
      return json<CatalogModel[]>(`/v1/gear/catalog${query ? `?${query}` : ''}`);
    },
    previewGearImport: (text: string) =>
      json<ImportLine[]>('/v1/gear/import/preview', send('POST', { text })),
    /** The API refuses unknown fields, so `matched` never travels back. */
    importGear: (lines: Omit<ImportLine, 'matched'>[]) =>
      json<GearItem[]>('/v1/gear/import', send('POST', { lines })),
    gearAlerts: (date?: string) =>
      json<GearAlert[]>(`/v1/gear/alerts${date ? `?date=${seg(date)}` : ''}`),
    narrators: () => json<Narrator[]>('/v1/narrators'),
    createNarrator: (body: NarratorBody) => json<Narrator>('/v1/narrators', send('POST', body)),
    /** Only the fields sent change; `archived` archives (true) or brings it back (false). */
    patchNarrator: (id: string, patch: Partial<NarratorBody> & { archived?: boolean }) =>
      json<Narrator>(`/v1/narrators/${seg(id)}`, send('PATCH', patch)),
    gearKits: () => json<GearKit[]>('/v1/gear/kits'),
    createGearKit: (body: { name: string; description?: string | null; item_ids?: string[] }) =>
      json<GearKit>('/v1/gear/kits', send('POST', body)),
    patchGearKit: (
      id: string,
      patch: { name?: string; description?: string | null; item_ids?: string[] },
    ) => json<GearKit>(`/v1/gear/kits/${seg(id)}`, send('PATCH', patch)),
    deleteGearKit: (id: string) => json<void>(`/v1/gear/kits/${seg(id)}`, send('DELETE')),
    gearDocuments: () => json<GearDocument[]>('/v1/gear/documents'),
    createGearDocument: (body: GearDocumentBody) =>
      json<GearDocument>('/v1/gear/documents', send('POST', body)),
    /** A full body: the API validates `kind` on every update. */
    updateGearDocument: (id: string, body: GearDocumentBody) =>
      json<GearDocument>(`/v1/gear/documents/${seg(id)}`, send('PATCH', body)),
    deleteGearDocument: (id: string) => json<void>(`/v1/gear/documents/${seg(id)}`, send('DELETE')),
    addGearMaintenance: (
      id: string,
      body: {
        kind: MaintenanceKind;
        done_on: string;
        firmware_version?: string | null;
        next_due_on?: string | null;
        note?: string | null;
      },
    ) => json<GearMaintenance>(`/v1/gear/${seg(id)}/maintenance`, send('POST', body)),
    /** Image only; the API stores it as a workspace-level asset and links it to the piece. */
    // ── AI spec sheets (ADR-031 §6 bis) ─────────────────────────────────────
    enrichAvailability: (category?: string) =>
      json<EnrichAvailability>(
        `/v1/gear/enrich/availability${category ? `?category=${seg(category)}` : ''}`,
      ),
    enrichGear: (body: EnrichRequest) =>
      json<EnrichResponse>('/v1/gear/enrich', send('POST', body)),
    approveEnrichment: (id: string) =>
      json<unknown>(`/v1/gear/enrich/${seg(id)}/approve`, send('POST')),
    discardEnrichment: (id: string) =>
      json<unknown>(`/v1/gear/enrich/${seg(id)}/discard`, send('POST')),
    enrichStatus: (id: string) => json<EnrichStatusBody>(`/v1/gear/enrich/${seg(id)}`),
    gearModels: (status?: string) =>
      json<GearModelSheet[]>(`/v1/gear/models${status ? `?status=${seg(status)}` : ''}`),
    gearModel: (id: string) => json<GearModelSheet>(`/v1/gear/models/${seg(id)}`),
    reviewGearModel: (id: string, body: ModelReviewBody) =>
      json<GearModelSheet>(`/v1/gear/models/${seg(id)}/review`, send('POST', body)),
    rejectGearModel: (id: string) =>
      json<GearModelSheet>(`/v1/gear/models/${seg(id)}/reject`, send('POST')),
    uploadGearPhoto: (id: string, file: File) => {
      const body = new FormData();
      body.set('file', file);
      return json<GearItem>(`/v1/gear/${seg(id)}/photo`, { method: 'POST', body });
    },
    gearPhotoFromUrl: (id: string, url: string) =>
      json<GearPhotoJob>(`/v1/gear/${seg(id)}/photo/from-url`, send('POST', { url })),
    gearPhotoJob: (id: string, jobId: string) =>
      json<GearPhotoJob>(`/v1/gear/${seg(id)}/photo/jobs/${seg(jobId)}`),
    removeGearPhoto: (id: string) => json<GearItem>(`/v1/gear/${seg(id)}/photo`, send('DELETE')),
    /** Adds pieces to some shots, all or nothing; `added` is what «Undo» takes off again. */
    addShotsGear: (ref: string, body: { codes: string[]; item_ids: string[] }) =>
      json<{ added: ShotGearLinks[] }>(`/v1/projects/${seg(ref)}/shots/gear`, send('PUT', body)),
    removeShotsGear: (ref: string, items: ShotGearLinks[]) =>
      json<{ removed: ShotGearLinks[] }>(
        `/v1/projects/${seg(ref)}/shots/gear`,
        send('DELETE', { items }),
      ),
    shotGear: (ref: string, code: string) =>
      json<GearItem[]>(`/v1/projects/${seg(ref)}/shots/${seg(code)}/gear`),
    setShotGear: (ref: string, code: string, itemIds: string[]) =>
      json<GearItem[]>(
        `/v1/projects/${seg(ref)}/shots/${seg(code)}/gear`,
        send('PUT', { item_ids: itemIds }),
      ),
    addKitToShot: (ref: string, code: string, kitId: string) =>
      json<GearItem[]>(
        `/v1/projects/${seg(ref)}/shots/${seg(code)}/gear/kit`,
        send('POST', { kit_id: kitId }),
      ),
    droneCheck: (ref: string, code: string, date?: string) =>
      json<DroneCheck>(
        `/v1/projects/${seg(ref)}/shots/${seg(code)}/drone-check${date ? `?date=${seg(date)}` : ''}`,
      ),
    gearChecklist: (ref: string, date?: string) =>
      json<GearChecklist>(
        `/v1/projects/${seg(ref)}/gear/checklist${date ? `?date=${seg(date)}` : ''}`,
      ),
  };
}

export type Api = ReturnType<typeof createApi>;

/**
 * URL of an asset (frame) through the same-origin proxy, for `<img src>`. With `w` the API serves
 * the narrowest rendition at least that wide (renditions: 320, 640, 1280, 1920); pick about 2x
 * the displayed CSS width. Without it, the widest one.
 */
export function assetUrl(id: string, w?: number): string {
  const base = `/api/v1/assets/${encodeURIComponent(id)}`;
  return w === undefined ? base : `${base}?w=${w}`;
}

/**
 * URL of an audio asset for decoding in the browser. `listening` asks for the normalised Opus
 * rendition the app makes of every audio original; the API serves the original when none exists.
 */
export function audioUrl(id: string, listening = true): string {
  const base = assetUrl(id);
  return listening ? `${base}?listen=opus` : base;
}

/** Browser-side client: same-origin proxy, session cookie travels by itself. */
export function browserApi(): Api {
  return createApi({ base: '/api' });
}
