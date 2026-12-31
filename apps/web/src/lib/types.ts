// SPDX-License-Identifier: AGPL-3.0-or-later
// Types of the API contract (document format "lightwake/1"). Enumerations follow docs/glossary.md.
import type { RunState } from './spendRun.ts';

export type ProjectKind = 'video' | 'photo';
export type Privacy = 'public' | 'private';
export type RealityStatus = 'safe' | 'permit' | 'to_check' | 'changed';
export type ShootStatus = 'pending' | 'shot' | 'discarded';
export type Role = 'owner' | 'editor' | 'viewer' | 'client';
export type ThemePref = 'dark' | 'light' | 'system';

export interface Me {
  user_id: string;
  /** The person's `members` row id (comments and notifications belong to it); null without one. */
  member_id?: string | null;
  email: string;
  name: string;
  role: Role;
  workspace: { id: string; name: string };
  /** An operator suspended the workspace (ADR-054): only the workspace list and switch work. */
  workspace_suspended?: boolean;
  language: string | null;
  theme: ThemePref | null;
  /** Whether the instance can send email (SMTP configured); the «Por correo» switches need it. */
  email_enabled?: boolean;
  /** Which edition runs: `community`, `enterprise` or `cloud` (the plan tab is Cloud only). */
  edition?: string;
  /** Whether this person may create another workspace now (an owner, under the edition's cap). */
  can_create_workspace?: boolean;
}

export interface ProjectSummary {
  id: string;
  slug: string;
  title: string;
  subtitle: string | null;
  kind: ProjectKind;
  privacy: Privacy;
  status: string;
  /** When it was archived; null on an active one, or one archived before this was kept. */
  archived_at?: string | null;
  current_stage: string;
  angle: string | null;
  /** Shots of the project and the end of the last one (else the target), set in the list for the card. */
  shot_count?: number | null;
  duration_s?: number | null;
  /** The cover image the API serves; `null` while the project has none. */
  cover?: ProjectCover | null;
}

/** A project's cover: its asset and the served URLs (`w320`, `w640` pick a rendition). */
export interface ProjectCover {
  asset_id: string;
  url: string;
  w320: string;
  w640: string;
}

export interface NewProject {
  title: string;
  subtitle?: string;
  kind: ProjectKind;
  privacy: Privacy;
  /** First day of the shoot (ISO date), when the project is born with one. */
  shoot_from?: string;
  /** A free note on the project. */
  note?: string;
}

export interface Part {
  order: number;
  name: string;
  subtitle: string | null;
  start_s: number | null;
}

export interface FrameRef {
  version: number;
  asset: string;
  mime: string;
}

export interface Reality {
  status: RealityStatus;
  note: string | null;
  checked_on: string | null;
}

export type Orientation = 'landscape' | 'portrait' | 'square';
export type DeliveryTarget = 'web' | 'print' | 'instagram_feed' | 'instagram_story' | 'other';

export interface Shot {
  code: string;
  /** The revision this sheet read: sent back as `expected_updated_at` (ADR-038 §3). */
  updated_at?: string;
  start_s: number | null;
  end_s: number | null;
  group: string | null;
  what: string | null;
  text: string | null;
  spoken: boolean;
  voice_block: string | null;
  site: string | null;
  camera: string | null;
  height: string | null;
  light: string | null;
  sound: string | null;
  when: string | null;
  reality: Reality;
  why: string | null;
  frame_prompt: string | null;
  shoot_status: ShootStatus;
  essential: boolean;
  /** Still a template example (ADR-043); it only goes false, when the person changes the shot. */
  is_example?: boolean;
  shot_size: string | null;
  movement: string | null;
  rig: string | null;
  /** Photo projects only (ADR-007): null on video projects. */
  orientation: Orientation | null;
  takes_target: number | null;
  delivery_target: DeliveryTarget | null;
  /** Size or aspect of the delivery, free text. */
  delivery: string | null;
  locations: string[];
  permits: string[];
  frame: FrameRef | null;
  /** The shot's own shoot window: its days do not move with the project's. */
  window?: { dates?: string[]; light?: string[] } | null;
}

