// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Sign-in and token lifecycle (ADR-044 section 2). The background worker is the only owner: the
// popup closes the moment the sign-in tab opens, and two contexts refreshing at once would spend
// the same rotating refresh token twice, which the server answers by revoking the whole grant.

import { AUTH_FLOW_TTL_MS, REFRESH_MARGIN_MS } from './config';
import {
  buildAuthorizeUrl,
  discover,
  exchangeCode,
  type FetchLike,
  InvalidGrantError,
  isRedirect,
  OAuthError,
  parseRedirect,
  refreshTokens,
  registerClient,
  revoke,
} from './oauth';
import { challengeFor, randomToken } from './pkce';
import { type Flow, type Grant, KEYS, type KeyValue } from './store';

/** There is no usable sign-in: the person has to connect (again). */
export class NotConnectedError extends Error {
  constructor() {
    super('not_connected');
    this.name = 'NotConnectedError';
  }
}

export interface AuthResult {
  ok: boolean;
  /** An OAuth error code or one of ours (`state_mismatch`, `unreachable`...). */
  error?: string;
  at: number;
}

export interface AuthDeps {
  local: KeyValue;
  session: KeyValue;
  fetch: FetchLike;
  now: () => number;
  /** `identity.getRedirectURL()`: https on chromiumapp.org or extensions.allizom.org. */
  redirectUri: () => string;
  /** Opens a normal tab on the URL and returns its id. */
  openTab: (url: string) => Promise<number | null>;
  closeTab: (id: number) => Promise<void>;
}

export class Auth {
  private refreshing: Promise<Grant> | null = null;

  constructor(private readonly deps: AuthDeps) {}

  async grant(): Promise<Grant | null> {
    return (await this.deps.local.get<Grant>(KEYS.grant)) ?? null;
  }

  async instance(): Promise<string | null> {
    return (await this.grant())?.instance ?? null;
  }

  async isConnected(): Promise<boolean> {
    const g = await this.grant();
    return Boolean(g?.refreshToken);
  }

  /** A fresh access token, renewing it first when it is about to expire (or when `force`). */
  async accessToken(force = false): Promise<{ token: string; instance: string }> {
    const g = await this.grant();
    if (!g?.refreshToken) throw new NotConnectedError();
    if (!force && g.accessToken && g.accessExpiresAt - REFRESH_MARGIN_MS > this.deps.now()) {
      return { token: g.accessToken, instance: g.instance };
    }
    const renewed = await this.refresh(g.refreshToken);
    return { token: renewed.accessToken, instance: renewed.instance };
  }

  /**
   * Single flight: callers that arrive while a renewal runs share it. The new refresh token is
   * written BEFORE the access token is handed out, so a crash in between loses nothing. If the
   * stored refresh token is no longer the one this call started with, another renewal finished
   * first and its result is used instead of spending a token twice.
   */
  private refresh(spent: string): Promise<Grant> {
    if (this.refreshing) return this.refreshing;
    const run = (async () => {
      const current = await this.grant();
      if (!current?.refreshToken) throw new NotConnectedError();
      if (current.refreshToken !== spent && current.accessExpiresAt > this.deps.now()) {
        return current;
      }
      try {
        const t = await refreshTokens(
          this.deps.fetch,
          current,
          { clientId: current.clientId, refreshToken: current.refreshToken },
          this.deps.now(),
        );
        const next: Grant = {
          ...current,
          accessToken: t.accessToken,
          accessExpiresAt: t.expiresAt,
          refreshToken: t.refreshToken,
        };
        await this.deps.local.set(KEYS.grant, next);
        return next;
      } catch (error) {
        if (error instanceof InvalidGrantError) {
          // Never retried: the server has already revoked the grant. Keep the registered client.
          await this.deps.local.set(KEYS.grant, {
            ...current,
            accessToken: '',
            accessExpiresAt: 0,
            refreshToken: '',
          });
          throw new NotConnectedError();
        }
        throw error;
      }
    })().finally(() => {
      this.refreshing = null;
    });
    this.refreshing = run;
    return run;
  }

