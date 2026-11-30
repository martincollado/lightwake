# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build design/logo/propuestas.html from design/logo/direcciones/<slug>/*.svg.

python3 design/logo/tools/build_sheet.py
Self-contained: SVG inline, fonts and the honest 16 px PNG as base64. Needs `resvg` on PATH.
"""
import base64, html, re, subprocess, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIRS = ROOT / "direcciones"

# Order = order on the sheet. (slug, name, one-line why)
DIRECTIONS = [
    ("arco", "Arco", "El diagrama de trayectoria solar: el sol en su primer punto sobre el horizonte, y por delante el arco que queda. Es el instrumento con el que se planifica la hora dorada."),
    ("estela", "Estela", "El sol bajo y su reflejo quebrado sobre el agua: literalmente la estela de la luz, light wake."),
    ("encuadre", "Campo", "El cono de campo con que un director dibuja cada plano en la planta: la luz que se abre y acaba en cuadro."),
    ("gnomon", "Gnomon", "Con el sol bajo todo proyecta una sombra larga: la huella que deja la luz rasante y que dice la hora, como un reloj de sol."),
]
RECOMMENDED = "arco"
RECOMMENDATION_HTML = ""  # filled in by hand after review (see bottom of file)

def b64(p: Path) -> str:
    return base64.b64encode(p.read_bytes()).decode()

def svg_inline(p: Path, cls: str = "") -> str:
    s = p.read_text()
    s = re.sub(r"<\?xml[^>]*>\s*", "", s)
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"\s(width|height)=\"[^\"]*\"", "", s, count=2) if s.lstrip().startswith("<svg") and False else s
    s = s.replace("<svg", f'<svg class="{cls}" aria-hidden="true"', 1)
    return s.strip()

def png16(p: Path) -> str:
    with tempfile.TemporaryDirectory() as t:
        out = Path(t) / "s.png"
        subprocess.run(["resvg", "--width", "16", "--height", "16", str(p), str(out)], check=True)
        return b64(out)

def porque(slug: str) -> tuple[str, str]:
    txt = (DIRS / slug / "porque.txt").read_text().strip()
    why, _, risk = txt.partition("Riesgos:")
    return why.strip(), risk.strip()

FONTS = {
    "SG": "space-grotesk-latin-600-normal.woff2",
    "SG5": "space-grotesk-latin-500-normal.woff2",
    "DM": "dm-sans-latin-400-normal.woff2",
    "DM5": "dm-sans-latin-500-normal.woff2",
    "JB": "jetbrains-mono-latin-500-normal.woff2",
}

def font_css() -> str:
    fam = {"SG": ("Space Grotesk", 600), "SG5": ("Space Grotesk", 500), "DM": ("DM Sans", 400),
           "DM5": ("DM Sans", 500), "JB": ("JetBrains Mono", 500)}
    out = []
    for k, f in FONTS.items():
        name, w = fam[k]
        out.append(f"@font-face{{font-family:'{name}';font-weight:{w};src:url(data:font/woff2;base64,{b64(ROOT/'fonts'/f)}) format('woff2')}}")
    return "\n".join(out)

CSS = """
:root{--d-bg:#0A0A0A;--d-surface:#141414;--d-s2:#1F1F1F;--d-fg:#FAFAFA;--d-muted:#A1A1A1;--d-border:#262626;
--l-bg:#FFFFFF;--l-surface:#FFFFFF;--l-s2:#F5F5F5;--l-fg:#0A0A0A;--l-muted:#6F6F6F;--l-border:#E5E5E5;--golden:#C98A2B}
*{box-sizing:border-box}html,body{margin:0}
body{background:#0A0A0A;color:#FAFAFA;font:15px/1.5 'DM Sans',system-ui,sans-serif}
.mono{font-family:'JetBrains Mono',ui-monospace,monospace;font-size:11px;letter-spacing:1.5px;text-transform:uppercase}
.muted{color:var(--d-muted)}
header.top{padding:56px 64px 32px;border-bottom:1px solid var(--d-border)}
header.top h1{font:600 44px/1.1 'Space Grotesk';margin:8px 0 12px;letter-spacing:-.5px}
header.top p{max-width:820px;color:var(--d-muted);margin:0}
.overview{display:grid;grid-template-columns:repeat(4,1fr);gap:1px;background:var(--d-border);border-bottom:1px solid var(--d-border)}
.overview a{background:#0A0A0A;color:inherit;text-decoration:none;padding:28px 24px;display:flex;flex-direction:column;gap:18px}
.overview .pair{display:flex;align-items:center;gap:18px}
.overview .pair svg{height:56px;width:56px;color:var(--d-fg)}
.overview .px{width:32px;height:32px;image-rendering:pixelated}
.overview .rec{color:var(--golden)}
section.dir{padding:56px 64px 64px;border-bottom:1px solid var(--d-border)}
section.dir h2{font:600 32px/1.1 'Space Grotesk';margin:6px 0 10px}
section.dir .why{max-width:860px;margin:0 0 6px;color:#E5E5E5}
section.dir .risk{max-width:860px;margin:0 0 32px;color:var(--d-muted);font-size:13px}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.panel{border-radius:10px;padding:32px;border:1px solid var(--d-border)}
.panel.dark{background:var(--d-bg);color:var(--d-fg)}
.panel.light{background:var(--l-bg);color:var(--l-fg);border-color:var(--l-border)}
.panel .lbl{margin-bottom:24px;opacity:.7}
.hero{display:flex;align-items:center;justify-content:space-between;gap:32px;min-height:200px}
.hero .big{width:200px;height:200px;flex:none}
.hero .lock{height:64px;width:auto;max-width:60%}
.sizes{display:flex;align-items:flex-end;gap:28px;margin-top:28px;flex-wrap:wrap}
.sizes figure{margin:0;display:flex;flex-direction:column;align-items:center;gap:8px}
.sizes figcaption{font:500 10px 'JetBrains Mono';letter-spacing:1px;opacity:.6}
.s64{width:64px;height:64px}.s32{width:32px;height:32px}.s16{width:16px;height:16px}
.px16{width:16px;height:16px;image-rendering:pixelated}
.px128{width:128px;height:128px;image-rendering:pixelated}
.inv{filter:invert(1)}
.row-title{margin:40px 0 14px}
.apps{display:flex;gap:28px;align-items:flex-end;flex-wrap:wrap}
.ios{width:120px;height:120px;border-radius:27px;display:grid;place-items:center}
.ios.sm{width:60px;height:60px;border-radius:13.5px}
.ios svg{width:62%;height:62%}
.and{width:120px;height:120px;border-radius:50%;display:grid;place-items:center;position:relative}
.and svg{width:52%;height:52%}
.and.safe::after{content:'';position:absolute;inset:19.4%;border-radius:50%;border:1px dashed rgba(201,138,43,.7)}
.homescreen{display:flex;gap:22px;padding:22px 26px;border-radius:22px;background:#2b3a40}
.homescreen .app{display:flex;flex-direction:column;align-items:center;gap:6px;font:500 11px 'DM Sans';color:#fff}
.homescreen .ghost{width:60px;height:60px;border-radius:13.5px;background:rgba(255,255,255,.18)}
.ink-d{background:#0A0A0A;color:#FAFAFA;box-shadow:inset 0 0 0 1px #333}.ink-l{background:#FFFFFF;color:#0A0A0A;box-shadow:inset 0 0 0 1px #E5E5E5}
.ink-g{background:#C98A2B;color:#0A0A0A}
/* web bar mock */
.app-mock{border-radius:10px;overflow:hidden;border:1px solid var(--d-border);display:grid;grid-template-columns:232px 1fr;height:220px}
.app-mock .side{padding:18px 20px;display:flex;flex-direction:column;gap:22px}
.app-mock .side .brand{height:22px;display:flex;align-items:center}
.app-mock .side .brand svg{height:22px;width:auto}
.app-mock .nav{display:flex;flex-direction:column;gap:4px;font:500 14px 'DM Sans'}
.app-mock .nav div{padding:7px 10px;border-radius:6px}
.app-mock .bar{height:60px;display:flex;align-items:center;justify-content:space-between;padding:0 28px;font:500 14px 'DM Sans'}
.app-mock .content{padding:24px 28px}
.app-mock .content h3{font:600 26px 'Space Grotesk';margin:0 0 6px}
.app-mock.dark{background:var(--d-bg);color:var(--d-fg)}.app-mock.dark .side{background:var(--d-surface);border-right:1px solid var(--d-border)}
.app-mock.dark .bar{border-bottom:1px solid var(--d-border)}.app-mock.dark .nav .on{background:var(--d-s2)}.app-mock.dark .m{color:var(--d-muted)}
.app-mock.light{background:var(--l-bg);color:var(--l-fg);border-color:var(--l-border)}.app-mock.light .side{background:var(--l-surface);border-right:1px solid var(--l-border)}
.app-mock.light .bar{border-bottom:1px solid var(--l-border)}.app-mock.light .nav .on{background:var(--l-s2)}.app-mock.light .m{color:var(--l-muted)}
.nav .on{box-shadow:inset 3px 0 0 #4FB6BF}
.app-mock.light .nav .on{box-shadow:inset 3px 0 0 #0E6B75}
/* browser tab */
.tabs{display:flex;gap:16px;flex-wrap:wrap}
.tab{display:flex;align-items:center;gap:8px;padding:8px 14px;border-radius:8px 8px 0 0;font:400 12px system-ui,sans-serif;width:220px}
.tab.d{background:#35363a;color:#e8eaed}.tab.l{background:#fff;color:#1f1f1f;border:1px solid #dadce0;border-bottom:none}
/* guide mock (Neutro theme) */
.phones{display:flex;gap:24px;flex-wrap:wrap}
.phone{width:300px;border-radius:28px;background:#F4F4F4;color:#111111;padding:14px;border:1px solid #ddd}
.phone .gh{background:#FFFFFF;border-radius:14px;padding:14px 16px}
.phone .gh .brandrow{display:flex;align-items:center;gap:8px;color:#111}
.phone .gh .brandrow svg{width:18px;height:18px}
.phone .gh .brandrow .mono{font-size:10px;color:#5b5b5b}
.phone .gh h4{font:600 24px/1.1 'Space Grotesk';margin:12px 0 4px}
.phone .gh .meta{font:500 11px 'JetBrains Mono';letter-spacing:1px;color:#0E6B75;text-transform:uppercase}
.phone .card{margin-top:10px;background:#fff;border-radius:12px;padding:12px 14px;border-left:3px solid #0E6B75;font:400 13px 'DM Sans'}
.phone .card b{font:600 15px 'Space Grotesk'}
.phone.night{background:#0A0A0A;color:#FAFAFA;border-color:#262626}
.phone.night .gh{background:#141414}.phone.night .gh .brandrow{color:#FAFAFA}.phone.night .gh .brandrow .mono{color:#A1A1A1}
.phone.night .gh .meta{color:#4FB6BF}.phone.night .card{background:#141414;border-left-color:#4FB6BF}
.reco{padding:56px 64px;border-bottom:1px solid var(--d-border)}
.reco h2{font:600 32px 'Space Grotesk';margin:6px 0 16px}
.reco p,.reco li{max-width:880px;color:#E5E5E5}
.compare{display:grid;grid-template-columns:160px repeat(4,1fr);gap:1px;background:var(--d-border);margin-top:24px;border-radius:10px;overflow:hidden}
.compare>div{background:#0A0A0A;padding:16px;display:flex;align-items:center;justify-content:center;gap:10px}
.compare>div.l{background:#fff;color:#0A0A0A}
.compare>div.h{justify-content:flex-start;font:500 11px 'JetBrains Mono';letter-spacing:1px;text-transform:uppercase;color:var(--d-muted)}
footer{padding:32px 64px;color:var(--d-muted);font-size:13px}
"""

def direction_section(slug: str, name: str, oneliner: str, idx: int) -> str:
    d = DIRS / slug
    why, risk = porque(slug)
    sym = lambda cls="": svg_inline(d / "simbolo.svg", cls)
    s16 = lambda cls="s16": svg_inline(d / "simbolo-16.svg", cls)
    lock = lambda cls="lock": svg_inline(d / "horizontal.svg", cls)
    p16 = png16(d / "simbolo-16.svg")
    rec = ' · <span style="color:var(--golden)">RECOMENDADA</span>' if slug == RECOMMENDED else ""

    def hero(theme: str) -> str:
        inv = " inv" if theme == "dark" else ""
        return f"""
<div class="panel {theme}">
  <div class="mono lbl">{'Sobre oscuro' if theme == 'dark' else 'Sobre claro'}</div>
  <div class="hero">{sym('big')}{lock('lock')}</div>
  <div class="sizes">
    <figure>{sym('s64')}<figcaption>64</figcaption></figure>
    <figure>{sym('s32')}<figcaption>32</figcaption></figure>
    <figure>{s16('s16')}<figcaption>16 · SVG</figcaption></figure>
    <figure><img class="px16{inv}" src="data:image/png;base64,{p16}" alt=""><figcaption>16 · PNG REAL</figcaption></figure>
    <figure><img class="px128{inv}" src="data:image/png;base64,{p16}" alt=""><figcaption>16 PX AMPLIADO ×8</figcaption></figure>
  </div>
</div>"""

    def appmock(theme: str) -> str:
        return f"""
<div class="app-mock {theme}">
  <div class="side"><div class="brand">{lock('')}</div>
    <div class="nav"><div class="on">Plan del día</div><div class="m">Planos</div><div class="m">Lienzo</div><div class="m">Guía</div></div></div>
  <div><div class="bar"><span><span class="m">Marea baja · corto de ejemplo /</span> Plan del día</span></div>
    <div class="content"><div class="mono m">PARTE 1 · ANTES DEL DÍA · 0:00–0:55</div><h3>Muelle viejo</h3><div class="m">Hora azul 07:41–08:09 · Marea baja 08:52</div></div></div>
</div>"""

    def phone(night: bool) -> str:
        return f"""
<div class="phone{' night' if night else ''}">
  <div class="gh"><div class="brandrow">{s16('')}<span class="mono">LIGHTWAKE · GUÍA DE RODAJE</span></div>
    <h4>Marea baja</h4><div class="meta">Sáb 6 dic · Parte 1 · Hora azul 07:41</div></div>
  <div class="card"><b>1.1 · Muelle</b><br>Farolas reflejadas en el agua quieta. Desde el espigón norte.</div>
</div>"""

    tabs = f"""
<div class="tabs">
  <div class="tab d"><img class="px16 inv" src="data:image/png;base64,{p16}" alt="">Lightwake · Plan del día</div>
  <div class="tab l"><img class="px16" src="data:image/png;base64,{p16}" alt="">Lightwake · Plan del día</div>
</div>"""

    apps = f"""
<div class="apps">
  <figure style="margin:0"><div class="ios ink-d">{sym('')}</div><figcaption class="mono muted" style="margin-top:8px">iOS oscuro</figcaption></figure>
  <figure style="margin:0"><div class="ios ink-l">{sym('')}</div><figcaption class="mono muted" style="margin-top:8px">iOS claro</figcaption></figure>
  <figure style="margin:0"><div class="and ink-d safe">{sym('')}</div><figcaption class="mono muted" style="margin-top:8px">Android · zona segura</figcaption></figure>
  <figure style="margin:0"><div class="and ink-l">{sym('')}</div><figcaption class="mono muted" style="margin-top:8px">Android claro</figcaption></figure>
  <div class="homescreen">
    <div class="app"><div class="ghost"></div>Mapas</div>
    <div class="app"><div class="ios sm ink-d">{sym('')}</div>Lightwake</div>
    <div class="app"><div class="ghost"></div>Cámara</div>
  </div>
</div>"""

    return f"""
<section class="dir" id="{slug}">
  <div class="mono muted">Dirección {idx} de {len(DIRECTIONS)}{rec}</div>
  <h2>{html.escape(name)}</h2>
  <p class="why">{html.escape(oneliner)}</p>
  <p class="risk">Riesgos de parecido: {html.escape(risk) if risk else '—'}</p>
  <div class="grid2">{hero('dark')}{hero('light')}</div>
  <div class="mono muted row-title">Icono de app · iOS y Android</div>
  {apps}
  <div class="mono muted row-title">Barra de la web y pestaña</div>
  <div class="grid2">{appmock('dark')}{appmock('light')}</div>
  <div style="margin-top:16px">{tabs}</div>
  <div class="mono muted row-title">Cabecera de la guía de rodaje (tema Neutro, móvil)</div>
  <div class="phones">{phone(False)}{phone(True)}</div>
</section>"""

def overview() -> str:
    cells = []
    for slug, name, _ in DIRECTIONS:
        d = DIRS / slug
        p16 = png16(d / "simbolo-16.svg")
        rec = ' <span class="rec">· recomendada</span>' if slug == RECOMMENDED else ""
        cells.append(f"""<a href="#{slug}"><div class="mono muted">{html.escape(name)}{rec}</div>
<div class="pair">{svg_inline(d/'simbolo.svg')}<img class="px inv" src="data:image/png;base64,{p16}" alt=""><img class="px16 inv" src="data:image/png;base64,{p16}" alt=""></div></a>""")
    return f'<nav class="overview">{"".join(cells)}</nav>'

def compare() -> str:
    rows = []
    rows.append('<div class="h"></div>' + "".join(f'<div class="h" style="justify-content:center">{n}</div>' for _, n, _ in DIRECTIONS))
    def row(label, fn, light=False):
        return f'<div class="h">{label}</div>' + "".join(f'<div class="{"l" if light else ""}">{fn(s)}</div>' for s, _, _ in DIRECTIONS)
    rows.append(row("16 px oscuro", lambda s: f'<img class="px16 inv" src="data:image/png;base64,{png16(DIRS/s/"simbolo-16.svg")}">'))
    rows.append(row("16 px claro", lambda s: f'<img class="px16" src="data:image/png;base64,{png16(DIRS/s/"simbolo-16.svg")}">', True))
    rows.append(row("32 px", lambda s: svg_inline(DIRS/s/"simbolo.svg", "s32")))
    return f'<div class="compare">{"".join(rows)}</div>'

def main() -> None:
    secs = "".join(direction_section(s, n, w, i + 1) for i, (s, n, w) in enumerate(DIRECTIONS))
    reco = (ROOT / "tools" / "recomendacion.html")
    reco_html = reco.read_text() if reco.exists() else ""
    page = f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Lightwake · propuestas de logo</title>
<style>{font_css()}{CSS}</style></head>
<body>
<header class="top"><div class="mono muted">Lightwake · exploración de logo · 23 nov 2026</div>
<h1>Cuatro direcciones para la marca</h1>
<p>Wake es a la vez «estela» y «despertar»: la luz que deja huella y el madrugón para la hora dorada o azul. Cada dirección se ve en grande, a 64, 32 y 16 px (el PNG de 16 es el raster real, ampliado sin suavizar), en claro y oscuro, como icono de app, en la barra de la web, en la pestaña y en la cabecera de la guía de rodaje. Todo en un color (<code>fg</code>), como pide DESIGN.md.</p>
</header>
{overview()}
<section class="reco" id="recomendacion"><div class="mono muted">Comparativa y recomendación</div>{reco_html}{compare()}</section>
{secs}
<script>const m=location.hash.match(/^#solo-(.+)$/);if(m){{document.querySelectorAll("header.top,nav.overview,section,footer").forEach(e=>{{if(e.id!==m[1])e.style.display="none"}})}}</script>
<footer>Fuentes: Space Grotesk, DM Sans y JetBrains Mono (OFL), incrustadas. Los nombres de proyecto y sitios de las maquetas son inventados (fixtures/example).</footer>
</body></html>"""
    (ROOT / "propuestas.html").write_text(page)
    print(ROOT / "propuestas.html", len(page) // 1024, "KiB")

if __name__ == "__main__":
    main()