export type ShotPatch = Partial<Omit<Shot, 'reality' | 'frame' | 'updated_at' | 'window'>> & {
  code: string;
  /** Written whole: status, note and the day it was checked. */
  reality?: Reality;
  /** The shot's shoot window: `dates` (ISO days) and the `light` it asks for (day plan). */
  window?: { dates?: string[]; light?: string[] };
  /** The `updated_at` the sheet read: a newer row answers 409 `stale`. */
  expected_updated_at?: string;
};

export interface VoiceBlock {
  /** The revision read; a guarded write sends it back as `expected_updated_at`. */
  updated_at?: string;
  code: string;
  text: string;
  author: string | null;
  note: string | null;
  lead_s: number | null;
  duck_db: number | null;
}

export interface Location {
  name: string;
  map_query: string | null;
  lat: number | null;
  lon: number | null;
  timezone: string | null;
  public: boolean;
  notes: string | null;
}

export type PermitStatus = 'not_requested' | 'requested' | 'granted' | 'denied' | 'not_needed';
export type PermitKind = 'place' | 'drone' | 'image_rights' | 'other';

export interface Permit {
  id: string;
  /** The revision read: sent back as `expected_updated_at`. */
  updated_at: string;
  entity: string;
  scope: string | null;
  kind: string | null;
  contact: string | null;
  status: string;
  /** The day it was asked for, and the day it covers (ISO), when said. */
  requested_on?: string | null;
  on_date?: string | null;
  notes: string | null;
}

export interface PermitPatch {
  entity?: string;
  scope?: string;
  kind?: PermitKind;
  contact?: string | null;
  status?: PermitStatus;
  requested_on?: string | null;
  on_date?: string | null;
  notes?: string | null;
  /** Replaces which shots need it. */
  shots?: string[];
  expected_updated_at?: string;
}

export type PersonRole = 'character' | 'contact' | 'guide' | 'crew' | 'client';
/** The same five values as a permit's status; «signed» is the label of `granted`. */
export type ImageRelease = PermitStatus;

export interface ProjectPerson {
  id: string;
  updated_at?: string;
  name: string;
  role: PersonRole;
  planned: boolean;
  contact: string | null;
  notes: string | null;
  image_release: ImageRelease;
  /** Shared by the whole workspace: listed, but edited elsewhere. */
  workspace_level: boolean;
  shots: string[];
}

export interface PersonPatch {
  name?: string;
  role?: PersonRole;
  contact?: string | null;
  notes?: string | null;
  image_release?: ImageRelease;
  planned?: boolean;
  shots?: string[];
  expected_updated_at?: string;
}

export interface ChecklistRow {
  id: string;
  list: string;
  text: string;
  order: number;
  done: boolean;
}

export interface ProjectDocument {
  id: string;
  /** The revision read: sent back as `expected_updated_at`. */
  updated_at: string;
  kind: string;
  title: string;
  body_md: string;
  order: number;
}

export interface ChecklistItem {
  list: string;
  text: string;
}

export interface ProjectMeta {
  id: string;
  slug: string;
  title: string;
  subtitle: string | null;
  kind: ProjectKind;
  privacy: Privacy;
  status: string;
  current_stage: string;
  angle: string | null;
  language?: string | null;
  target_duration_s?: number | null;
  cover_asset_id?: string | null;
  /** The custom frame style's text (used when the preset is `custom`). */
  frame_style?: string;
  /** How the frames look (E101): a preset key or `custom`. */
  frame_style_preset?: string;
  /** What the style adds to every frame prompt, resolved by the server. */
  frame_style_prompt?: string;
  [extra: string]: unknown;
}