  /**
   * Starts the sign-in: discovery, client registration (cached per instance and redirect URI,
   * because an unpacked extension's id, and so its redirect URI, changes with its folder), then a
   * normal tab on `/oauth/authorize`. The verifier and `state` are stored first.
   */
  async begin(instance: string): Promise<void> {
    const redirectUri = this.deps.redirectUri();
    const meta = await discover(this.deps.fetch, instance);
    const previous = await this.grant();
    const reuse =
      previous && previous.instance === instance && previous.redirectUri === redirectUri
        ? previous
        : null;
    if (previous && !reuse && previous.refreshToken && previous.revocationEndpoint) {
      await revoke(this.deps.fetch, previous.revocationEndpoint, {
        clientId: previous.clientId,
        token: previous.refreshToken,
      });
    }
    const clientId = reuse?.clientId ?? (await registerClient(this.deps.fetch, meta, redirectUri));
    const grant: Grant = {
      instance,
      issuer: meta.issuer,
      clientId,
      redirectUri,
      tokenEndpoint: meta.tokenEndpoint,
      revocationEndpoint: meta.revocationEndpoint,
      accessToken: reuse?.accessToken ?? '',
      accessExpiresAt: reuse?.accessExpiresAt ?? 0,
      refreshToken: reuse?.refreshToken ?? '',
    };
    await this.deps.local.set(KEYS.grant, grant);

    const verifier = randomToken(48);
    const flow: Flow = {
      instance,
      state: randomToken(16),
      verifier,
      tabId: null,
      startedAt: this.deps.now(),
    };
    await this.deps.session.set(KEYS.flow, flow);
    await this.deps.session.remove(KEYS.authResult);
    const url = buildAuthorizeUrl(meta, {
      clientId,
      redirectUri,
      challenge: await challengeFor(verifier),
      state: flow.state,
    });
    const tabId = await this.deps.openTab(url);
    await this.deps.session.set(KEYS.flow, { ...flow, tabId });
  }

  /** Does this tab URL finish the sign-in in progress? (Cheap: no network, no writes.) */
  async watches(tabId: number, url: string | undefined): Promise<boolean> {
    const flow = await this.deps.session.get<Flow>(KEYS.flow);
    const grant = await this.grant();
    if (!flow || !grant) return false;
    if (flow.tabId !== null && flow.tabId !== tabId) return false;
    return isRedirect(url, grant.redirectUri);
  }

  /** Finishes the sign-in from the redirected URL: checks, exchanges the code, stores tokens. */
  async complete(tabId: number, redirected: string): Promise<AuthResult> {
    const flow = await this.deps.session.get<Flow>(KEYS.flow);
    const grant = await this.grant();
    // The flow is consumed first: a redirect can be reported twice (onUpdated fires for the
    // URL change and again for the load) and a code is single use.
    await this.deps.session.remove(KEYS.flow);
    let result: AuthResult;
    try {
      if (!flow || !grant) throw new OAuthError('no_flow');
      if (this.deps.now() - flow.startedAt > AUTH_FLOW_TTL_MS) throw new OAuthError('expired');
      const code = parseRedirect(redirected, { state: flow.state, issuer: grant.issuer });
      const t = await exchangeCode(
        this.deps.fetch,
        grant,
        { clientId: grant.clientId, redirectUri: grant.redirectUri, code, verifier: flow.verifier },
        this.deps.now(),
      );
      await this.deps.local.set(KEYS.grant, {
        ...grant,
        accessToken: t.accessToken,
        accessExpiresAt: t.expiresAt,
        refreshToken: t.refreshToken,
      });
      result = { ok: true, at: this.deps.now() };
    } catch (error) {
      result = {
        ok: false,
        error: error instanceof OAuthError ? error.code : 'unreachable',
        at: this.deps.now(),
      };
    }
    await this.deps.session.set(KEYS.authResult, result);
    await this.deps.closeTab(tabId).catch(() => undefined);
    return result;
  }

  /** The person closed the sign-in tab: forget the attempt. */
  async tabClosed(tabId: number): Promise<void> {
    const flow = await this.deps.session.get<Flow>(KEYS.flow);
    if (flow && flow.tabId === tabId) await this.deps.session.remove(KEYS.flow);
  }

  async authResult(): Promise<AuthResult | null> {
    return (await this.deps.session.get<AuthResult>(KEYS.authResult)) ?? null;
  }

  async clearAuthResult(): Promise<void> {
    await this.deps.session.remove(KEYS.authResult);
  }

  /** Revoke at the server (best effort) and drop the tokens. The client registration stays. */
  async disconnect(): Promise<void> {
    const g = await this.grant();
    if (!g) return;
    if (g.refreshToken && g.revocationEndpoint) {
      await revoke(this.deps.fetch, g.revocationEndpoint, {
        clientId: g.clientId,
        token: g.refreshToken,
      });
    }
    await this.deps.local.set(KEYS.grant, {
      ...g,
      accessToken: '',
      accessExpiresAt: 0,
      refreshToken: '',
    });
  }
}
