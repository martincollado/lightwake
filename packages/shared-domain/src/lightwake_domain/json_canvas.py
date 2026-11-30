# SPDX-License-Identifier: AGPL-3.0-or-later
"""JSON Canvas 1.0 (https://jsoncanvas.org/spec/1.0/, MIT) from a canvas view. Pure and sync.

The canvas stays layout only (ADR-008): this is a one-way copy for Obsidian and other readers, the
domain rows remain the source of truth. Mapping: parts and groups become `group` nodes (the spec has
no parent link, a group contains what lies inside its box), shots and other domain cards become
`text` nodes in Markdown, links become `link`, images and files `file` nodes. Ghost nodes (pending
AI proposals) are left out. Geometry is rounded to integers, as the spec requires.
"""

from collections.abc import Mapping
from typing import Any

from lightwake_domain.sketch import sketch_summary

# Defaults for nodes the canvas stores without a size; they match the layout of
# `services.canvas.layout_by_parts` (SHOT_W, SHOT_H) so a laid-out shot stays inside its part.
DEFAULT_SIZE = (220, 200)
NOTE_SIZE = (220, 120)

# canvasColor presets: "1" red, "2" orange, "3" yellow, "4" green, "5" cyan, "6" purple.
REALITY_COLOR = {"safe": "4", "permit": "3", "to_check": "2", "changed": "1"}
EDGE_COLOR = {"inspires": "6", "alternative": "2", "reference": "5"}

_LABELS = {
    "es": {
        "reality": "Realidad",
        "safe": "seguro",
        "permit": "requiere permiso",
        "to_check": "por comprobar",
        "changed": "cambiado",
        "sequence": "secuencia",
        "inspires": "inspira",
        "alternative": "alternativa",
        "reference": "referencia",
        "view": "Vista en vivo",
        "sketch": "Boceto",
        "status": "Estado",
    },
    "en": {
        "reality": "Reality",
        "safe": "safe",
        "permit": "needs a permit",
        "to_check": "to check",
        "changed": "changed",
        "sequence": "sequence",
        "inspires": "inspires",
        "alternative": "alternative",
        "reference": "reference",
        "view": "Live view",
        "sketch": "Sketch",
        "status": "Status",
    },
}


def _int(value: Any, default: int) -> int:
    return default if value is None else round(float(value))


def _text(value: Any) -> str:
    """Plain text of a free node: the string itself, or `text`/`title`/`name` of an object."""
    if isinstance(value, dict):
        value = next((value[k] for k in ("text", "title", "name") if value.get(k)), "")
    return value.strip() if isinstance(value, str) else ""


def _asset_id(content: Any) -> str | None:
    if isinstance(content, str):
        return content or None
    if isinstance(content, dict) and isinstance(content.get("asset"), str):
        return content["asset"] or None
    return None


def asset_ids(view: Mapping[str, Any]) -> set[str]:
    """Assets the export will point at (images, files and shot frames), to resolve their names."""
    out: set[str] = set()
    for n in view.get("nodes", []):
        if n.get("proposal"):
            continue
        if n["kind"] in ("image", "file"):
            if a := _asset_id(n.get("content")):
                out.add(a)
        elif n.get("data") and n["data"].get("frame_asset"):
            out.add(n["data"]["frame_asset"])
    return out