export interface ProjectDoc {
  format?: string;
  project: ProjectMeta;
  parts: Part[];
  shots: Shot[];
  voice_blocks: VoiceBlock[];
  locations: Location[];
  permits: Permit[];
  documents: ProjectDocument[];
  sound_cues?: unknown[];
  mix_spans?: unknown[];
  markers?: unknown[];
  checklists: ChecklistItem[];
}

export interface Pending {
  to_check: string[];
  no_site: string[];
  no_coords: string[];
  permits_not_requested: string[];
  no_frame: string[];
}

export interface Snapshot {
  id: string;
  label: string | null;
  origin?: string | null;
  created_at: string;
}

/** What a snapshot restore could not bring back (a frame whose asset row is gone, and so on). */
export interface RestoreReport {
  restored: string;
  safety_snapshot: string;
  report: {
    skipped: Record<string, number>;
    missing_assets: string[];
    reactivated_frames: number;
  };
}

export interface SunWindow {
  kind: string;
  start: string;
  end: string;
}

export interface Sun {
  sunrise: string;
  sunset: string;
  noon: string;
  noon_elevation: number;
  windows: SunWindow[];
}

// ── Weather (forecast for the shoot) ────────────────────────────────────────

export type WeatherStatus =
  | 'ok'
  | 'offline'
  | 'unavailable'
  | 'no_coordinates'
  | 'no_forecast_yet'
  | 'past';

export type WeatherSeverity = 'info' | 'warn' | 'error';

export interface WeatherFinding {
  severity: WeatherSeverity;
  title_key: string;
  params: Record<string, number | string>;
  figure: number;
  unit: string;
  source: string;
}

export interface WeatherSummary {
  start: string;
  end: string;
  hours: number;
  partial: boolean;
  cloud_pct: number | null;
  cloud_low_pct: number | null;
  cloud_mid_pct: number | null;
  cloud_high_pct: number | null;
  precip_prob_pct: number | null;
  precip_mm: number | null;
  wind_ms: number | null;
  gust_ms: number | null;
  visibility_m: number | null;
  temp_min_c: number | null;
  temp_max_c: number | null;
  weather_code: number | null;
  /** Some of it comes from steps longer than an hour (MET Norway's 6-hour range). */
  coarse?: boolean;
}

export interface WeatherProvenance {
  source: string;
  model: string;
  fetched_at: string;
  age_h: number;
  stale: boolean;
  attribution: string;
  attribution_url: string;
}

/** Who to credit for the forecast shown (or, with none shown, the provider asked). Null when
 *  there is neither: a cache-only view with nothing stored. */
export interface WeatherCredit {
  /** Absent from an API older than the web: the card then shows `attribution` as plain text. */
  source_name?: string | null;
  attribution: string | null;
  attribution_url?: string | null;
}

export type WeatherLevel = 'ok' | 'caution' | 'warn';

export interface WeatherWindow {
  kind: string;
  start: string;
  end: string;
  summary: WeatherSummary | null;
  findings: WeatherFinding[];
  level: WeatherLevel;
}

export interface WeatherShot {
  code: string;
  basis: 'shot_window' | 'daylight';
  windows: WeatherWindow[];
}

export interface WeatherBlock extends WeatherCredit {
  location: { id: string; name: string; lat: number | null; lon: number | null; timezone: string };
  date: string;
  status: WeatherStatus;
  confidence: 'normal' | 'low' | null;
  stale: boolean | null;
  provenance: WeatherProvenance | null;
  reason?: string | null;
  day: {
    summary: WeatherSummary;
    findings: WeatherFinding[];
    level: WeatherLevel;
  } | null;
  shots: WeatherShot[];
}

/** Aerset's drone briefing of a place (ADR-047): advice with its sources, never a permission. */
export type DroneBriefingStatus =
  | 'ok'
  | 'not_enabled'
  | 'no_coordinates'
  | 'past_date'
  | 'out_of_range'
  | 'not_consulted'
  | 'key_rejected'
  | 'quota_exhausted'
  | 'rate_limited'
  | 'unavailable';

