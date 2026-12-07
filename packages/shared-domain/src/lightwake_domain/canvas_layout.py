# SPDX-License-Identifier: AGPL-3.0-or-later
"""The canvas layout engine: pure geometry, no session, no rows (ADR-008: the canvas is layout only).

One engine for the API, the MCP and the web (they all call `services.canvas.layout_canvas`). It
lays the board out BY CONSTRUCTION, so nothing overlaps:

- every card has a box whose size is *stored* (`estimate_size` gives the size a card renders at;
  the web pins that height), never measured, so the answer does not depend on the zoom;
- cards live in cells of a grid or in a column; a cell is as wide as its widest member and as tall
  as its tallest, so neighbouring cells cannot touch;
- free nodes (notes, references, documents, permits, files, links, voice blocks, locations) are
  satellites of the shot they link to (an edge, or the domain row: its place, its permit, its
  voice) and take room next to that shot; the rest goes to a tidy strip below the board;
- part frames are sized from their content, so every frame contains its shots with padding.

`find_overlaps` checks the guarantee and is what the tests run in every mode.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from enum import StrEnum
import heapq
import math
from typing import NamedTuple


class LayoutMode(StrEnum):
    PARTS = "parts"  # one column per part, shots in order, the parts threaded left to right
    TIME = "time"  # the chain: shots in sequence order, left to right, wrapping into rows
    SITES = "sites"  # shots clustered under their location node
    GRID = "grid"  # every shot in one compact grid
    SELECTION = "selection"  # only the selected nodes, in free space near where they are
    KINDS = "kinds"  # one framed column per node kind (shots, references, notes, sketches...)
    TAGS = "tags"  # one framed column per tag (a node goes to its first tag), «untagged» last


class Within(StrEnum):
    """How the nodes are ordered inside each group of KINDS and TAGS."""

    CODE = "code"  # shots by part and order (their code), the rest by kind and place
    TIME = "time"  # shots by start time, then by code
    AS_IS = "as_is"  # as they lie on the board, top to bottom and left to right


GROUP_ROWS = 6  # a group column holds this many cards, then grows another column
GROUP_BAND_W = 2400  # a row of group columns wraps past this width


SHOT_W, SHOT_H, SHOT_GAP = 220, 224, 24  # the card: 16:9 frame, 2 lines, badge and time (may wrap)
PART_PAD, PART_HEAD, PART_GAP = 20, 64, 72
TOP = LEFT = 40
SAT_GAP = 24  # between a shot and its satellites, and between satellites
BAND_GAP = 96  # between part bands (the compact part label hangs above a frame)
STRIP_GAP = 96  # between the board and the strip of unlinked nodes
STRIP_MIN_W = 1100
CHIP = (260, 56)  # a part frame with no shots inside (modes that do not group by part)
FRAME_KINDS = frozenset({"part", "group"})
EPS = 0.5


class Box(NamedTuple):
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h


def overlap(a: Box, b: Box) -> bool:
    return (
        a.x < b.right - EPS
        and a.right > b.x + EPS
        and a.y < b.bottom - EPS
        and a.bottom > b.y + EPS
    )


def inside(a: Box, frame: Box) -> bool:
    return (
        a.x >= frame.x - EPS
        and a.y >= frame.y - EPS
        and a.right <= frame.right + EPS
        and a.bottom <= frame.bottom + EPS
    )


# ── Sizes: what a card renders at ───────────────────────────────────────────


def _lines(text: str, per_line: int, cap: int) -> int:
    """Wrapped line count of `text` at `per_line` characters, at most `cap` (the card clamps)."""
    n = sum(max(1, math.ceil(len(line) / per_line)) for line in (text or "").split("\n"))
    return max(1, min(cap, n))


def estimate_size(
    kind: str,
    *,
    text: str = "",
    title: str = "",
    excerpt: str = "",
    status: bool = False,
    author: bool = False,
    stored: tuple[float | None, float | None] = (None, None),
) -> tuple[float, float]:
    """Width and height a node of `kind` renders at. Slightly generous: a card clamps its text to
    these line counts, so it never grows past the box the layout reserved for it."""
    sw, sh = stored
    match kind:
        case "shot":
            return SHOT_W, SHOT_H
        case "note":
            return 220, 24 + 24 + 16.5 * _lines(text, 28, 12) + 4
        case "voice_block":
            return 240, 44 + 18 * _lines(text, 28, 8) + (22 if author else 0) + 4
        case "location":
            return 220, 176
        case "document" | "permit":
            h = 24 + 20 + 18 * _lines(title, 28, 2) + 4
            h += 18 if status else 0
            h += 8 + 16.5 * _lines(excerpt, 32, 3) if excerpt else 0
            return 240, h
        case "link":
            return 240, 24 + 16.5 * _lines(title or text, 32, 2) + 24 + 4
        case "file":
            return 220, 64
        case "image":
            return sw or 240, sh or 190
        case "heading":
            return min(800, max(120, 24 * len(text or title))), 48
        case "sketch":
            return sw or 360, sh or 298
        case "part":
            return sw or SHOT_W + 2 * PART_PAD, sh or PART_HEAD + SHOT_H + PART_PAD
        case _:  # view, group and anything else: the stored box, else a roomy default
            return sw or 480, sh or 320


# ── Input and output ────────────────────────────────────────────────────────


@dataclass(slots=True)
class Item:
    id: str
    kind: str
    w: float
    h: float
    x: float = 0.0
    y: float = 0.0
    part: int | None = None  # part order: of a shot, or of a part frame
    order: int = 0  # shot order inside its part
    start_s: float | None = None
    place: str | None = None  # a shot: id of the location NODE it is shot at
    anchor: str | None = None  # a free node: id of the shot node its domain row points at
    fixed: bool = False  # not moved (ghosts of an open proposal): the board goes clear of it
    group: str | None = None  # KINDS/TAGS: the group key of a card, or of a group frame it draws

    @property
    def box(self) -> Box:
        return Box(self.x, self.y, self.w, self.h)


class Edge(NamedTuple):
    a: str
    b: str
    kind: str


@dataclass(slots=True)
class Plan:
    boxes: dict[str, Box] = field(default_factory=dict)
    frames: dict[str, list[str]] = field(default_factory=dict)  # frame id -> the nodes it holds


def part_frame_box(col: int, shots: int) -> tuple[int, int, int, int]:
    """x, y, width and height of the frame of part number `col` (0-based) with `shots` shots, in
    a board with no satellites. The ghosts of a proposal use it to draw where the board will go."""
    x0 = LEFT + col * (SHOT_W + 2 * PART_PAD + PART_GAP)
    height = PART_HEAD + PART_PAD + max(1, shots) * (SHOT_H + SHOT_GAP) - SHOT_GAP
    return x0, TOP, SHOT_W + 2 * PART_PAD, height


def shot_slot(col: int, row: int) -> tuple[int, int]:
    """x and y of the shot in row `row` (0-based) of part column `col`."""
    return part_frame_box(col, 1)[0] + PART_PAD, TOP + PART_HEAD + row * (SHOT_H + SHOT_GAP)


_KIND_RANK = {
    k: i
    for i, k in enumerate(
        (
            "location",
            "permit",
            "document",
            "voice_block",
            "note",
            "image",
            "file",
            "link",
            "sketch",
            "view",
            "group",
            "heading",
        )
    )
}


def _story(i: Item) -> tuple[int, int, str]:
    return (i.part or 0, i.order, i.id)


def _kind_key(i: Item) -> tuple[int, float, float, str]:
    return (_KIND_RANK.get(i.kind, 99), round(i.y), round(i.x), i.id)


# ── Satellites ──────────────────────────────────────────────────────────────


def assign_satellites(
    shots: list[Item], free: list[Item], edges: list[Edge]
) -> tuple[dict[str, list[Item]], list[Item]]:
    """Which shot each free node sits beside, and the free nodes that link to none of them.

    A free node follows an edge to a shot (a reference edge first, then the earliest shot), else
    the shot its domain row points at, else an edge to a free node that already follows a shot.
    """
    by_id = {i.id: i for i in free}
    shot_ids = {s.id: n for n, s in enumerate(sorted(shots, key=_story))}
    nbrs: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for e in edges:
        nbrs[e.a].append((e.b, e.kind))
        nbrs[e.b].append((e.a, e.kind))
    owner: dict[str, str] = {}
    for f in free:
        cands = [(k != "reference", shot_ids[o], o) for o, k in nbrs[f.id] if o in shot_ids]
        if cands:
            owner[f.id] = min(cands)[2]
        elif f.anchor in shot_ids:
            owner[f.id] = f.anchor
    changed = True
    while changed:
        changed = False
        for f in free:
            if f.id in owner:
                continue
            for o, _ in nbrs[f.id]:
                if o in owner and o in by_id:
                    owner[f.id] = owner[o]
                    changed = True
                    break
    sats: dict[str, list[Item]] = defaultdict(list)
    left: list[Item] = []
    for f in sorted(free, key=_kind_key):
        if f.id in owner:
            sats[owner[f.id]].append(f)
        else:
            left.append(f)
    return sats, left


def _stack_h(items: list[Item]) -> float:
    return sum(i.h for i in items) + SAT_GAP * max(0, len(items) - 1)


# ── Building blocks ─────────────────────────────────────────────────────────


def _cols(n: int, cap: int = 8) -> int:
    return max(1, min(n, cap, round(math.sqrt(n * 1.6))))


def _cell_grid(
    shots: list[Item],
    sats: dict[str, list[Item]],
    cols: int,
    x0: float,
    y0: float,
    cell_w: float,
    out: dict[str, Box],
) -> tuple[float, float]:
    """Shots in reading order in a grid of cells, each shot with its satellites stacked under it.
    Returns the width and height used."""
    y = y0
    width = 0.0
    for r in range(0, len(shots), cols):
        row = shots[r : r + cols]
        row_h = 0.0
        for c, shot in enumerate(row):
            x = x0 + c * (cell_w + SHOT_GAP)
            out[shot.id] = Box(x, y, shot.w, shot.h)
            sy = y + shot.h
            for s in sats.get(shot.id, []):
                sy += SAT_GAP
                out[s.id] = Box(x, sy, s.w, s.h)
                sy += s.h
            row_h = max(row_h, sy - y)
        width = max(width, len(row) * (cell_w + SHOT_GAP) - SHOT_GAP)
        y += row_h + SHOT_GAP
    return width, max(0.0, y - SHOT_GAP - y0)


def _cell_w(shots: list[Item], sats: dict[str, list[Item]]) -> float:
    return max([s.w for s in shots] + [i.w for v in sats.values() for i in v] + [SHOT_W])


def _shelf(
    items: list[Item], x0: float, y0: float, width: float, out: dict[str, Box]
) -> tuple[float, float]:
    """Wrapping rows of equal-height shelves. Returns the width and height used."""
    x, y, row_h, used = x0, y0, 0.0, 0.0
    for i in items:
        if x > x0 and x + i.w > x0 + width:
            x, y, row_h = x0, y + row_h + SHOT_GAP, 0.0
        out[i.id] = Box(x, y, i.w, i.h)
        x += i.w + SHOT_GAP
        row_h = max(row_h, i.h)
        used = max(used, x - SHOT_GAP - x0)
    return used, (y + row_h - y0) if items else 0.0


def _bounds(boxes: list[Box]) -> Box | None:
    if not boxes:
        return None
    x, y = min(b.x for b in boxes), min(b.y for b in boxes)
    return Box(x, y, max(b.right for b in boxes) - x, max(b.bottom for b in boxes) - y)


def chain_order(shots: list[Item], edges: list[Edge]) -> list[Item]:
    """Shots in sequence order: the sequence edges are honoured; ties go by time, then by story."""
    ids = {s.id: s for s in shots}
    rank = {s.id: (s.start_s if s.start_s is not None else math.inf, _story(s)) for s in shots}
    succ: dict[str, list[str]] = defaultdict(list)
    indeg = dict.fromkeys(ids, 0)
    seen = set()
    for e in edges:
        if (
            e.kind == "sequence"
            and e.a in ids
            and e.b in ids
            and e.a != e.b
            and (e.a, e.b) not in seen
        ):
            seen.add((e.a, e.b))
            succ[e.a].append(e.b)
            indeg[e.b] += 1
    heap = [(rank[i], i) for i, d in indeg.items() if d == 0]
    heapq.heapify(heap)
    out: list[Item] = []
    done: set[str] = set()
    while heap:
        _, i = heapq.heappop(heap)
        out.append(ids[i])
        done.add(i)
        for j in succ[i]:
            indeg[j] -= 1
            if indeg[j] == 0:
                heapq.heappush(heap, (rank[j], j))
    out.extend(sorted((s for s in shots if s.id not in done), key=lambda s: rank[s.id]))  # cycles
    return out


# ── The modes ───────────────────────────────────────────────────────────────


def _layout_parts(
    shots: list[Item],
    frames: dict[int, Item],
    sats: dict[str, list[Item]],
    oy: float,
    plan: Plan,
) -> tuple[float, float]:
    orders = sorted({s.part or 0 for s in shots} | set(frames))
    x = LEFT
    frame_w = SHOT_W + 2 * PART_PAD
    for order in orders:
        group = sorted((s for s in shots if (s.part or 0) == order), key=_story)
        lane = max([s.w for g in group for s in sats.get(g.id, [])], default=0.0)
        y = oy + PART_HEAD
        held: list[str] = []
        for shot in group:
            mine = sats.get(shot.id, [])
            plan.boxes[shot.id] = Box(x + PART_PAD, y, shot.w, shot.h)
            held.append(shot.id)
            sy = y
            for s in mine:
                plan.boxes[s.id] = Box(x + frame_w + SAT_GAP, sy, s.w, s.h)
                sy += s.h + SAT_GAP
            y += max(shot.h, _stack_h(mine)) + SHOT_GAP
        if not group:
            y += SHOT_H + SHOT_GAP
        frame = frames.get(order)
        if frame is not None:
            plan.boxes[frame.id] = Box(x, oy, frame_w, y - SHOT_GAP + PART_PAD - oy)
            plan.frames[frame.id] = held
        x += frame_w + (SAT_GAP + lane if lane else 0) + PART_GAP
    b = _bounds(list(plan.boxes.values()))
    return (b.right - LEFT, b.bottom - oy) if b else (0.0, 0.0)


def _layout_time(
    shots: list[Item],
    frames: dict[int, Item],
    sats: dict[str, list[Item]],
    edges: list[Edge],
    oy: float,
    plan: Plan,
) -> tuple[float, float]:
    ordered = chain_order(shots, edges)
    orders = sorted({s.part or 0 for s in shots} | set(frames))
    groups = {o: [s for s in ordered if (s.part or 0) == o] for o in orders}
    biggest = max((len(g) for g in groups.values()), default=1)
    cols = (
        math.ceil(biggest / math.ceil(biggest / 8)) if biggest else 1
    )  # a chain reads wide: up to 8 a row
    cell_w = _cell_w(shots, sats)
    frame_w = cols * (cell_w + SHOT_GAP) - SHOT_GAP + 2 * PART_PAD
    y = oy
    for order in orders:
        group = groups[order]
        scratch: dict[str, Box] = {}
        _, gh = _cell_grid(group, sats, cols, LEFT + PART_PAD, y + PART_HEAD, cell_w, scratch)
        plan.boxes.update(scratch)
        height = PART_HEAD + (gh if group else SHOT_H) + PART_PAD
        frame = frames.get(order)
        if frame is not None:
            plan.boxes[frame.id] = Box(LEFT, y, frame_w, height)
            plan.frames[frame.id] = [s.id for s in group]
        y += height + BAND_GAP
    return frame_w, y - BAND_GAP - oy


def _layout_grid(
    shots: list[Item], sats: dict[str, list[Item]], edges: list[Edge], oy: float, plan: Plan
) -> tuple[float, float]:
    ordered = sorted(shots, key=_story)
    return _cell_grid(
        ordered, sats, _cols(len(ordered)), LEFT, oy, _cell_w(ordered, sats), plan.boxes
    )


def _layout_sites(
    shots: list[Item],
    locations: list[Item],
    sats: dict[str, list[Item]],
    oy: float,
    plan: Plan,
) -> tuple[float, float]:
    loc_ids = {loc.id for loc in locations}
    groups: dict[str | None, list[Item]] = defaultdict(list)
    for s in sorted(shots, key=_story):
        groups[s.place if s.place in loc_ids else None].append(s)
    first = {k: _story(v[0]) for k, v in groups.items()}
    heads = sorted(locations, key=lambda loc: (first.get(loc.id, (99_999, 0, "")), loc.id))
    keys: list[str | None] = [h.id for h in heads]
    if None in groups:
        keys.append(None)
    cell_w = _cell_w(shots, sats)
    by_id = {loc.id: loc for loc in locations}
    clusters: list[tuple[float, float, dict[str, Box]]] = []
    for key in keys:
        group = groups.get(key, [])
        boxes: dict[str, Box] = {}
        head = by_id.get(key) if key else None
        y = 0.0
        width = 0.0
        if head is not None:
            boxes[head.id] = Box(0, 0, head.w, head.h)
            y, width = head.h + SAT_GAP, head.w
        gw, gh = _cell_grid(group, sats, min(3, _cols(len(group))), 0, y, cell_w, boxes)
        clusters.append((max(width, gw), y + gh, boxes))
    target = max(1800.0, max((c[0] for c in clusters), default=0.0))
    x, y, row_h, bottom = LEFT, oy, 0.0, oy
    used = 0.0
    for w, h, boxes in clusters:
        if x > LEFT and x + w > LEFT + target:
            x, y, row_h = LEFT, y + row_h + BAND_GAP, 0.0
        for i, b in boxes.items():
            plan.boxes[i] = Box(x + b.x, y + b.y, b.w, b.h)
        x += w + PART_GAP
        row_h = max(row_h, h)
        used = max(used, x - PART_GAP - LEFT)
        bottom = y + row_h
    return used, bottom - oy


def _within_key(within: Within):
    def code(i: Item) -> tuple:
        shot = i.kind == "shot"
        return (0 if shot else 1, *(_story(i) if shot else _kind_key(i)))

    def time(i: Item) -> tuple:
        start = i.start_s if i.start_s is not None else math.inf
        return (0 if i.kind == "shot" else 1, start, *code(i)[1:])

    def as_is(i: Item) -> tuple:
        return (round(i.y), round(i.x), i.id)

    return {Within.CODE: code, Within.TIME: time, Within.AS_IS: as_is}[within]


def _layout_groups(
    groups: list[tuple[str, list[Item]]],
    frames: dict[str, Item],
    within: Within,
    oy: float,
    plan: Plan,
) -> tuple[float, float]:
    """One framed column per group, left to right, wrapping into bands. A group with many cards
    grows more columns inside its frame (GROUP_ROWS cards each)."""
    key = _within_key(within)
    x, y, band_h, used = LEFT, oy, 0.0, 0.0
    for gkey, members in groups:
        ordered = sorted(members, key=key)
        cols = max(1, math.ceil(len(ordered) / GROUP_ROWS))
        cell_w = max([m.w for m in ordered] + [SHOT_W])
        block: dict[str, Box] = {}
        gw, gh = _cell_grid(ordered, {}, cols, 0, 0, cell_w, block)
        frame_w = max(gw, SHOT_W) + 2 * PART_PAD
        frame_h = PART_HEAD + max(gh, SHOT_H / 2) + PART_PAD
        if x > LEFT and x + frame_w > LEFT + GROUP_BAND_W:
            x, y, band_h = LEFT, y + band_h + BAND_GAP, 0.0
        for i, b in block.items():
            plan.boxes[i] = Box(x + PART_PAD + b.x, y + PART_HEAD + b.y, b.w, b.h)
        frame = frames.get(gkey)
        if frame is not None:
            plan.boxes[frame.id] = Box(x, y, frame_w, frame_h)
            plan.frames[frame.id] = [m.id for m in ordered]
        x += frame_w + PART_GAP
        band_h = max(band_h, frame_h)
        used = max(used, x - PART_GAP - LEFT)
    return used, (y + band_h - oy) if groups else 0.0


def group_order(mode: LayoutMode, members: dict[str, list[Item]]) -> list[str]:
    """The order of the group columns: kinds in a fixed order (shots first); tags by how many
    cards they hold, then by name; «untagged» always last."""
    if mode == LayoutMode.KINDS:
        rank = {k: i + 1 for k, i in _KIND_RANK.items()} | {"shot": -1, "image": 0}
        return sorted(members, key=lambda k: (rank.get(k.removeprefix("kind:"), 99), k))
    return sorted(
        members, key=lambda k: (k == UNTAGGED, -len(members[k]), k.removeprefix("tag:"), k)
    )


UNTAGGED = "untagged"


# ── Free space ──────────────────────────────────────────────────────────────


def free_spot(
    w: float,
    h: float,
    obstacles: list[Box],
    near: tuple[float, float] | None = None,
    gap: float = SAT_GAP,
    max_right: float | None = None,
) -> tuple[float, float]:
    """The free top-left for a w x h box nearest to `near`, or in a row under the board.

    Always answers a free spot: the last candidate is below everything."""
    bounds = _bounds(obstacles)
    if bounds is None:
        return (near or (LEFT, TOP))[0], (near or (LEFT, TOP))[1]
    px, py = near or (bounds.x, bounds.bottom + gap * 3)
    xs = {px} | {o.right + gap for o in obstacles} | {o.x - gap - w for o in obstacles}
    ys = {py} | {o.bottom + gap for o in obstacles} | {o.y - gap - h for o in obstacles}
    cands = sorted(
        ((x, y) for x in xs for y in ys),
        key=lambda c: (abs(c[0] - px) + abs(c[1] - py), c[1], c[0]),
    )
    for x, y in cands:
        if max_right is not None and x + w > max_right and x > bounds.x:
            continue
        spot = Box(x, y, w, h)
        if not any(overlap(spot, o) for o in obstacles):
            return x, y
    return px, bounds.bottom + gap * 3  # unreachable in practice: every column is free below


def place_block_in_free_space(
    block: dict[str, Box], obstacles: list[Box], near: tuple[float, float]
) -> dict[str, Box]:
    """Moves a whole arranged block (relative positions kept) to the free spot nearest `near`."""
    b = _bounds(list(block.values()))
    if b is None:
        return block
    x, y = free_spot(b.w, b.h, obstacles, near=near)
    return {i: Box(x + (r.x - b.x), y + (r.y - b.y), r.w, r.h) for i, r in block.items()}


# ── Entry point ─────────────────────────────────────────────────────────────


def plan_layout(
    items: list[Item],
    edges: list[Edge],
    mode: LayoutMode,
    selected: set[str] | None = None,
    within: Within = Within.CODE,
) -> Plan:
    """New boxes for the movable items (width and height included: frames are sized to content).

    `fixed` items stay where they are and the board goes below them. In SELECTION mode only the
    selected items move, as one block placed in the free space nearest to where they were."""
    if mode == LayoutMode.SELECTION:
        return _plan_selection(items, edges, selected or set())
    if mode in (LayoutMode.KINDS, LayoutMode.TAGS):
        return _plan_groups(items, mode, within)
    movable = [i for i in items if not i.fixed]
    fixed = [i for i in items if i.fixed]
    shots = sorted((i for i in movable if i.kind == "shot"), key=_story)
    parts = [i for i in movable if i.kind == "part"]
    by_part_frame = {(p.part or 0): p for p in sorted(parts, key=lambda p: (p.part or 0, p.id))}
    by_part_frame = {k: v for k, v in by_part_frame.items()}
    locations = [i for i in movable if i.kind == "location"] if mode == LayoutMode.SITES else []
    others = [i for i in movable if i.kind not in ("shot", "part") and i not in locations]
    sats, leftover = assign_satellites(shots, others, edges)
    oy = max((f.box.bottom for f in fixed), default=TOP - 120) + 120 if fixed else TOP

    plan = Plan()
    grouped = mode in (LayoutMode.PARTS, LayoutMode.TIME)
    match mode:
        case LayoutMode.PARTS:
            width, _ = _layout_parts(shots, by_part_frame, sats, oy, plan)
        case LayoutMode.TIME:
            width, _ = _layout_time(shots, by_part_frame, sats, edges, oy, plan)
        case LayoutMode.SITES:
            width, _ = _layout_sites(shots, locations, sats, oy, plan)
        case _:
            width, _ = _layout_grid(shots, sats, edges, oy, plan)
    strip = ([] if grouped else sorted(parts, key=lambda p: (p.part or 0, p.id))) + leftover
    for p in strip:
        if p.kind == "part":
            p.w, p.h = CHIP
    ys = _bounds(list(plan.boxes.values()))
    y0 = (ys.bottom + STRIP_GAP) if ys else oy
    _shelf(strip, LEFT, y0, max(STRIP_MIN_W, width), plan.boxes)
    return plan


def _plan_groups(items: list[Item], mode: LayoutMode, within: Within) -> Plan:
    """KINDS and TAGS: every card in the column of its group (`Item.group`), each column inside the
    group frame that draws it (a `group` item whose `group` is that key). Part frames and frames
    drawn by hand go to the strip below, as in the modes that do not group by part."""
    movable = [i for i in items if not i.fixed]
    fixed = [i for i in items if i.fixed]
    frames = {i.group: i for i in movable if i.kind == "group" and i.group}
    cards = [i for i in movable if i.kind not in FRAME_KINDS]
    members: dict[str, list[Item]] = defaultdict(list)
    for c in cards:
        members[c.group or UNTAGGED].append(c)
    oy = max((f.box.bottom for f in fixed), default=TOP - 120) + 120 if fixed else TOP
    plan = Plan()
    groups = [(k, members[k]) for k in group_order(mode, members)]
    width, _ = _layout_groups(groups, frames, within, oy, plan)
    strip = sorted(
        (i for i in movable if i.kind in FRAME_KINDS and i.id not in plan.boxes),
        key=lambda f: (f.kind != "part", f.part or 0, f.id),
    )
    for f in strip:
        if f.kind == "part" or f.group:
            f.w, f.h = CHIP
    ys = _bounds(list(plan.boxes.values()))
    _shelf(strip, LEFT, (ys.bottom + STRIP_GAP) if ys else oy, max(STRIP_MIN_W, width), plan.boxes)
    return plan


def _plan_selection(items: list[Item], edges: list[Edge], selected: set[str]) -> Plan:
    frames = [i.box for i in items if i.kind in FRAME_KINDS and i.id not in selected]
    # a shot inside a part frame belongs to it: the part layout orders it, not a selection
    chosen = [
        i
        for i in items
        if i.id in selected
        and not i.fixed
        and i.kind not in FRAME_KINDS
        and not (i.kind == "shot" and any(inside(i.box, f) for f in frames))
    ]
    rest = [i.box for i in items if i.id not in {c.id for c in chosen}]
    plan = Plan()
    if not chosen:
        return plan
    shots = chain_order([i for i in chosen if i.kind == "shot"], edges)
    others = [i for i in chosen if i.kind != "shot"]
    sats, leftover = assign_satellites(shots, others, edges)
    block: dict[str, Box] = {}
    width, height = _cell_grid(shots, sats, _cols(len(shots)), 0, 0, _cell_w(shots, sats), block)
    _shelf(leftover, 0, height + (SHOT_GAP * 2 if shots else 0), max(480.0, width), block)
    origin = _bounds([i.box for i in chosen])
    near = (origin.x, origin.y) if origin else (LEFT, TOP)
    plan.boxes = place_block_in_free_space(block, rest, near)
    return plan


# ── The guarantee, as a check ───────────────────────────────────────────────


def find_overlaps(boxes: dict[str, Box], frames: dict[str, list[str]]) -> list[tuple[str, str]]:
    """Pairs of boxes that intersect. A frame (a key of `frames`) may hold cards lying fully inside
    it, and the nodes listed for it must be inside; nothing else may touch anything."""
    out: list[tuple[str, str]] = []
    ids = sorted(boxes, key=lambda i: (boxes[i].y, boxes[i].x, i))
    for n, a in enumerate(ids):
        for b in ids[n + 1 :]:
            if boxes[b].y >= boxes[a].bottom:
                break  # sorted by y: nothing further down can touch `a`
            if not overlap(boxes[a], boxes[b]):
                continue
            if (a in frames and inside(boxes[b], boxes[a])) or (
                b in frames and inside(boxes[a], boxes[b])
            ):
                continue  # a frame may hold cards (its shots, and their satellites)
            out.append((a, b))
    out.extend(
        (f, c)
        for f, children in frames.items()
        for c in children
        if f in boxes and c in boxes and not inside(boxes[c], boxes[f])
    )
    return out
