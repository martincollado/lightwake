# SPDX-License-Identifier: AGPL-3.0-or-later
# /// script
# requires-python = ">=3.11"
# dependencies = ["fonttools>=4.50,<5", "brotli>=1.1,<2", "uharfbuzz>=0.40,<1"]
# ///
"""Outline text to an SVG path `d` string, shaped with HarfBuzz (kerning applied).

uv run design/logo/tools/text2path.py --font design/logo/fonts/space-grotesk-latin-600-normal.woff2 \
    --text LIGHTWAKE --size 48 --tracking 0.08 [--x 0 --y 0] [--json] [--features "-kern"]
Baseline at y, origin x. tracking is extra space between letters in em.
--json prints {"d", "width", "capHeight", "xHeight"}.
"""
import argparse, io, json, sys
import uharfbuzz as hb
from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen

ap = argparse.ArgumentParser()
ap.add_argument("--font", required=True); ap.add_argument("--text", required=True)
ap.add_argument("--size", type=float, default=48); ap.add_argument("--tracking", type=float, default=0)
ap.add_argument("--x", type=float, default=0); ap.add_argument("--y", type=float, default=0)
ap.add_argument("--features", default=""); ap.add_argument("--json", action="store_true")
a = ap.parse_args()
f = TTFont(a.font); f.flavor = None
buf = io.BytesIO(); f.save(buf); data = buf.getvalue()
f = TTFont(io.BytesIO(data)); gs = f.getGlyphSet(); order = f.getGlyphOrder(); upm = f["head"].unitsPerEm
face = hb.Face(data); font = hb.Font(face)
b = hb.Buffer(); b.add_str(a.text); b.guess_segment_properties()
feats = {}
for t in filter(None, a.features.split(",")):
    feats[t.strip("+-")] = not t.startswith("-")
hb.shape(font, b, feats)
s = a.size / upm
pen = SVGPathPen(gs, ntos=lambda v: f"{v:.2f}".rstrip("0").rstrip("."))
x = a.x; n = len(b.glyph_infos)
for i, (gi, gp) in enumerate(zip(b.glyph_infos, b.glyph_positions)):
    name = order[gi.codepoint]
    gs[name].draw(TransformPen(pen, (s, 0, 0, -s, x + gp.x_offset * s, a.y - gp.y_offset * s)))
    x += gp.x_advance * s + (a.tracking * a.size if i < n - 1 else 0)
os2 = f["OS/2"]
info = {"width": round(x - a.x, 2), "capHeight": round(getattr(os2, "sCapHeight", 0) * s, 2),
        "xHeight": round(getattr(os2, "sxHeight", 0) * s, 2)}
if a.json: print(json.dumps({"d": pen.getCommands(), **info}))
else: print(pen.getCommands()); print(json.dumps(info), file=sys.stderr)