export interface DroneRequirement {
  code: string | null;
  title: string;
  authority: string | null;
  lead_time_days: number | null;
  deadline: string | null;
  late: boolean;
  source_url: string | null;
}

export interface DroneSection {
  available: boolean;
  reason: string | null;
}

export interface DroneBriefingView {
  date: string | null;
  checked_at: string | null;
  height_m: number | null;
  environment: string | null;
  environment_assumed: boolean;
  sections: Record<'requirements' | 'airspace' | 'weather' | 'aerodromes', DroneSection>;
  requirements: DroneRequirement[] | null;
  zones: string[] | null;
  airspace: {
    notams: number | null;
    frequencies: { service: string | null; value: string | null; name: string | null }[];
    viewer_url: string | null;
  } | null;
  weather: { worst: string | null; concerns: string[] } | null;
  aerodrome: { name: string | null; distance_km: number | null } | null;
  sources: string[];
  disclaimer: string | null;
  viewer_url: string | null;
  quota: { used: number | null; limit: number | null };
}

export interface DroneBriefing {
  status: DroneBriefingStatus;
  location: string | null;
  date: string | null;
  date_is_today_default: boolean;
  can_refresh: boolean;
  stale: boolean;
  fetched_at: string | null;
  briefing: DroneBriefingView | null;
}

export interface ProjectWeather extends WeatherCredit {
  project: string;
  status: 'ok' | 'no_dates';
  shoot_from: string | null;
  shoot_to: string | null;
  next_day: string | null;
  network_enabled: boolean;
  horizon_days: number;
  days: { date: string; locations: WeatherBlock[] }[];
}

export interface Member {
  /** The member row id (`/v1/members`), what teams and project access point at. */
  id?: string;
  user_id?: string;
  email: string;
  name: string | null;
  role: Role;
  status?: string | null;
  provider?: string | null;
  expires_at?: string | null;
}

// ── Teams, project access and invitations (ADR-038, E72/E73) ────────────────

export interface TeamPerson {
  id: string;
  email: string;
  name: string | null;
  role: Role;
}

export interface Team {
  id: string;
  name: string;
  members: TeamPerson[];
}

/** A row of `GET /v1/projects/{ref}/members`: one person or one whole team, with the role given. */
export interface ProjectAccessEntry {
  id: string;
  /** The role in the project (editor, viewer or client). */
  role: Role;
  kind: 'member' | 'team';
  member_id?: string;
  email?: string;
  name?: string | null;
  /** The lower of the workspace role and `role`. */
  effective_role?: Role;
  team_id?: string;
  team?: string;
  members?: { id: string; email: string; name: string | null; effective_role: Role }[];
}

export interface ProjectAccess {
  project: string;
  entries: ProjectAccessEntry[];
  /** Everyone who sees the project, with their best effective role. The owner is always there. */
  people: { member_id: string; email: string; name: string | null; role: Role }[];
}

/** An open invitation. `token` comes back only from the call that creates it. */
export interface Invitation {
  id: string;
  email: string;
  role: Role;
  team_id: string | null;
  project_id: string | null;
  project_role: Role | null;
  expires_at: string;
  created_at?: string | null;
  token?: string;
  /** Only on the answer that creates it: the invitation was also queued by email. */
  email_sent?: boolean;
}

export type SpendPolicyKind = 'owner_only' | 'per_user_cap' | 'open';

export interface SpendPolicy {
  policy: SpendPolicyKind | null;
  per_user_daily_usd: number | null;
  assistant_per_user_daily: number | null;
}

// ── Spend (E18) and the budget dialog (E9) ──────────────────────────────────

export type GenerationStatus =
  | 'budgeted'
  | 'approved'
  | 'running'
  | 'completed'
  | 'failed'
  | 'discarded';
