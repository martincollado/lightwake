# @lightwake/canvas-ui

The project canvas (README ADR-008, ADR-009, ADR-019, §6.3): React 19 + `@xyflow/react` 13.
A **layout layer**: nodes reference domain rows, they never own them. The component does no
`fetch`; the host injects a `CanvasApi`. License: AGPL-3.0-or-later.

```tsx
import { ProjectCanvas } from "@lightwake/canvas-ui";
import "@lightwake/canvas-ui/style.css"; // built CSS (no Tailwind preflight included)

<ProjectCanvas
  api={api}                      // CanvasApi (below)
  locale="es"                    // "es" | "en"
  messages={myMessages}          // optional; defaults to the exported es/en catalogue
  getAssetUrl={(id) => `/api/assets/${id}/content`}   // keep it referentially stable
  onGenerateFrames={(codes) => openCostDialog(codes)} // host owns the cost confirmation
  onDropFiles={(files, pos) => upload(files, pos)}
  onConvertNoteToShot={(nodeId, text) => createShot(text)}
  onNewShot={(pos) => createShot(pos)}
  onOpenShot={(code) => navigate(`/shots/${code}`)}
  onShowMap={(codes) => ...} onOrderBySun={(codes) => ...} onGuideWithThese={(codes) => ...}
/>
```

The parent must give the canvas a height (`h-full`/fixed). The host theme must define the CSS
variables `--bg --surface --surface-2 --fg --fg-muted --border --control-border --primary
--primary-fg --accent --accent-soft --ok --info --warn --destructive --radius --radius-sm
--font-display --font-text --font-mono` (DESIGN.md §2). `tokens.css` is a copy for the demo only.
React Flow 13 detects `data-theme` / `dark` class itself.

## `CanvasApi`

| Method | Notes |
|---|---|
| `getCanvas(name?)` | returns `CanvasView` (`canvas`, `nodes`, `edges`) |
| `placeNodes(nodes)` / `addEdges(edges)` | used by note, group and connect tools |
| `moveNodes([{id,x,y}])` | **debounced (400 ms, `moveDebounceMs`) and batched**: one call per drag burst, latest position per node |
| `removeNode(id)` | canvas only; must never delete the domain row |
| `removeEdge(id)` | removes the edge only (selected edge shows a × next to its label); never nodes |
| `layout("parts"\|"sites"\|"time")` | server side; `computeLayout(view, mode)` (dagre) is exported if the host wants a client-side one |
| `ask(request, {kind:"board"} \| {kind:"selection", ids})` | returns a `Proposal` |
| `acceptProposal(id, only?)` | `only` = indexes into `proposal.changes`; the UI never includes paid ones |
| `discardProposal(id)` | |
| `subscribe(onEvent)` | SSE bridge; events: `canvas_changed`, `proposal_ready`, `proposal_closed`; returns unsubscribe |

After every write the canvas re-fetches with `getCanvas`, so the server stays the source of truth.

## Behaviour

- **Nodes**: shot (frame, code chip, reality badge with icon + label + colour, time), part
  (dashed group), voice block, location, document/permit, note (with «Convert to shot»), image,
  file, link, heading, sketch (drawn with a pen, see below), and live views (`kind:"view"`: storyboard strip, shoot
  board by `shoot_status`, compare locations, call sheet) painted from `content`.
- **Sketch** (`kind:"sketch"`, `src/nodes/SketchNode.tsx`, `src/sketch/`): strokes live in
  `content` (`{v:1, h, title, strokes:[{c, w, p:[x,y,pressure,...]}]}`, see
  `lightwake_domain.sketch`), painted as SVG with `perfect-freehand`. The host opts in to drawing by
  implementing `CanvasApi.saveSketch` (PUT of the whole drawing). Tablet first: pointer events with
  pressure, coalesced and predicted samples, the live stroke on its own path per animation frame,
  save debounced after the stroke ends and flushed on Done, Esc and unmount. With a pen around,
  touch pans and zooms the canvas instead of drawing (palm rejection). On a phone (under 768 px with a
  finger) the editor takes the whole screen (Pen M99a-c): header with close, title and Export (a bottom
  sheet), the page, and a two-row bottom bar; a second finger is ignored while a stroke is drawn. Esc leaves the editor and nothing else.
- **Ghost nodes**: `proposal != null` → dashed accent border, accent-soft fill, PROPOSAL label;
  not draggable/connectable/deletable until accepted.
