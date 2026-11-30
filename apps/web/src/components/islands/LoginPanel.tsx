// SPDX-License-Identifier: AGPL-3.0-or-later
// Sign-in buttons (E1). Only the providers the server has configured are rendered.
import { Building2, LogIn, Mail } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { authClient } from '../../lib/auth-client.ts';
import { hasGoogleClientId, prefersRedirectSignIn } from '../../lib/one-tap.ts';
import { Button } from '../ui/button.tsx';
import { Input, Label } from '../ui/input.tsx';

export interface LoginLabels {
  withGoogle: string;
  withGithub: string;
  withOidc: string;
  withMagicLink: string;
  emailLabel: string;
  emailPlaceholder: string;
  sendLink: string;
  linkSent: string;
  failed: string;
  notAllowed: string;
}

// lucide v1 ships no brand icons: the GitHub mark (Octicons "mark-github", MIT) inline, sized like them.
function GithubMark(props: React.ComponentProps<'svg'>) {
  return (
    <svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true" {...props}>
      <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z" />
    </svg>
  );
}

// The primary button is as wide as its content (E1), not the whole column.
const primaryClass =
  'h-auto w-fit self-start px-[20px] py-[12px] text-[15px] leading-[19px] [&_svg:not([class*=size-])]:size-[16px]';
const secondaryClass = 'h-12 justify-start text-[15px]';

export interface LoginProvider {
  id: 'google' | 'github' | 'oidc' | 'magic_link';
  /** Ready-made label (OIDC may carry the configured provider name). */
  label: string;
}

export default function LoginPanel({
  providers,
  labels,
  callbackURL = '/',
  googleClientId = null,
  locale = 'es',
  note,
}: {
  providers: LoginProvider[];
  labels: LoginLabels;
  /** Same-origin path to open after signing in. */
  callbackURL?: string;
  /** Public Google client ID: with it the official Google button (One Tap) replaces ours. */
  googleClientId?: string | null;
  locale?: string;
  /** Line shown right after the primary button (E1): the invitation note. */
  note?: string;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [showEmail, setShowEmail] = useState(false);
  const [email, setEmail] = useState('');
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);

  async function run(id: string, action: () => Promise<{ error?: unknown } | undefined>) {
    setBusy(id);
    setMessage(null);
    try {
      const result = await action();
      if (result && 'error' in result && result.error) {
        setMessage({ tone: 'error', text: labels.failed });
        setBusy(null);
      }
    } catch {
      setMessage({ tone: 'error', text: labels.failed });
      setBusy(null);
    }
  }

  const primaryId = providers[0]?.id;

  // Official Google button (shows the detected account). If Google does not paint it (script blocked,
  // origin not authorised, no Google session), our own button below stays as the way in.
  const googleRef = useRef<HTMLDivElement>(null);
  const [googlePainted, setGooglePainted] = useState(false);
  const offersGoogle = providers.some((p) => p.id === 'google');
  useEffect(() => {
    const holder = googleRef.current;
    if (!offersGoogle || !holder || !hasGoogleClientId(googleClientId)) return;
    // On a phone our own button (redirect flow) stays: Google's popup button does nothing there.
    if (prefersRedirectSignIn(window.matchMedia?.bind(window))) return;
    let cancelled = false;
    const themeNow = () =>
      document.documentElement.getAttribute('data-theme') ??
      (window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark');
    // One paint per page load. Each paint initialises Google Identity again, and a second
    // initialise leaves Google's fallback button visible next to its iframe (two buttons, seen in
    // pro when the theme script set data-theme right after hydration). The dark button reads well
    // on both themes, so a theme switch does not repaint it.
    import('../../lib/one-tap-client.ts')
      .then(({ renderGoogleButton }) =>
        renderGoogleButton({
          clientId: googleClientId,
          container: holder,
          theme: themeNow(),
          locale,
          callbackURL,
          onError: (key) =>
            setMessage({
              tone: 'error',
              text: key === 'not_allowed' ? labels.notAllowed : labels.failed,
            }),
        }),
      )
      .then((painted) => {
        if (!cancelled) setGooglePainted(painted);
      })
      .catch(() => {
        if (!cancelled) setGooglePainted(false);
      });
    return () => {
      cancelled = true;
    };
  }, [offersGoogle, googleClientId, locale, callbackURL, labels.notAllowed, labels.failed]);

  const nodes = providers.map((provider) => {
    if (provider.id === 'magic_link') {
      return (
        <div key={provider.id} className="flex flex-col gap-3">
          <Button
            type="button"
            variant={primaryId === provider.id ? 'default' : 'outline'}
            className={primaryId === provider.id ? primaryClass : secondaryClass}
            onClick={() => setShowEmail((open) => !open)}
            aria-expanded={showEmail}
          >
            <Mail aria-hidden="true" />
            {provider.label}
          </Button>
          {showEmail && (
            <form
              className="flex flex-col gap-3"
              onSubmit={(event) => {
                event.preventDefault();
                run('magic_link', async () => {
                  const result = await authClient.signIn.magicLink({ email, callbackURL });
                  if (!result.error) {
                    setMessage({ tone: 'ok', text: labels.linkSent });
                    setBusy(null);
                  }
                  return result;
                });
              }}
            >
              <div>
                <Label htmlFor="login-email">{labels.emailLabel}</Label>
                <Input
                  id="login-email"
                  type="email"
                  required
                  autoComplete="email"
                  className="h-12 text-[0.9375rem]"
                  placeholder={labels.emailPlaceholder}
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                />
              </div>
              <Button
                type="submit"
                className="h-12 text-[0.9375rem]"
                disabled={busy === 'magic_link'}
              >
                {labels.sendLink}
              </Button>
            </form>
          )}
        </div>
      );
    }
    const Icon = provider.id === 'github' ? GithubMark : provider.id === 'oidc' ? Building2 : LogIn;
    const ownButton = (
      <Button
        key={provider.id}
        type="button"
        variant={primaryId === provider.id ? 'default' : 'outline'}
        className={primaryId === provider.id ? primaryClass : secondaryClass}
        disabled={busy !== null}
        onClick={() =>
          run(provider.id, () => authClient.signIn.social({ provider: provider.id, callbackURL }))
        }
      >
        <Icon aria-hidden="true" />
        {provider.label}
      </Button>
    );
    if (provider.id !== 'google') return ownButton;
    return (
      <div key={provider.id} className="flex flex-col">
        <div
          ref={googleRef}
          data-testid="google-button"
          // Google's iframe is light: a dark page would give it an opaque white backdrop
          // (mismatched color-scheme), so its container declares light.
          className={googlePainted ? 'flex min-h-11 w-full justify-start' : 'w-full'}
          style={{ colorScheme: 'light' }}
        />
        {!googlePainted && ownButton}
      </div>
    );
  });

  return (
    <div className="flex flex-col gap-[28px]">
      {nodes[0]}
      {note && <p className="text-[12px] text-fg-muted">{note}</p>}
      {nodes.length > 1 && (
        <div className="flex w-full max-w-[420px] flex-col gap-[10px]">{nodes.slice(1)}</div>
      )}
      {message && (
        <p
          role={message.tone === 'error' ? 'alert' : 'status'}
          className={message.tone === 'error' ? 'text-sm text-destructive' : 'text-sm text-ok'}
        >
          {message.text}
        </p>
      )}
    </div>
  );
}
