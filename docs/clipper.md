# The browser clipper (`apps/clipper`)

A Chrome and Firefox extension that sends the page you are on, an image or a text selection to the
**References** of your Lightwake instance, optionally into a project or a shot. It is the browser
client of the capture contract ([ADR-044](adr/ADR-044-contrato-de-captura-clipper-y-movil.md)); the
mobile app uses the same contract.

It is **not published to any store**. You build it and load it unpacked.

## What it does

- **Toolbar button** (or `Ctrl+Shift+S` / `Cmd+Shift+S` to open it; press it again inside the window
  to save): three tabs, **Page** (link and title; the page's preview image is only
  shown, it is not uploaded, because the server never fetches images, ADR-044), **Image** (a
  screenshot of the visible tab, or the image you right-clicked) and **Selection** (the selected text, kept as a quote), a destination picker
  (inbox, project, or one shot) and an optional note.
- **Right-click** an image or a selected text and choose *Save to Lightwake*: the window opens with
  that image or text already chosen.
- **Language**: Spanish or English, from the browser language (Spanish by default).
- **Theme**: light or dark, from the system, with the tokens of [DESIGN.md](../DESIGN.md).
- It never fills in the author or the licence: the confirmation says they are still to be set from
  the library.

## Build and load it

You need Node 26+ and pnpm 11 (the repository's own versions).

```sh
pnpm install            # once, from the repository root
cd apps/clipper
pnpm run build          # Chrome and other Chromium browsers -> .output/chrome-mv3
pnpm run build:firefox  # Firefox 128+                     -> .output/firefox-mv3
```

Chrome, Edge, Brave: open `chrome://extensions`, switch on *Developer mode*, *Load unpacked* and pick
`apps/clipper/.output/chrome-mv3`.

Firefox: open `about:debugging#/runtime/this-firefox`, *Load Temporary Add-on* and pick
`apps/clipper/.output/firefox-mv3/manifest.json`. A temporary add-on goes away when Firefox closes.

For development, `pnpm run dev` (Chromium) and `pnpm run dev:firefox` open a browser with the
extension loaded and rebuild on every change.

Checks (they also run in CI, in the web job, and in `task verify`):

```sh
pnpm run lint:check && pnpm run typecheck && pnpm run test && pnpm run build
```

## Connect it to your instance

1. Click the toolbar button. The first screen says **Connect**. The address under the button is the
   instance (`lightwake.app` by default); click it to type another one, for example your own
   server's. It must be `https://` (plain `http://` only for `localhost` and `127.0.0.1`).
2. Click **Connect**. The browser asks for permission to talk to that address; that is the only
   permission the extension asks for besides the ones listed in the manifest. A normal tab opens on
   Lightwake. If you are already signed in you only see the consent screen; accept it and the tab
   closes by itself. The extension asks only for the `lightwake:capture` scope, which can save
   references and nothing else, and only owners and editors get it.
3. Open the window again: it is ready.

The sign-in is OAuth 2.1 with PKCE (S256) as a public client: the extension registers itself with
the instance, and keeps in the browser's extension storage (never synced to your account) the client
id and a refresh token that rotates on every use. Access tokens last 15 minutes. To sign out use the
person icon in the window (**Disconnect** also revokes the token at the server); if you do not use
the extension for 30 days you are asked to connect again.

### What the instance must serve

The extension talks to **one origin** and expects what `deploy/Caddyfile` sets up there:

| Path | Served by |
| --- | --- |
| `/.well-known/oauth-authorization-server`, `/oauth/*` | the MCP app (authorization server) |
| `/api/v1/captures` and `/api/v1/captures/targets` | the API (the proxy strips `/api`) |
| `/referencias` | the web app (the *Open in Lightwake* button) |

The API must have `MCP_PUBLIC_URL` and `MCP_JWT_SECRET` set (the same as the MCP), see
[configuration.md](configuration.md). The plain development stack of `docker-compose.yml` (web on
4321, API on 8100, MCP on 8101) is **not** one origin, so the clipper cannot talk to it; use a
deployed instance or `deploy/compose.yml`.

## Layout

```
apps/clipper
  entrypoints/background   the only owner of tokens, token renewal and uploads
  entrypoints/popup        the window (a view: it sends requests to the background)
  src/lib                  OAuth/PKCE, token lifecycle, capture API client, picker, i18n catalogue
  public/_locales          the manifest's own strings (name, description)
  tests                    vitest: logic with fetch and storage injected, and the real background
                           worker against WXT's fake browser and a fake instance
```

All visible text is in `src/lib/i18n/es.ts` and `en.ts` (a language short of a key is a type error).
The icons are generated by `design/brand/arco/iconos.py`.

## Limits and known gaps

- **Images need to be readable.** The server accepts JPEG, PNG and WebP (decided by the first bytes,
  up to 25 MiB). GIF, AVIF and SVG are redrawn as PNG. A right-clicked image on another site can be
  read only if that site allows it or you grant the extension that site (a button appears); if it
  still fails, use the screenshot.
- There is no *Undo* after saving: the contract has no delete for captures. Delete the reference
  from the library.
- The shortcut can be changed at `chrome://extensions/shortcuts`. Firefox keeps `Ctrl+Shift+S` for
  its screenshot tool, so there the toolbar button or a shortcut you set is the way in.
- The account menu has no name or avatar: the capture token carries no identity beyond its subject,
  and the capture API has no "who am I".
- It has been exercised against a fake instance and a fake browser (the tests), not yet in a real
  browser against a real instance: the sign-in watches the redirect of the tab (ADR-044 marks that
  step as unverified) and needs a first real run once the capture API is deployed.
- Store packaging (`pnpm run zip`), listing text and Firefox's data-collection declaration are not
  done on purpose.
