#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regenerate the web icons from the optical masters (DESIGN.md §5).

Each pixel size takes the drawing made for it: simbolo-16.svg up to 20 px, simbolo-32.svg from 21 to
63 px and simbolo.svg from 64 px. Tiles are #0A0A0A with the symbol in #FAFAFA. Needs `resvg` and
ImageMagick (`magick`) on the PATH; run it from the repository root:

    python3 design/brand/arco/iconos.py
"""

from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
PUBLIC = HERE.parents[2] / "apps/web/public"
TILE, INK = "#0A0A0A", "#FAFAFA"


def master_for(px: int) -> str:
    if px <= 20:
        return "simbolo-16.svg"
    if px < 64:
        return "simbolo-32.svg"
    return "simbolo.svg"


def inner(name: str) -> tuple[str, str]:
    text = (HERE / name).read_text()
    view_box = re.search(r'viewBox="([^"]+)"', text).group(1)
    body = text.split(">", 1)[1].rsplit("</svg>", 1)[0]
    return view_box, body


def tile_svg(px: int, box: float, radius: float, master: str | None = None) -> str:
    """A px×px tile with the symbol drawn into a centred square of `box` px."""
    view_box, body = inner(master or master_for(round(box)))
    off = (px - box) / 2
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {px} {px}">'
        f'<rect width="{px}" height="{px}" rx="{radius}" fill="{TILE}"/>'
        f'<svg x="{off}" y="{off}" width="{box}" height="{box}" viewBox="{view_box}" fill="{INK}">'
        f"{body}</svg></svg>"
    )


def render(svg: str, px: int, out: Path) -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".svg", delete=False) as f:
        f.write(svg)
    subprocess.run(["resvg", "-w", str(px), "-h", str(px), f.name, str(out)], check=True)
    Path(f.name).unlink()


def main() -> None:
    # Favicon tiles: the drawing fills the tile (it is already inset and vertically centred).
    with tempfile.TemporaryDirectory() as tmp:
        layers = []
        for px in (16, 32, 48):
            out = Path(tmp) / f"ico-{px}.png"
            render(tile_svg(px, px, px * 3 / 16), px, out)
            layers.append(str(out))
        subprocess.run(["magick", *layers, str(PUBLIC / "favicon.ico")], check=True)

    # Large icons: the symbol at 62 % of the width (art is 56/64 of its box); maskable at 46 %,
    # inside the safe zone. Apple and maskable tiles are square: the platform rounds them.
    def box(px: int, art: float) -> float:
        return px * art / (56 / 64)

    render(tile_svg(180, box(180, 0.62), 0), 180, PUBLIC / "apple-touch-icon.png")
    render(tile_svg(192, box(192, 0.62), 192 * 0.22), 192, PUBLIC / "icons/icon-192.png")
    render(tile_svg(512, box(512, 0.62), 512 * 0.22), 512, PUBLIC / "icons/icon-512.png")
    render(tile_svg(512, box(512, 0.46), 0), 512, PUBLIC / "icons/icon-maskable-512.png")

    # Browser clipper (apps/clipper): the toolbar draws 16 and 32, the extensions page 48, the
    # stores 128. Same tiles as the favicon at the small sizes, the large-icon recipe at 128.
    clipper = HERE.parents[2] / "apps/clipper/public/icon"
    clipper.mkdir(parents=True, exist_ok=True)
    for px in (16, 32, 48):
        render(tile_svg(px, px, px * 3 / 16), px, clipper / f"{px}.png")
    render(tile_svg(128, box(128, 0.62), 128 * 0.22), 128, clipper / "128.png")

    # favicon.svg follows the system scheme and carries the 16 px drawing (tabs show it at 16 or 32).
    view_box, body = inner("simbolo-16.svg")
    style = "<style>svg{fill:#0A0A0A}@media (prefers-color-scheme:dark){svg{fill:#FAFAFA}}</style>"
    flat = re.sub(r">\s+<", "><", body.strip())
    (PUBLIC / "favicon.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{view_box}">{style}{flat}</svg>\n'
    )


if __name__ == "__main__":
    main()