/** The status shown in the UI: a completed generation registered from outside is `external`. */
export type SpendStatus = GenerationStatus | 'external';

export interface SpendRow {
  id: string;
  project_id: string | null;
  project_slug: string | null;
  project_title: string | null;
  /** The project was deleted: its title stays, with nothing to open. */
  project_deleted?: boolean;
  provider: string;
  model: string | null;
  kind: string;
  target: { shot?: string } & Record<string, unknown>;
  status: GenerationStatus;
  external: boolean;
  estimated_cost: number | null;
  actual_cost: number | null;
  cost_unit: string;
  created_at: string | null;
  approved_at: string | null;
  error: string | null;
  /** The latest queued run (E2E-08); null or absent when it never went through the queue. */
  run?: RunState | null;
  /** What it is for, readable (absent on rows from an older API). */
  label?: SpendLabel | null;
  /** The file the run made: a thumbnail or a player. */
  asset?: { id: string; kind: string; mime: string; duration_s: number | null } | null;
  /** The earlier failure of the same shot this row re-does. */
  redo_of?: { id: string; batch_id: string | null; created_at: string | null } | null;
  /** What «Reintentar» needs to budget the shot again as it was (images of a shot only). */
}

export type SpendLabel =
  | { type: 'shot'; code: string }
  | {
      type: 'voice';
      code: string;
      speaker: string | null;
      text: string | null;
      take: number | null;
    }
  | { type: 'sound_cue'; name: string }
  | { type: 'music'; name: string | null };

export interface SpendSummary {
  month: string;
  unit: string;
  cap: number | null;
  estimated_total: number;
  actual_total: number;
  committed: number;
  pending_estimated: number;
  unrecorded_count: number;
  remaining: number | null;
  within_cap: boolean | null;
  by_provider: {
    provider: string;
    count: number;
    estimated: number;
    actual: number;
    committed: number;
  }[];
  history: { month: string; committed: number }[];
  can_edit_cap: boolean;
  network_enabled: boolean;
}

export type SettingsSection =
  | 'checklists'
  | 'sun'
  | 'tides'
  | 'assistant'
  | 'assistant-enabled'
  | 'assistant-price'
  | 'weather';

/** `GET /v1/settings`: every section with its defaults filled in (E20). */
export interface WorkspaceSettings {
  checklists: { before_leaving: string[]; sounds: string[]; permits: string[] };
  sun: { night: number; blue: number; golden: number; low: number };
  tides: { provider: string | null };
  assistant: { caps: Record<string, number> };
  assistant_enabled: { enabled: boolean };
  /** USD per million tokens, `[input, output]`; null until the owner sets it. */
  assistant_price: { price_per_mtok: [number, number] | null };
  weather: { thresholds: Record<string, number> };
  monthly_cap_usd: number | null;
  /** ADR-038 §2: the stored rule (policy null = automatic). */
  spend_policy?: SpendPolicy;
  /** What is in force now: an unset policy is `owner_only` with more than one member. */
  spend_policy_effective?: SpendPolicyKind;
  /** False when the caller would be refused any spend outright (owner-only rule, not the owner). */
  can_spend?: boolean;
  specialists: string[];
  /** E20b: whether the instance lets AI calls leave at all. */
  ai_network_enabled: boolean;
  /** E20b: providers with a key, names only (every member sees this). */
  provider_keys: string[];
  /** Providers a generation can run with now: instance-served, or keyed and not switched off. */
  generation_providers?: string[];
  /** ADR-033: where AI runs. On Vertex, Gemini needs no key and Claude is not used. */
  ai_backend?: AiBackend;
}

export interface AiBackend {
  backend: 'keys' | 'vertex';
  /** `litellm` when the calls go through the team's LiteLLM gateway (shown as managed AI). */
  gateway?: 'litellm' | null;
  vertex: { project: string; location: string } | null;
  providers: Record<string, 'vertex' | 'not_used'>;
  /** Kinds the instance serves for a provider that keeps the workspace key for the rest:
   *  `{ elevenlabs: ['voice'] }` (ADR-053). */
  instance_kinds?: Record<string, string[]>;
}