- **Edges** (DESIGN.md §6 "Aristas del lienzo"): custom `ShotEdge` (`edgeTypes.rj`), smooth bezier
  (curvature 0.4) right-to-left, or top/bottom when the target is behind/stacked (`chooseSides`), drawn
  below the cards; 1.5 px, 2.5 px on hover/selection; open chevron only on sequence/free/inspires; colours
  from tokens (reference is the fixed `#B48CFF`, dashed 2/4; inspires `info` 6/4; alternative 1/5 dots);
  ghost edges accent 6/4 animated at 60 % (static under `prefers-reduced-motion`); selecting a node turns
  its edges accent and dims the rest to 25 %; hovering an edge rings both endpoints; label pill (i18n kind
  name, or the note on free edges) on hover/selection; parallel edges offset 12 px; handles are 8 px dots
  shown on node hover in the connect tool; the drag line is the same bezier, accent, dashed.
- **Semantic zoom**: below zoom 0.45 (`COMPACT_ZOOM`) shot cards become compact blocks (code + reality stripe).
- **Toolbar**: select, hand, note, new shot, connect, zoom %, fit view, minimap toggle, jump-to-part, layout.
- **Ask the canvas** (⌘K / Ctrl+K): context chip (whole board / N selected), proposal panel with
  summary, criteria, change checkboxes. **Paid changes are unchecked, disabled, labelled with their
  cost and never sent** to `acceptProposal`.
- **Batch bar** (≥ 2 shots selected): map, by sun, group, check reality (calls `api.ask`), generate N
  frames (`onGenerateFrames`), guide with these, remove from canvas («never deletes the shots»).
  Actions without a host handler are shown disabled.
- **Drop files** → `onDropFiles(files, flowPosition)`.
- All copy comes from `Messages` (typed; `es` and `en` exported, same keys, checked by a test).

### Content shapes (assumption to confirm with the API)

`content` is `string | object | null`. Text kinds (note, heading, link, image) use a string (or
`{url,title}`, `{asset,caption}`). Others: location `{name, reality?, sun?, map_asset?}`;
document/permit `{title, excerpt?, status?}`; view `{view:"storyboard"|"board"|"compare"|"callsheet", ...}`
(see `ViewContent` in `src/types.ts`). Part frames are non-interactive backdrops (so marquee selection over a part selects its shots; use
`layout` to rearrange). The proposal panel opens when `ask` returns or on a `proposal_ready` event; after
a page reload the host must re-emit `proposal_ready` for a pending proposal on `subscribe`, otherwise its
ghost nodes stay visible without a panel. `canvas.viewport` is honoured on first load (else fit view).
Part groups sit behind their shots (not React Flow parent
nodes), so moving a part does not move its shots.

## Consumption (apps/web)

One pnpm workspace at the repo root (`pnpm-workspace.yaml`, one `pnpm-lock.yaml`). `apps/web` depends on
`"@lightwake/canvas-ui": "workspace:*"` and consumes the **source** through the `source` export condition
(`vite.resolve.conditions` in `astro.config.ts`, `customConditions` in its tsconfig): no prebuild in dev,
test or the web build. `import "@lightwake/canvas-ui/style.css"` resolves to `src/styles.css` the same way.
Without the condition the exports fall back to `dist` (`pnpm build`).

## Scripts

`pnpm build` (vite lib + `tsc` declarations into `dist/types`), `pnpm test` (vitest),
`pnpm typecheck`, `pnpm lint` (biome), `pnpm dev` (demo at `demo/`, in-memory `FakeCanvasApi`
over `fixtures/example/planos.json`).

Tailwind: classes use `var(--token)` arbitrary values. The built `style.css` already contains the
used utilities, so the host does not need to scan this package. If the host prefers its own
Tailwind build, add `@source "../node_modules/@lightwake/canvas-ui/src"`.
Declare the layer order once in the host CSS: `@layer theme, base, xyflow, components, utilities;`.

## Dependency licenses (all AGPL-compatible)

`@xyflow/react` MIT · `@dagrejs/dagre` MIT · `lucide-react` ISC · React MIT; dev: Vite, Vitest,
Testing Library, Tailwind, jsdom MIT, Biome MIT/Apache-2.0, TypeScript Apache-2.0. No tldraw.
dagre was chosen over elkjs: elkjs is EPL-2.0 and its compatibility with AGPL-3.0 was not verified.