def _node(n: Mapping[str, Any], lang: str, files: Mapping[str, str]) -> dict[str, Any]:
    lab = _LABELS[lang]
    kind, data, content = n["kind"], n.get("data") or {}, n.get("content")
    out: dict[str, Any] = {"id": n["id"], "x": _int(n["x"], 0), "y": _int(n["y"], 0)}

    def box(default: tuple[int, int]) -> None:
        out["width"] = _int(n.get("width"), default[0])
        out["height"] = _int(n.get("height"), default[1])

    def text(body: str, default: tuple[int, int] = DEFAULT_SIZE) -> dict[str, Any]:
        out.update(type="text", text=body)
        box(default)
        return out

    def path(asset: str) -> str:
        return files.get(asset, f"assets/{asset}")

    if kind == "part":
        label = " · ".join(str(x) for x in (data.get("order"), data.get("name")) if x)
        out.update(type="group", label=label or _text(content))
        box(DEFAULT_SIZE)
        return out
    if kind == "group":
        out.update(type="group", label=_text(content))
        box(DEFAULT_SIZE)
        return out
    if kind == "shot" and data:
        lines = [f"## {data['code']}", "", data.get("what") or ""]
        if data.get("frame_asset"):
            lines += ["", f"![{data['code']}]({path(data['frame_asset'])})"]
        reality = data.get("reality")
        lines += ["", f"**{lab['reality']}:** {lab.get(reality, reality)}"]
        if data.get("start_s") is not None and data.get("end_s") is not None:
            lines.append(f"{data['start_s']:g}-{data['end_s']:g} s")
        # photo-only fields (ADR-007): present only on photo shots
        photo = [
            str(x)
            for x in (
                data.get("orientation"),
                f"x{data['takes_target']}" if data.get("takes_target") else None,
                data.get("delivery_target"),
                data.get("delivery"),
            )
            if x
        ]
        if photo:
            lines.append(" · ".join(photo))
        if color := REALITY_COLOR.get(reality or ""):
            out["color"] = color
        return text("\n".join(lines))
    if kind == "voice_block" and data:
        return text(f"## {data['code']}\n\n{data.get('text') or ''}")
    if kind == "location" and isinstance(content, dict):
        return text(f"## {content.get('name') or ''}")
    if kind in ("document", "permit") and isinstance(content, dict):
        body = [f"## {content.get('title') or ''}"]
        if content.get("excerpt"):
            body += ["", str(content["excerpt"])]
        if kind == "permit" and content.get("status"):
            body += ["", f"**{lab['status']}:** {content['status']}"]
        return text("\n".join(body))
    if kind == "heading":
        return text(f"# {_text(content)}", NOTE_SIZE)
    if kind == "link":
        url = content.get("url") if isinstance(content, dict) else content
        if isinstance(url, str) and url.lower().startswith(("http://", "https://")):
            out.update(type="link", url=url)
            box(NOTE_SIZE)
            return out
        return text(url if isinstance(url, str) else "", NOTE_SIZE)  # not a web link: plain text
    if kind in ("image", "file"):
        asset = _asset_id(content)
        if asset:
            out.update(type="file", file=path(asset))
            box(DEFAULT_SIZE if kind == "image" else NOTE_SIZE)
            return out
        return text(_text(content), NOTE_SIZE)
    if kind == "view" and isinstance(content, dict):
        return text(f"**{lab['view']}:** {content.get('title') or content.get('view') or ''}")
    if kind == "sketch":
        # JSON Canvas 1.0 has no drawing node, and the export is one JSON document with no files
        # next to it, so a `file` node would point at nothing: a text node says what is here.
        title, strokes = sketch_summary(content)
        label = f"**{lab['sketch']}**" + (f": {title}" if title else "")
        return text(f"{label} ({strokes})", NOTE_SIZE)
    # note, or a domain card whose row is gone
    return text(_text(content), NOTE_SIZE)


def _sides(a: Mapping[str, Any], b: Mapping[str, Any]) -> tuple[str, str]:
    """Facing sides of two boxes, along the axis where their centres are further apart."""
    dx = (b["x"] + b["width"] / 2) - (a["x"] + a["width"] / 2)
    dy = (b["y"] + b["height"] / 2) - (a["y"] + a["height"] / 2)
    if abs(dx) >= abs(dy):
        return ("right", "left") if dx >= 0 else ("left", "right")
    return ("bottom", "top") if dy >= 0 else ("top", "bottom")


def to_json_canvas(
    view: Mapping[str, Any], *, language: str = "en", asset_files: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """`view` is the shape of `services.canvas.view_canvas`; `asset_files` maps an asset id to the
    relative path written in `file` nodes (default `assets/<id>`)."""
    lang = language if language in _LABELS else "en"
    lab = _LABELS[lang]
    files = asset_files or {}
    nodes = [_node(n, lang, files) for n in view.get("nodes", []) if not n.get("proposal")]
    nodes.sort(key=lambda n: n["type"] != "group")  # stable: groups first = drawn underneath
    by_id = {n["id"]: n for n in nodes}
    edges: list[dict[str, Any]] = []
    for e in view.get("edges", []):
        a, b = by_id.get(e["source"]), by_id.get(e["target"])
        if e.get("proposal") or a is None or b is None:
            continue
        edge: dict[str, Any] = {"id": e["id"], "fromNode": a["id"], "toNode": b["id"]}
        edge["fromSide"], edge["toSide"] = _sides(a, b)
        kind = e.get("kind") or "free"
        parts = [x for x in (lab.get(kind) if kind != "free" else None, _text(e.get("label"))) if x]
        if parts:
            edge["label"] = " · ".join(parts)
        if color := EDGE_COLOR.get(kind):
            edge["color"] = color
        edges.append(edge)
    return {"nodes": nodes, "edges": edges}