/** E20b · `GET /v1/settings/provider-keys` (owner only): never the key, only its ending. */
export interface ProviderKeyInfo {
  provider: string;
  last4: string;
  updated_at: string | null;
  /** The BYOK notice accepted with this key (null on keys stored before it) and the current one. */
  terms_version?: string | null;
  terms_accepted_at?: string | null;
  terms_current?: string;
}

/** ADR-047 · `GET /v1/integrations`: one entry per registry integration, with this workspace's state. */
export interface IntegrationInfo {
  id: string;
  category: 'ai_text' | 'image' | 'voice' | 'music' | 'references' | 'drones' | 'weather';
  /** What it gives the workspace: `llm`, `image`, `tts`, `sfx`, `music`, `stock-references`, … */
  capabilities: string[];
  fields: { name: string; kind: 'secret' | 'text' | 'url'; required: boolean }[];
  /** `instance`: the instance serves it (Vertex, LiteLLM) and there is no key to put. */
  origin: 'workspace' | 'instance';
  /** False while no real client exists: it is listed but cannot be switched on. */
  available: boolean;
  enabled: boolean;
  configured: boolean;
  active: boolean;
  /** False when the instance-wide network switch silences it even if it is active. */
  network_allowed: boolean;
  /** How the instance pays for the keyless forecast: MET Norway is free for any use
   *  (`free_any_use`); Open-Meteo runs on its free, non-commercial host (`free`) or a commercial
   *  key. Null for every other integration. */
  plan?: 'free' | 'commercial' | 'free_any_use' | null;
  /** False when the instance lists it but uses another one for the same job (the forecast). */
  in_use?: boolean;
  /** Capabilities the instance serves although the workspace keeps its key for the rest
   *  (ElevenLabs voice through LiteLLM, ADR-053): `['tts']`. */
  instance_capabilities?: string[];
  config: Record<string, string>;
  /** Owner only. */
  last4: string | null;
  updated_at: string | null;
  /** The last connection test of the stored credential (or of the instance's identity); null
   *  when it was never tested since the key was stored. */
  last_test: IntegrationTest | null;
}

/** Result codes of «Probar conexión» (`POST /v1/integrations/{id}/test`). */
export type IntegrationTestResult =
  | 'ok'
  | 'invalid'
  | 'unreachable'
  | 'network_off'
  | 'vertex_permission'
  | 'vertex_quota'
  | 'vertex_model_unavailable';

export interface IntegrationTest {
  result: IntegrationTestResult;
  /** The provider's HTTP status, when there was an answer. */
  status: number | null;
  at: string | null;
}

export interface McpTokenInfo {
  id: string;
  name: string;
  prefix: string;
  created_at: string;
  last_used_at: string | null;
}

/** The answer to creating a token: the only time the clear `token` is ever sent. */
export interface McpTokenCreated extends McpTokenInfo {
  token: string;
}

export interface SpaceKeyInfo {
  id: string;
  name: string;
  prefix: string;
  scopes: string[];
  created_at: string;
  last_used_at: string | null;
  quota: { monthly: number; used: number; remaining: number; resets_at: string };
}

/** The answer to creating a space key: the only time the clear `key` is ever sent. */
export interface SpaceKeyCreated extends SpaceKeyInfo {
  key: string;
}

/** A shot as the location endpoints list it (E10 and E11). */
export interface SiteShot {
  code: string;
  what: string;
  start_s: number | null;
  end_s: number | null;
  reality: RealityStatus;
  /** Where the state comes from (the shot's reality note) and the day it was checked. */
  reality_note?: string | null;
  reality_checked_on?: string | null;
  role: string;
  frame_asset: string | null;
}

