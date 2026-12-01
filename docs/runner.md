# The Mac runner (`lightwake-local`)

The runner is the only piece that touches DaVinci Resolve, ffmpeg and the camera media. It runs on
the Mac that has the cards and Resolve, never on the server. It does three jobs:

| Command | What it does |
| --- | --- |
| `rushes` | Takes one still of each take in a card folder and uploads **only the stills** (the video never leaves the Mac). |
| `conform` | Builds the montage timeline in DaVinci Resolve from a conform package. |
| `resolve` | Builds the animatic in DaVinci Resolve from an export package (steps 1-9, README 9.2). |

Every command is a **dry run** unless you add `--execute`: it prints what it would do and writes or
uploads nothing.

You do not install anything from PyPI or a git remote. **Your own Lightwake serves the runner** as a
wheel index at `https://<your-host>/runner/simple/`, and [uv](https://docs.astral.sh/uv/) runs it. The
web app shows the exact commands with your host and project filled in (Montage, Export, Animatic).

## 1. Install uv (once)

Open Terminal and run one of:

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
brew install uv
```

You do not need Python: the runner needs Python >= 3.15 and uv downloads a managed one by itself the
first time. `rushes` also needs `ffmpeg` (`brew install ffmpeg`); `conform` and `resolve` need DaVinci
Resolve open, with external scripting enabled.

## 2. Connect the Mac (once)

1. In the web app, open **Cuenta > Tokens del MCP** and create a token (for example "Mac"). Copy it: it is shown once.
2. Run, with your host:

   ```sh
   uvx --index https://<your-host>/runner/simple/ lightwake-local@latest login --server https://<your-host>
   ```

3. Paste the token at the prompt. Nothing is echoed. The runner checks it against the server and, only
   if it works, saves the address and the token to

   - macOS: `~/Library/Application Support/lightwake/runner.json`
   - elsewhere: `$XDG_CONFIG_HOME/lightwake/runner.json` (default `~/.config/lightwake/runner.json`)

   The file is created with mode `600` inside a `700` folder.

The token is never a command-line flag (it would land in your shell history and in `ps`). For a
non-interactive run, set `LIGHTWAKE_TOKEN` for that one command. `lightwake-local logout` forgets the
saved connection; revoke the token in Cuenta > Tokens del MCP to cut access from the server side.

What the token can do: it acts with **your role**, but the API accepts it only on `/v1/runner/*` (the
runner's own endpoints) and on the read-only download of an asset. It cannot reach the rest of the API
and cannot create other tokens. Revoking it takes effect on the next call.

Precedence for the connection: command-line flag (`--api-url`), then environment
(`LIGHTWAKE_API_URL`, `LOCAL_RUNNER_TOKEN` or `LIGHTWAKE_TOKEN`), then the saved file. The API base
saved by `login` is `<server>/api`, as the reverse proxy serves it.

## 3. Run it

Rushes (stills of the takes on a card):

```sh
uvx --index https://<your-host>/runner/simple/ lightwake-local@latest rushes --project <slug> --execute --folder <card-folder>
```

Conform and animatic packages are prepared in the web app (Montage > "Preparar conformado",
Export > Animatic), which then shows:

```sh
uvx --index https://<your-host>/runner/simple/ lightwake-local@latest conform --package <id> --execute
uvx --index https://<your-host>/runner/simple/ lightwake-local@latest resolve --package <id> --execute
```

`@latest` makes uvx check your instance on every run, so the Mac never keeps an older runner than the
one the platform serves. Without it uvx reuses the environment it built the first time.

### Where is the card folder?

Plug in the card (or the camera over USB). It appears in Finder under **Locations**, and its folder is
`/Volumes/<CARD_NAME>`. The clips are usually in `DCIM/...` (Nikon and most cameras, DJI drones, Osmo and
Action) or in `PRIVATE/M4ROOT/CLIP` (Sony). Tip: type the command up to `--folder ` and **drag the folder
from Finder onto the Terminal window**: its path is pasted for you (quoted if it has spaces).

### What `--execute` does

- `rushes`: without it, the runner scans the folder and says how many takes it found, nothing else. With it,
  it runs ffprobe, takes a still per take with ffmpeg in `./lightwake-work` and uploads the stills.
- `conform` / `resolve`: without it, prints the plan; with it, drives Resolve and (for `resolve`) reports
  back to the package page and uploads the reference mix (`reference.mp3`, step 9) to
  `PUT /v1/runner/packages/<id>/mix`. The server keeps it as an asset of kind `mix` of the project (one new
  asset per package, nothing is replaced; the Sound screen plays the latest). It is only uploaded when step 9
  ran in that run, and never in a dry run.

## How it is built and served

- `apps/local` is a normal Python package with a `lightwake-local` console script. Its only runtime
  dependencies are `httpx` and `pydantic` (`lightwake-domain` is a dev-only dependency: the runner does
  not import it).
- `apps/web/Dockerfile` has a stage `runner-wheels` that builds the wheel (`uv build --wheel --no-sources`)
  stamped with a build-time `.post<epoch>` release (uv caches a wheel by version, so a rebuilt runner needs a
  new version to be picked up) and writes the PEP 503 index with `scripts/build_runner_index.py`. The result
  lands in `dist/client/runner/simple/`, which the web server serves as static files (public, no sign-in:
  the code is AGPL and holds no secrets). `/runner/simple/<anything else>` answers a plain 404 so uv falls
  through to PyPI for `httpx` and `pydantic`.
- No gateway or proxy change is needed: `/` already goes to the web app (Caddyfile and the HTTPRoute).
- A change under `apps/local` releases `web` (`release.toml`).
- A self-hosted instance served over plain `http://` cannot use `login` against a remote host (the runner
  refuses to send a token over http except to localhost).

## Troubleshooting

- `error: the server did not accept that token`: create a new one in Cuenta > Tokens del MCP and paste it whole
  (it starts with `rdj_`).
- `not connected`: run `login` first.
- uv cannot find Python 3.15: run the command again with network access, uv downloads it; or
  `uv python install 3.15`.

## Resolve API behaviour (measured)

`RealResolve` was run end to end against DaVinci Resolve Studio 21.2 (animatic package, montage,
conform and `rushes --resolve`). What the scripting API really does, and what the adapter does about
it (`FakeResolve` models the same rules; `apps/local/tests/test_real_resolve.py`, opt-in with
`LIGHTWAKE_REAL_RESOLVE=1`, checks the real API against the numbers the fake uses):

| Behaviour | Consequence in the runner |
| --- | --- |
| `AppendToTimeline` `endFrame` is **exclusive** (0..49 = 49 frames). | `plan.end_frame` is `start + n`. The old `- 1` made every clip one frame short. |
| Source frames count in the clip's own rate; Resolve converts to timeline frames rounding **down** (30 fps on 25: 29 -> 24, 30 -> 25; never under 1). | `plan.source_frames_for` rounds the span up. The animatic converts in the adapter (it can read the clip's `FPS`); conform probes and passes `source_fps`. |
| Audio files count frames at the rate in their `FPS` property (the project's rate when imported), not the timeline's. | Converted like video, so a 30 fps animatic in a 25 fps project keeps its 2 s as 2 s. |
| A clip that overlaps one on the same track loses its head; one fully inside another is dropped (the returned item is dead: `GetStart()` is `None`). Stills ignore `endFrame`. | V1 clips are placed for the shot only (the 2 s tail is a source handle). `plan.spread_overlaps` moves overlapping clips (punch-ins, effects) to A6/A7/V3. The adapter raises if Resolve drops a clip and the runner warns when a clip lands elsewhere than planned. |
| `trackIndex` of a track that does not exist silently clamps to track 1. | `name_tracks` creates every track first. |
| `AddTrack("audio")` is mono. | Asked as `{"audioType": "stereo"}`. |
| `AddSubFolder` switches the current folder; `ImportMedia` imports into it; importing a path twice duplicates the clip. | Media is filed with `SetCurrentFolder`, the pool is searched first, so a re-run reuses clips. |
| `CreateEmptyTimeline` returns `None` for a taken name. | A re-run builds `Animatic v1 (2)`; nothing is replaced. |
| `Project.SetSetting("timelineFrameRate")` fails once the project has a timeline; `timeline.SetSetting` after `useCustomSettings=1` works. The start frame follows the rate (01:00:00:00). | The adapter checks the rate it got and falls back to custom settings, or fails. |
| Timeline markers: frame 0 is the first frame of the timeline; a frame that already has a marker (or an unknown colour) returns `False`. | Markers use relative frames; a taken frame moves to the next free one (up to 24). |
| Clip markers (`rushes --resolve`): frames are relative to the clip start, not its timecode. Timelines in the pool have no `File Path`. | `read_clip_markers` skips them and reads the open project (it never loads one). |
| `TimelineItem.SetLUT` only takes LUTs inside Resolve's LUT folder. | Others are copied to `<LUT folder>/Lightwake/<hash>-<name>` (override the folder with `RESOLVE_LUT_DIR`) and the list is refreshed. |
| Switching projects (`LoadProject`) closes the open one; whether unsaved changes survive was **not measured**. | `ensure_project` refuses when another named project is open (the target and `Untitled Project` are fine) and asks you to save and close it. |

Two more things seen on the way: `rushes --folder` now stores absolute paths (conform reads them from
any directory), and a marker name such as `2.1 wide` gives its shot code (it used to be treated as a
file name).

Run the real tests with Resolve open on `Untitled Project` (the runner will not switch away from another open project), external scripting on, and:

```sh
LIGHTWAKE_REAL_RESOLVE=1 uv run pytest apps/local/tests/test_real_resolve.py
```

They create `lightwake-pytest-<epoch>` and delete only that project.
