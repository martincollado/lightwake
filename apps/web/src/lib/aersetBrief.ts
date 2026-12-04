// SPDX-License-Identifier: AGPL-3.0-or-later
// «Pensar ideas en Lightwake» (aerset#615): the brief a studio sends from Aerset. It arrives as an
// opaque code, never as data in the address; this server redeems it from the Aerset address in ITS
// configuration (never one that came in a link) and treats the answer as untrusted input: only the
// fields below are read, each cut and typed, so nothing else Aerset might add can reach a project.
import { env } from './config.ts';

/** Cookie that holds the code from the link until the person has signed in and confirmed. */
export const BRIEF_COOKIE = 'lw_brief';
/** Aerset's code lives 30 minutes; the cookie never outlives it. */
export const BRIEF_MAX_AGE = 30 * 60;
/** The page that receives the code, and where it lands once the address is cleaned. */
export const BRIEF_PATH = '/nuevo/brief';

/** 32 random bytes in base64url: anything else is not a code and is not even sent. */
const CODE = /^[A-Za-z0-9_-]{43}$/;
export const isBriefCode = (value: unknown): value is string =>
  typeof value === 'string' && CODE.test(value);

/**
 * The Aerset API this instance redeems briefs from (e.g. `https://api.aerset.app`). Unset: the
 * instance does not take briefs and `/nuevo/brief` is a 404. Only an https address is accepted, so a
 * typo can never send a code over plain text; plain http only where the traffic cannot leave the
 * machine or the cluster (loopback and `*.svc.cluster.local`, how stg reaches Aerset stg).
 */
export function aersetBriefUrl(): string | null {
  const raw = env('AERSET_BRIEF_URL')?.trim().replace(/\/+$/, '');
  if (!raw) return null;
  try {
    const u = new URL(raw);
    const local =
      u.hostname === 'localhost' ||
      u.hostname === '127.0.0.1' ||
      u.hostname.endsWith('.svc.cluster.local');
    if (u.protocol !== 'https:' && !(local && u.protocol === 'http:')) return null;
    return `${u.origin}${u.pathname === '/' ? '' : u.pathname}`;
  } catch {
    return null;
  }
}

export interface BriefRestriction {
  title: string;
  authority: string | null;
  status: string | null;
  deadline: string | null;
}

export interface Brief {
  title: string;
  place: { name: string | null; lat: number | null; lon: number | null } | null;
  date: string | null;
  isNight: boolean;
  window: { start: string; end: string } | null;
  maxHeightM: number | null;
  drones: string[];
  restrictions: BriefRestriction[];
  checkedAt: string | null;
  disclaimer: string;
}

const MAX_TEXT = 200;
const MAX_ITEMS = 12;

const text = (v: unknown, max = MAX_TEXT): string | null => {
  if (typeof v !== 'string') return null;
  const out = v.replace(/\s+/g, ' ').trim().slice(0, max);
  return out || null;
};
const isoDate = (v: unknown): string | null =>
  typeof v === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(v) && !Number.isNaN(Date.parse(v)) ? v : null;
const num = (v: unknown, lo: number, hi: number): number | null =>
  typeof v === 'number' && Number.isFinite(v) && v >= lo && v <= hi ? v : null;
const hhmm = (v: unknown): string | null =>
  typeof v === 'string' && /^([01]\d|2[0-3]):[0-5]\d$/.test(v) ? v : null;

/** Reads the allow-list out of whatever came over the wire. `null`: it is not a brief. */
export function parseBrief(raw: unknown): Brief | null {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) return null;
  const r = raw as Record<string, unknown>;
  if (r.source !== 'aerset') return null;
  const title = text(r.title);
  if (!title) return null;

  let place: Brief['place'] = null;
  if (typeof r.place === 'object' && r.place !== null) {
    const p = r.place as Record<string, unknown>;
    const lat = num(p.lat, -90, 90);
    const lon = num(p.lon, -180, 180);
    const both = lat !== null && lon !== null;
    const name = text(p.name);
    if (name || both) place = { name, lat: both ? lat : null, lon: both ? lon : null };
  }

  let window: Brief['window'] = null;
  if (typeof r.window === 'object' && r.window !== null) {
    const w = r.window as Record<string, unknown>;
    const start = hhmm(w.start);
    const end = hhmm(w.end);
    if (start && end) window = { start, end };
  }

  const drones = (Array.isArray(r.drones) ? r.drones : [])
    .slice(0, MAX_ITEMS)
    .map((d) => {
      const o = (typeof d === 'object' && d !== null ? d : {}) as Record<string, unknown>;
      return [text(o.brand, 60), text(o.model, 80)].filter(Boolean).join(' ');
    })
    .filter(Boolean);

  const restrictions = (Array.isArray(r.restrictions) ? r.restrictions : [])
    .slice(0, MAX_ITEMS)
    .flatMap((x): BriefRestriction[] => {
      const o = (typeof x === 'object' && x !== null ? x : {}) as Record<string, unknown>;
      const t = text(o.title);
      return t
        ? [
            {
              title: t,
              authority: text(o.authority, 100),
              status: text(o.status, 40),
              deadline: isoDate(o.deadline),
            },
          ]
        : [];
    });

  return {
    title,
    place,
    date: isoDate(r.date),
    isNight: r.isNight === true || r.is_night === true,
    window,
    maxHeightM: num(r.max_height_m, 0, 10000),
    drones,
    restrictions,
    checkedAt: text(r.checked_at, 40),
    disclaimer: text(r.disclaimer, 600) ?? '',
  };
}

export type Redeemed = { kind: 'ok'; brief: Brief } | { kind: 'gone' } | { kind: 'unavailable' };

/** Server to server. 404 is «gone» (invented, expired or swept: the same answer); anything else is a retry. */
export async function redeemBrief(
  code: string,
  base: string,
  fetcher: typeof fetch = fetch,
): Promise<Redeemed> {
  if (!isBriefCode(code)) return { kind: 'gone' };
  try {
    const res = await fetcher(`${base}/v1/public/lightwake-brief/${encodeURIComponent(code)}`, {
      headers: { accept: 'application/json' },
      redirect: 'error',
      signal: AbortSignal.timeout(8000),
    });
    if (res.status === 404) return { kind: 'gone' };
    if (!res.ok) return { kind: 'unavailable' };
    const brief = parseBrief(await res.json());
    return brief ? { kind: 'ok', brief } : { kind: 'gone' };
  } catch {
    return { kind: 'unavailable' };
  }
}

/** The text of the new project's note: Aerset's advice with its date, never a permit. */
export function briefNote(brief: Brief, labels: { source: string; night: string }): string {
  const lines = [`${labels.source}${brief.checkedAt ? ` (${brief.checkedAt.slice(0, 10)})` : ''}`];
  if (brief.window) lines.push(`${brief.window.start}–${brief.window.end}`);
  if (brief.isNight) lines.push(labels.night);
  if (brief.maxHeightM !== null) lines.push(`${brief.maxHeightM} m`);
  if (brief.drones.length) lines.push(brief.drones.join(', '));
  for (const r of brief.restrictions) {
    lines.push(
      `- ${r.title}${r.authority ? ` · ${r.authority}` : ''}${r.status ? ` · ${r.status}` : ''}${
        r.deadline ? ` · ${r.deadline}` : ''
      }`,
    );
  }
  if (brief.disclaimer) lines.push(brief.disclaimer);
  return lines.join('\n');
}