export type SiteSetting = 'interior' | 'exterior';

/** A place of «My sites» (`/v1/places`): the person's own, not tied to a project. */
export interface Place {
  id: string;
  name: string;
  setting: SiteSetting;
  map_query: string | null;
  lat: number | null;
  lon: number | null;
  timezone: string | null;
  access: string | null;
  tide_station: string | null;
  notes: string | null;
  project_count: number;
  updated_at: string;
}

export type PlaceWrite = Pick<
  Place,
  'name' | 'setting' | 'map_query' | 'lat' | 'lon' | 'timezone' | 'access' | 'notes'
>;

/** `PUT /v1/projects/{ref}/shots/{code}/place`: exactly one of `place_id` and `new`. */
export interface ShotPlaceBody {
  role: 'primary' | 'alternative';
  replace?: boolean;
  place_id?: string;
  location_id?: string;
  new?: { name: string; setting: SiteSetting };
}

/** Pieces of one shot: what a bulk add really added, and what its undo takes off. */
export interface ShotGearLinks {
  code: string;
  item_ids: string[];
}

/** The same choice for some shots (`PUT …/shots/place`); `location_id` is a project's own site. */
export interface ShotsPlaceBody extends ShotPlaceBody {
  codes: string[];
}

/** The sites of one shot, in order: the first is the primary. */
export interface ShotLinks {
  code: string;
  links: { location_id: string; role: 'primary' | 'alternative' }[];
}

/** The site used, with the sites of the shots it changed before and after; `created` when this
 * call copied it into the project. */
export type ShotsPlaced = SiteLocation & {
  previous: ShotLinks[];
  current: ShotLinks[];
  created: boolean;
  /** Sites the call left at no shot and so removed from the project (absent on an older API). */
  dropped_sites?: DroppedSite[];
};

export interface DroppedSite {
  id: string;
  name: string;
}

/** What taking a shot off a site answers: the site as it was left, the shot's sites around the
 * call, and the site itself in `dropped_sites` when it left the project. An older API sends only
 * the site. */
export type ShotUnlinked = SiteLocation & {
  previous?: ShotLinks[];
  current?: ShotLinks[];
  dropped_sites?: DroppedSite[];
};

/** What `PUT shots/locations` takes: the links wanted, the ones expected now, and the copies the
 * undone call made, to remove if nothing else uses them. */
export interface ShotsUndo {
  items: ShotLinks[];
  expected: ShotLinks[];
  drop?: string[];
}

export interface ShotsUndone {
  changed: string[];
  dropped: string[];
  kept: { location_id: string; reason: 'not_created' | 'edited' | 'linked' | 'referenced' }[];
}

/** What the web writes of a site (`POST` whole, `PATCH` any subset). */
export interface SiteWrite {
  name: string;
  lat: number | null;
  lon: number | null;
  timezone: string;
  public: boolean;
  access: string | null;
  notes: string | null;
  map_query: string | null;
  /** Absent: not said (unknown). */
  setting?: SiteSetting | null;
}

/** A location with its id, a derived slug and its derived status (the worst of its shots). */
export interface SiteLocation {
  id: string;
  /** The revision this sheet read: sent back as `expected_updated_at` (ADR-038 §3). */
  updated_at?: string;
  slug: string;
  name: string;
  map_query: string | null;
  lat: number | null;
  lon: number | null;
  timezone: string;
  public: boolean;
  access: string | null;
  has_tide_source: boolean;
  notes: string | null;
  reality: RealityStatus;
  shots: SiteShot[];
  /** Indoors or outdoors; null or absent when nobody has said. */
  setting?: SiteSetting | null;
  /** The site comes from a place of «My sites». */
  place_linked?: boolean;
}

/** One hourly sample of the sun: local wall-clock `time`, degrees, and the light window it is in. */
export interface SunSample {
  time: string;
  hour: number;
  azimuth: number;
  elevation: number;
  kind: string;
}

