# The browser clipper (`apps/clipper`)

A Chrome and Firefox extension that sends the page you are on, an image or a text selection to the
**References** of your Lightwake instance, optionally into a project or a shot. It is the browser
client of the capture contract ([ADR-044](adr/ADR-044-contrato-de-captura-clipper-y-movil.md)); the
mobile app uses the same contract.

It is **not published to any store**. You build it and load it unpacked.

## What it does

- **Toolbar button** (or `Ctrl+Shift+S` / `Cmd+Shift+S` to open it; press it again inside the window
  to save): three tabs, **Page** (link and title, and the page's preview image, `og:image`, which
  the extension itself downloads and uploads with the link, because the server never fetches
  images, ADR-044; when the image cannot be read the page is saved as a link), **Image** (a
  screenshot of the visible tab, or the image you right-clicked) and **Selection** (the selected text, kept as a quote), a destination picker
  (inbox, project, or one shot) and an optional note.
- **Right-click** an image or a selected text and choose *Save to Lightwake*: the window opens with
  that image or text already chosen.
- **Language**: Spanish or English, from the browser language (Spanish by default).
- **Theme**: light or dark, from the system, with the tokens of [DESIGN.md](../DESIGN.md).
- It never fills in the author or the licence: the confirmation says they are still to be set from
  the library.
- **Undo**: the confirmation has *Undo* for 30 minutes after a capture that created a reference
  (not for one that found it already saved). It takes the reference out of the library and goes back
  to the form, to save it somewhere else.
- **Account button**: the person's initials (their name in the workspace), or a person icon when the
  instance has no name for them.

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
   instance (`studio.lightwake.app` by default: the studio origin, not the `lightwake.app` landing);
   click it to type another one, for example your own server's. It must be `https://` (plain `http://` only for `localhost` and `127.0.0.1`).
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
| `/api/v1/captures`, `/api/v1/captures/targets`, `/api/v1/captures/me` and `DELETE /api/v1/captures/{reference}` | the API (the proxy strips `/api`) |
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
  still fails, use the screenshot. The page's preview image is tried from the extension (it works
  when the image host allows it, CORS) and then from inside the page (it works when the image is on
  the site's own origin); no permission is asked for it, and if neither works the page is saved as
  a link.
- A page saved again with the same preview image is the same reference; two pages that share a
  preview image (a site's generic one) are two references. A new quote or note on a page that was
  already saved is added to that reference's note.
- After 30 minutes *Undo* is refused: delete the reference from the library.
- The shortcut can be changed at `chrome://extensions/shortcuts`. Firefox keeps `Ctrl+Shift+S` for
  its screenshot tool, so there the toolbar button or a shortcut you set is the way in.
- **Tested in real browsers** (2 Dec 2026), unpacked, against a local instance (API, MCP and a
  one-origin proxy with the `Caddyfile` rules) and a seeded editor: Chromium 159 (Chrome for
  Testing) and Firefox 161. Sign-in through the tab (the redirect watch of ADR-044 works in both),
  page with its preview image, image, tab screenshot, selection, duplicates, *Undo* and the
  initials. Two things were found and fixed: Chrome reports the redirect twice and the code was
  exchanged twice (the server then revokes the grant), and Firefox refused the permission for an
  instance with a port. Not exercised by the automation, to check by hand once: Chrome's own
  permission prompt (the test build had the hosts granted at install) and, in Chrome, the toolbar
  click (the screenshot needs the `activeTab` that only a real click gives; in Firefox it was a real
  toolbar click).
- Store packaging (`pnpm run zip`), listing text and Firefox's data-collection declaration are not
  done on purpose.
