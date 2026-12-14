// SPDX-License-Identifier: AGPL-3.0-or-later
import { defineMiddleware } from 'astro:middleware';
import { getIP } from 'better-auth/api';
import { BRIEF_COOKIE, BRIEF_MAX_AGE, BRIEF_PATH, isBriefCode } from './lib/aersetBrief.ts';
import { ApiError } from './lib/api.ts';
import { getAuditDb, getAuth } from './lib/auth.ts';
import { recordRefused } from './lib/authAudit.ts';
import { authBaseUrl, devBypass, landingHost } from './lib/config.ts';
import { getMessages, isLocale, resolveLocale } from './lib/i18n/index.ts';
import { landingDecision } from './lib/landingHost.ts';
import { localeCookie, savedLocale, saveLocale } from './lib/localeCookie.ts';
import { loginRedirectFor, suspendedPage } from './lib/loginError.ts';
import {
  isListed,
  LAST_PROJECT_COOKIE,
  LAST_PROJECT_MAX_AGE,
  resolveRemembered,
  slugFromPath,
} from './lib/navModel.ts';
import { hasSessionCookie, parseTheme, THEME_COOKIE, wantsAccountLanguage } from './lib/prefs.ts';
import { serverApi } from './lib/server-api.ts';
import { returnsAfterSignIn } from './lib/support.ts';
import type { ProjectSummary } from './lib/types.ts';
import type { WorkspaceItem } from './lib/workspaces.ts';

/** Reachable without a session. The API proxy is open here because the API authenticates itself. */
const PUBLIC_PREFIXES = [
  '/entrar',
  // Cuenta / espacio suspendidos (ADR-054): shown after the sign-out, so no session is needed.
  '/suspendido',
  '/api/auth',
  '/api/v1',
  '/api/prefs',
  // The client's share page: the token in the path is the credential (spec §9.4).
  '/c',
  // Legal documents the operator mounts (LEGAL_DIR): public, a missing one is a 404 from the page.
  '/legal',
  // The mobile app's short link to the operator's privacy document (#65): the page redirects there.
  '/privacidad',
  // The public help (#65): readable before signing in, and indexable.
  '/ayuda',
  '/healthz',
  // The Mac runner's wheel index: public, the code is AGPL and holds no secrets (docs/runner.md).
  '/runner/simple',
  '/_astro',
  '/favicon',
  // Brand icons and the web manifest (DESIGN.md §5): browsers fetch them without a session.
  '/favicon.ico',
  '/favicon.svg',
  '/apple-touch-icon.png',
  '/manifest.webmanifest',
  '/icons',
  // The header shot of the emails (lightwake_domain.mail_template): mail clients fetch it signed out.
  '/correo',
];

/** A malformed percent sequence in a link is the link's problem, not a server error. */
function safeDecode(value: string): string {
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

/** Cookie that holds an invitation token from the link until the person has joined. */
const INVITE_COOKIE = 'lw_invite';
const INVITE_MAX_AGE = 60 * 60 * 24 * 7;

/** Better Auth cookies of the studio; they mean nothing on the landing host. */
const STALE_SESSION_COOKIES = [
  '__Secure-better-auth.session_token',
  'better-auth.session_token',
  '__Secure-better-auth.session_data',
  'better-auth.session_data',
];

const isPublic = (path: string) =>
  PUBLIC_PREFIXES.some((p) => path === p || path.startsWith(`${p}/`));

/** The auth database did not answer: not the same as "no session", so nobody is sent to sign in. */
class AuthUnavailable extends Error {}

async function currentUser(request: Request) {
  if (devBypass()) return { id: 'dev-bypass', name: 'Dev', email: 'dev@localhost', image: null };
  // One retry: a switchover or a restart of PostgreSQL closes the pooled connections, and the first
  // query after it fails while the next one reconnects.
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const session = await getAuth().api.getSession({ headers: request.headers });
      return session?.user
        ? {
            id: session.user.id,
            name: session.user.name,
            email: session.user.email,
            image: session.user.image ?? null,
          }
        : null;
    } catch (error) {
      if (attempt === 0) {
        await new Promise((resolve) => setTimeout(resolve, 300));
        continue;
      }
      throw new AuthUnavailable(String(error));
    }
  }
  return null;
}