/** `GET /v1/projects/{ref}/locations/{id}/sun`: instants are ISO with the zone's offset. */
export interface LocationSun {
  location: { id: string; name: string };
  date: string;
  timezone: string;
  sunrise: string | null;
  sunrise_azimuth: number | null;
  sunset: string | null;
  sunset_azimuth: number | null;
  noon: string;
  noon_elevation: number;
  /** `midnight_sun` / `polar_night`: no sunrise or sunset that day (both null). */
  state: 'normal' | 'midnight_sun' | 'polar_night';
  windows: SunWindow[];
  hourly: SunSample[];
}

/** The body of the PUT that resolves coordinates by hand: only these three keys. */
export interface CoordinatesPatch {
  name: string;
  lat: number;
  lon: number;
}

// ── Scouting photos (E12) ───────────────────────────────────────────────────

export type ScoutingSunKind = 'night' | 'blue' | 'golden' | 'low' | 'day';

export interface ScoutingFacts {
  lat: number | null;
  lon: number | null;
  altitude_m: number | null;
  taken_local: string | null;
  utc_offset: string | null;
  offset_source: 'exif' | 'gps' | null;
  heading: number | null;
  heading_ref: 'magnetic' | 'true' | null;
  make: string | null;
  model: string | null;
  lens: string | null;
  focal_mm: number | null;
  focal_35mm: number | null;
}

export interface ScoutingSun {
  at: string;
  azimuth: number;
  elevation: number;
  kind: ScoutingSunKind;
  /** null: no compass heading, so it is not known. */
  behind_camera: boolean | null;
}

export interface ScoutingPlace {
  id: string;
  slug: string;
  name: string;
  distance_m: number | null;
  shots: { code: string; what: string }[];
}

export interface ScoutingPhoto {
  id: string;
  name: string | null;
  mime: string;
  bytes: number | null;
  url: string;
  created_at: string | null;
  has_gps: boolean;
  facts: ScoutingFacts;
  taken: {
    local: string | null;
    utc_offset: string | null;
    offset_source: 'exif' | 'gps' | null;
    instant: string | null;
    needs_zone: boolean;
    timezone: string | null;
    timezone_source: 'user' | 'location' | null;
  };
  sun: ScoutingSun | null;
  shoot_day: { date: string; behind_camera: { start: string; end: string }[] } | null;
  location: ScoutingPlace | null;
  suggestion: ScoutingPlace | null;
  proposal: { id: string; status: string; name: string } | null;
}

export interface ScoutingUploadItem {
  name: string | null;
  error: string | null;
  duplicate: boolean;
  photo: ScoutingPhoto | null;
}

// ── Tides of a site (E11) ───────────────────────────────────────────────────

export type TideStatus =
  | 'ok'
  | 'unconfigured'
  | 'unavailable'
  | 'no_data'
  | 'unknown_station'
  | 'no_coordinates'
  | 'no_port_nearby';

export interface TideExtreme {
  type: 'high' | 'low';
  /** ISO instant with the site zone's offset. */
  at: string;
  /** Local wall-clock `HH:MM` in the site's zone. */
  time: string;
  tz: string | null;
  /** Metres above the port table's datum (not mean sea level). */
  height_m: number;
}

/** `GET /v1/projects/{ref}/locations/{key}/tides?date=`: a table prediction or an honest «compruébalo». */
export interface LocationTides {
  date: string;
  location: string;
  timezone: string;
  status: TideStatus;
  check_it: boolean;
  message: string;
  station: {
    id: string;
    name: string;
    match: 'assigned' | 'nearest';
    distance_km: number | null;
  } | null;
  /** Present only with a figure. */
  source?: { label: string; attribution: string; official: boolean; heights: string } | null;
  days?: { date: string; status: 'ok' | 'no_data'; extremes: TideExtreme[] }[];
  is_prediction?: boolean;
}