/** 503 page with a retry: a passing database failure must not look like a lost session. */
function unavailable(t: App.Locals['t'], locale: string): Response {
  const esc = (text: string) =>
    text.replace(
      /[&<>"]/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c] ?? c,
    );
  const title = esc(t.states.unavailableTitle);
  const html = `<!doctype html><html lang="${esc(locale)}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="5">
<title>${title} · ${esc(t.common.appName)}</title>
<style>body{font:16px/1.5 system-ui,sans-serif;background:#111;color:#eee;display:grid;place-items:center;min-height:100vh;margin:0}main{max-width:28rem;padding:1.5rem}a{color:inherit}</style>
</head><body><main><h1>${title}</h1><p>${esc(t.states.unavailableBody)}</p><p><a href="">${esc(t.common.retry)}</a></p></main></body></html>`;
  return new Response(html, {
    status: 503,
    headers: {
      'content-type': 'text/html; charset=utf-8',
      'retry-after': '5',
      'cache-control': 'no-store',
    },
  });
}

/** The audit trail: a person the API refused (not a member, suspended) and is now signed out. */
async function auditRefused(request: Request, userId: string, reason: string): Promise<void> {
  try {
    const db = getAuditDb();
    if (db) await recordRefused(db, userId, reason, request, getIP(request, getAuth().options));
  } catch {
    // auditing never decides what the person sees
  }
}

/** Signs the person out in Better Auth and returns the cookies to clear. */
async function signOutHeaders(request: Request): Promise<Headers> {
  const headers = new Headers();
  try {
    const response = await getAuth().api.signOut({ headers: request.headers, asResponse: true });
    for (const cookie of response.headers.getSetCookie()) headers.append('set-cookie', cookie);
  } catch {
    // Nothing to clear.
  }
  return headers;
}

export const onRequest = defineMiddleware(async (context, next) => {
  const { request, cookies, url, locals } = context;
  const acceptLanguage = request.headers.get('accept-language');

  locals.locale = resolveLocale({ cookie: localeCookie(cookies), acceptLanguage });
  locals.themePref = parseTheme(cookies.get(THEME_COOKIE)?.value);
  locals.t = getMessages(locals.locale);
  locals.user = null;
  locals.me = null;

  // Landing host (ADR-050): only the landing lives there; every other request goes to the studio.
  const landing = landingDecision({
    host: request.headers.get('host'),
    landingHost: landingHost(),
    studioOrigin: authBaseUrl(),
    method: request.method,
    path: url.pathname,
    search: url.search,
  });
  if (landing.kind === 'redirect')
    return new Response(null, { status: landing.status, headers: { location: landing.location } });
  locals.landing = landing.kind === 'landing';
  if (locals.landing) {
    // The landing takes its language from the address too (`?lang=es`): a link can be shared in one
    // language, and the choice is remembered for the next visit.
    const asked = url.searchParams.get('lang');
    if (isLocale(asked)) {
      locals.locale = asked;
      locals.t = getMessages(asked);
      // Compared with the cookie this writes, so a choice kept on one host moves to the shared one.
      if (savedLocale(cookies) !== asked)
        saveLocale(cookies, asked, authBaseUrl().startsWith('https:'));
    }
    // No session ever lives on the landing host: a cookie left from when the studio was served
    // here is dropped. `landingDecision` has already sent every other path to the studio.
    for (const name of STALE_SESSION_COOKIES)
      if (cookies.get(name)) cookies.delete(name, { path: '/' });
  }
  // An invitation link carries a token: kept in a cookie until the person has signed in and joined.
  const fromPath = /^\/invitacion\/([^/]+)/.exec(url.pathname)?.[1];
  const invitation = fromPath ? safeDecode(fromPath) : (cookies.get(INVITE_COOKIE)?.value ?? null);
  if (fromPath) {
    cookies.set(INVITE_COOKIE, invitation as string, {
      path: '/',
      httpOnly: true,
      sameSite: 'lax',
      maxAge: INVITE_MAX_AGE,
      secure: url.protocol === 'https:',
    });
  }
  locals.api = serverApi(request, invitation);
  locals.lastProject = null;
  let projects: Promise<ProjectSummary[] | null> | null = null;
  locals.projectList = () => {
    projects ??= locals.api.projects().catch(() => null);
    return projects;
  };
  let workspaces: Promise<WorkspaceItem[] | null> | null = null;
  locals.workspaceList = () => {
    workspaces ??= locals.api.workspaces().catch(() => null);
    return workspaces;
  };

  // Everything the landing host serves is public and anonymous: no session is read there.
  if (locals.landing) return next();

  const path = url.pathname;

  // aerset#615: the link from Aerset carries an opaque code. The first hop keeps it in a cookie and
  // answers with the clean address, so the code does not stay in the history, the logs of the next
  // hop or a Referer; sign-in and sign-up then come back to that clean address.
  if (path === BRIEF_PATH && url.searchParams.has('c')) {
    const code = url.searchParams.get('c');
    const headers = new Headers({
      location: BRIEF_PATH,
      'cache-control': 'no-store',
      'referrer-policy': 'no-referrer',
    });
    if (isBriefCode(code)) {
      cookies.set(BRIEF_COOKIE, code, {
        path: '/',
        httpOnly: true,
        sameSite: 'lax',
        maxAge: BRIEF_MAX_AGE,
        secure: url.protocol === 'https:',
      });
    }
    return new Response(null, { status: 303, headers });
  }
  if (isPublic(path) && path !== '/entrar') {
    // Public pages (help, legal) skip the session gate, but a signed-in person still reads them in
    // their account language. Only a request that carries a session cookie and no explicit locale
    // cookie pays for the lookup; anonymous requests stay free, and a failure falls back to the
    // browser language rather than breaking a public page.
    if (
      wantsAccountLanguage({
        localeCookie: localeCookie(cookies),
        hasSession: hasSessionCookie(request.headers.get('cookie')),
      })
    ) {
      try {
        const publicUser = await currentUser(request);
        if (publicUser) {
          locals.user = publicUser;
          const account = await locals.api.me().catch(() => null);
          if (account) {
            locals.locale = resolveLocale({
              cookie: localeCookie(cookies),
              account: account.language,
              acceptLanguage,
            });
            locals.t = getMessages(locals.locale);
          }
        }
      } catch {
        // Auth database down: the public page renders for an anonymous reader.
      }
    }
    return next();
  }

  let user: Awaited<ReturnType<typeof currentUser>>;
  try {
    user = await currentUser(request);
  } catch (error) {
    if (!(error instanceof AuthUnavailable)) throw error;
    console.warn(`auth database unavailable: ${error.message}`);
    return unavailable(locals.t, locals.locale);
  }
  locals.user = user;

  if (path === '/entrar') {
    // A signed-in person who lands here is shown the page in their account language.
    if (user && wantsAccountLanguage({ localeCookie: localeCookie(cookies), hasSession: true })) {
      const account = await locals.api.me().catch(() => null);
      if (account) {
        locals.locale = resolveLocale({
          cookie: localeCookie(cookies),
          account: account.language,
          acceptLanguage,
        });
        locals.t = getMessages(locals.locale);
      }
    }
    return next();
  }

  if (!user)
    return context.redirect(
      path === BRIEF_PATH
        ? `/entrar?next=${encodeURIComponent(BRIEF_PATH)}`
        : returnsAfterSignIn(path)
          ? `/entrar?next=${encodeURIComponent(path + url.search)}`
          : '/entrar',
    );

  try {
    locals.me = await locals.api.me();
  } catch (error) {
    if (error instanceof ApiError && suspendedPage(error)) {
      // A suspended account is signed out (nothing more to do with this session); a suspended
      // workspace keeps it: the person may still have another one.
      if (error.code === 'account_suspended') await auditRefused(request, user.id, error.code);
      const headers =
        error.code === 'account_suspended' ? await signOutHeaders(request) : new Headers();
      headers.set('location', suspendedPage(error) as string);
      headers.set('cache-control', 'no-store');
      return new Response(null, { status: 302, headers });
    }
    if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
      await auditRefused(request, user.id, error.code ?? `http_${error.status}`);
      const headers = await signOutHeaders(request);
      headers.set('location', loginRedirectFor(error.status));
      return new Response(null, { status: 302, headers });
    }
    // API down: render the shell with the session user; pages show their error state.
    locals.me = null;
  }

  // The session is pinned to a SUSPENDED workspace (ADR-054): `/v1/me` still answers so the person
  // can pick another one, but every other call is refused. The page offers the switcher; the API
  // proxy is left alone (its calls get the 403 with its code).
  if (locals.me?.workspace_suspended && !path.startsWith('/api/')) {
    const headers = new Headers({ location: '/suspendido?motivo=espacio' });
    headers.set('cache-control', 'no-store');
    return new Response(null, { status: 302, headers });
  }

  // Joined (or already a member): the invitation token has done its job.
  if (locals.me && !fromPath && cookies.get(INVITE_COOKIE))
    cookies.delete(INVITE_COOKIE, { path: '/' });

  // The account preference applies when there is no explicit cookie yet.
  const me = locals.me;
  if (me) {
    locals.locale = resolveLocale({
      cookie: localeCookie(cookies),
      account: me.language,
      acceptLanguage,
    });
    locals.t = getMessages(locals.locale);
    if (!cookies.get(THEME_COOKIE)?.value && me.theme) locals.themePref = parseTheme(me.theme);
  }

  // Remember the open project so workspace pages (references, settings...) keep its navigation.
  const openSlug = slugFromPath(path);
  const remembered = cookies.get(LAST_PROJECT_COOKIE)?.value;
  if (openSlug) {
    locals.lastProject = openSlug;
    if (remembered !== openSlug) {
      // ADR-038: a project the person is not on is never remembered (the page will be a 404). With
      // the API down the list is unknown: remember it as before.
      const list = me ? await locals.projectList() : null;
      if (list && !isListed(openSlug, list)) {
        locals.lastProject = null;
        if (remembered) cookies.delete(LAST_PROJECT_COOKIE, { path: '/' });
      } else {
        cookies.set(LAST_PROJECT_COOKIE, openSlug, {
          path: '/',
          sameSite: 'lax',
          maxAge: LAST_PROJECT_MAX_AGE,
          secure: url.protocol === 'https:',
        });
      }
    }
  } else if (remembered && me && !path.startsWith('/api/')) {
    // Only a project the person can still see is kept; a gone or archived one is forgotten.
    const list = await locals.projectList();
    if (list) {
      const found = resolveRemembered(remembered, list);
      locals.lastProject = found?.slug ?? null;
      if (!found) cookies.delete(LAST_PROJECT_COOKIE, { path: '/' });
    }
  }

  return next();
});
