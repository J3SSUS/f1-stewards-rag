"""Genera architecture-overview.svg (versión ilustrativa con íconos).

Uso:  python3 diagrams/make_overview.py
Las animaciones (paquetes que recorren las flechas) se ven en el navegador y en GitHub;
en un PDF o una imagen estática el diagrama queda igual, sin movimiento.
"""

import sys
from pathlib import Path

OUT = sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).with_name("architecture-overview.svg"))

# Paleta: base, claro (gradiente), fondo del grupo
PAL = {
    "ext": ("#D98A0B", "#F7C04A", "#FFF8EB"),
    "ing": ("#2463B0", "#5A9BE6", "#EEF4FD"),
    "data": ("#17834F", "#47C285", "#EAF7F0"),
    "qry": ("#5B3EAE", "#9478E3", "#F4F0FD"),
    "qa": ("#41506A", "#7D8BA3", "#F2F4F8"),
}
NAVY = "#14284B"

W = 'stroke="#fff" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"'
F = 'fill="#fff"'

GLYPHS = {
    "globe": f'<circle r="11" {W}/><ellipse rx="5" ry="11" {W}/><path d="M-11 0H11M-9.5 -5.5H9.5M-9.5 5.5H9.5" {W}/>',
    "flag": f'<path d="M-8 -11V12" {W}/><rect x="-8" y="-11" width="18" height="12" {W}/>'
            f'<rect x="-8" y="-11" width="6" height="6" {F}/><rect x="4" y="-11" width="6" height="6" {F}/>'
            f'<rect x="-2" y="-5" width="6" height="6" {F}/>',
    "laptop": f'<rect x="-11" y="-10" width="22" height="15" rx="2" {W}/><path d="M-14 9H14" {W}/>',
    "actions": f'<circle r="11" {W}/><path d="M-3.5 -6L6 0L-3.5 6Z" {F}/>',
    "download": f'<path d="M0 -11V5M-6 -1L0 5L6 -1M-11 6V11H11V6" {W}/>',
    "doc": f'<path d="M-8 -12H4L9 -7V12H-8Z M4 -12V-7H9" {W}/><path d="M-4 -2H5M-4 3H5M-4 8H2" {W}/>',
    "funnel": f'<path d="M-11 -10H11L3 1V10L-3 7V1Z" {W}/>',
    "link": f'<g transform="rotate(-45)"><rect x="-13" y="-4.5" width="14" height="9" rx="4.5" {W}/>'
            f'<rect x="-1" y="-4.5" width="14" height="9" rx="4.5" {W}/></g>',
    "cube": f'<path d="M0 -12L10.5 -6V6L0 12L-10.5 6V-6Z M-10.5 -6L0 0L10.5 -6 M0 0V12" {W}/>',
    "db": f'<ellipse cy="-8" rx="10" ry="4" {W}/><path d="M-10 -8V8A10 4 0 0 0 10 8V-8M-10 0A10 4 0 0 0 10 0" {W}/>',
    "vectors": f'<path d="M-9 9L9 -9M-9 9L10 3M-9 9L-3 -10" {W}/><circle cx="9" cy="-9" r="2" {F}/>'
               f'<circle cx="10" cy="3" r="2" {F}/><circle cx="-3" cy="-10" r="2" {F}/>',
    "dots": "".join(f'<circle cx="{x}" cy="{y}" r="2.6" fill="#fff"/>' for x in (-8, 0, 8) for y in (-8, 0, 8)),
    "chat": f'<path d="M-11 -9H11V5H-2L-7 10V5H-11Z" {W}/><path d="M-6 -3H6M-6 1H2" {W}/>',
    "bolt": f'<path d="M3 -13L-8 2H-1L-3 13L8 -2H1Z" {F}/>',
    "robot": f'<rect x="-10" y="-6" width="20" height="16" rx="4" {W}/><path d="M0 -6V-11" {W}/>'
             f'<circle cy="-12" r="2" {F}/><circle cx="-4.5" cy="1" r="2" {F}/><circle cx="4.5" cy="1" r="2" {F}/>'
             f'<path d="M-4 6H4" {W}/>',
    "search": f'<circle cx="-3" cy="-3" r="7" {W}/><path d="M2 2L10 10" {W}/>',
    "table": f'<rect x="-11" y="-9" width="22" height="18" rx="2" {W}/><path d="M-11 -3H11M-11 3H11M-3 -9V9" {W}/>',
    "scales": f'<path d="M0 -10V10M-6 10H6M-10 -6H10M-10 -6L-13 2M-10 -6L-7 2M10 -6L7 2M10 -6L13 2" {W}/>'
              f'<path d="M-13 2A3 2 0 0 0 -7 2M7 2A3 2 0 0 0 13 2" {W}/>',
    "diff": f'<rect x="-11" y="-10" width="10" height="20" rx="1.5" {W}/><rect x="1" y="-10" width="10" height="20" rx="1.5" {W}/>'
            f'<path d="M-8.5 -3H-3.5M3.5 -3H8.5M6 -5.5V-0.5" {W}/>',
    "swap": f'<path d="M-10 -4H9M5 -8L9 -4L5 0M10 4H-9M-5 0L-9 4L-5 8" {W}/>',
    "pen": f'<path d="M-9 9L-7 3L5 -9L9 -5L-3 7Z M3 -7L7 -3" {W}/>',
    "shield": f'<path d="M0 -12L10 -8V0C10 6 5 10 0 12C-5 10 -10 6 -10 0V-8Z" {W}/><path d="M-4.5 0L-1 3.5L5 -3" {W}/>',
    "browser": f'<rect x="-12" y="-10" width="24" height="20" rx="2" {W}/><path d="M-12 -4H12" {W}/>'
               f'<circle cx="-8.5" cy="-7" r="1.2" {F}/><circle cx="-5" cy="-7" r="1.2" {F}/>',
    "sparkle": f'<path d="M0 -12C1 -4 4 -1 12 0C4 1 1 4 0 12C-1 4 -4 1 -12 0C-4 -1 -1 -4 0 -12Z" {F}/>',
    "rerank": f'<path d="M-11 -8H7M-11 -2H3M-11 4H-1M-11 10H-5" {W}/><path d="M9 10V-9M5 -5L9 -9L13 -5" {W}/>',
    "merge": f'<circle cx="-6" cy="-9" r="2.8" {W}/><circle cx="-6" cy="9" r="2.8" {W}/><circle cx="7" cy="0" r="2.8" {W}/>'
             f'<path d="M-6 -6V6M-6 -4C-6 0 0 0 4 0" {W}/>',
    "pulse": f'<path d="M-12 1H-6L-3 -8L2 9L5 1H12" {W}/>',
    "flask": f'<path d="M-4 -12H4M-3 -12V-3L-10 9C-11 11 -10 12 -8 12H8C10 12 11 11 10 9L3 -3V-12" {W}/><path d="M-6.5 4H6.5" {W}/>',
    "chart": f'<path d="M-11 -11V11H11" {W}/><path d="M-7 6L-2 0L2 3L9 -7" {W}/>',
    "gear": f'<circle r="9" stroke="#fff" stroke-width="4" fill="none" stroke-dasharray="3.5 3.6"/><circle r="6.5" {W}/><circle r="2.5" {F}/>',
}

parts = []
add = parts.append
TABS = []  # pestañas de grupo: se dibujan al final, encima de las flechas


def text_w(s, size):
    return len(s) * size * 0.58


def icon(name, cx, cy, key, r=24, label=None, sub=None, pos="below", dy=0, badge=None):
    s = r / 24
    add(f'<g filter="url(#sh)"><circle cx="{cx}" cy="{cy}" r="{r + 3}" fill="#fff"/>'
        f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="url(#g_{key})"/></g>')
    add(f'<g transform="translate({cx},{cy}) scale({s:.3f})">{GLYPHS[name]}</g>')
    if badge:
        base = PAL[key][0]
        bx, by = cx + r * 0.75, cy - r * 0.75
        add(f'<circle cx="{bx:.1f}" cy="{by:.1f}" r="8.5" fill="#fff" stroke="{base}" stroke-width="1.6"/>'
            f'<text x="{bx:.1f}" y="{by + 3.6:.1f}" class="bdg" fill="{base}" text-anchor="middle">{badge}</text>')
    if not label:
        return
    if pos == "below":
        add(f'<text x="{cx}" y="{cy + r + 19}" class="lb" text-anchor="middle">{label}</text>')
        if sub:
            add(f'<text x="{cx}" y="{cy + r + 33}" class="sb" text-anchor="middle">{sub}</text>')
    elif pos == "above":
        add(f'<text x="{cx}" y="{cy - r - 12}" class="lb" text-anchor="middle">{label}</text>')
    elif pos == "left":
        add(f'<text x="{cx - r - 12}" y="{cy + 4 + dy}" class="lb" text-anchor="end">{label}</text>')
        if sub:
            add(f'<text x="{cx - r - 12}" y="{cy + 18 + dy}" class="sb" text-anchor="end">{sub}</text>')
    else:  # right
        add(f'<text x="{cx + r + 14}" y="{cy + 4 + dy}" class="lb">{label}</text>')
        if sub:
            add(f'<text x="{cx + r + 14}" y="{cy + 18 + dy}" class="sb">{sub}</text>')


def group(x, y, w, h, title, key):
    base, _, tint = PAL[key]
    add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{tint}" stroke="{base}" stroke-opacity="0.45" stroke-width="1.3"/>')
    t = title.replace("&amp;", "&")
    tw = len(t) * (11.5 * 0.66 + 0.8) + 24  # mayúsculas + letter-spacing
    TABS.append(f'<rect x="{x + 16}" y="{y - 12}" width="{tw:.0f}" height="24" rx="12" fill="{base}"/>')
    TABS.append(f'<text x="{x + 16 + tw / 2:.0f}" y="{y + 4}" class="tab" text-anchor="middle">{title}</text>')


def pill(x, y, label, key):
    base = PAL[key][0]
    w = text_w(label, 10.5) + 14
    add(f'<rect x="{x - w / 2:.0f}" y="{y - 9}" width="{w:.0f}" height="17" rx="8.5" fill="#fff" stroke="{base}" stroke-opacity="0.5"/>')
    add(f'<text x="{x}" y="{y + 3.5}" class="pl" fill="{base}" text-anchor="middle">{label}</text>')


def arrow(d, key, dashed=False, both=False):
    base = PAL[key][0]
    dash = ' stroke-dasharray="6 5"' if dashed else ""
    ms = f' marker-start="url(#m_{key})"' if both else ""
    add(f'<path d="{d}" stroke="{base}" stroke-width="1.9" fill="none"{dash}{ms} marker-end="url(#m_{key})"/>')


def packet(d, key, dur=3.2, begin=0.0):
    base = PAL[key][1]
    add(f'<circle r="4" fill="{base}" stroke="#fff" stroke-width="1.5" opacity="0">'
        f'<set attributeName="opacity" to="1" begin="{begin}s"/>'
        f'<animateMotion dur="{dur}s" begin="{begin}s" repeatCount="indefinite" path="{d}"/></circle>')


WIDTH, HEIGHT = 1500, 960

# ---------- fondo y título
add(f'<rect width="{WIDTH}" height="{HEIGHT}" fill="#FBFCFE"/>')
add(f'<rect width="{WIDTH}" height="{HEIGHT}" fill="url(#dots)"/>')
add('<text x="24" y="42" class="tt">F1 Stewards RAG <tspan class="tt2">· Architecture overview</tspan></text>')
add('<text x="24" y="64" class="st">Agentic RAG over versioned FIA regulations and stewards\' decisions</text>')

# límite de la plataforma
add('<rect x="190" y="88" width="1100" height="822" rx="18" fill="#ffffff" fill-opacity="0.65" stroke="#14284B" stroke-opacity="0.35" stroke-width="1.5"/>')
add('<rect x="206" y="77" width="132" height="22" rx="11" fill="#14284B"/>')
add('<text x="272" y="92" class="tab" text-anchor="middle">f1-rag platform</text>')

# ---------- grupos
group(20, 180, 150, 410, "SOURCES", "ext")
group(210, 122, 340, 588, "INGESTION", "ing")
group(590, 122, 220, 588, "SUPABASE", "data")
group(850, 122, 420, 588, "QUERY SERVICE", "qry")
group(1320, 122, 160, 588, "USERS &amp; MODELS", "ext")
group(210, 746, 1060, 150, "QUALITY &amp; OBSERVABILITY", "qa")

# ---------- flechas (debajo de los íconos)
P_FIA = "M121 280 H347"
arrow(P_FIA, "ext")
arrow("M121 470 H300 V550 H347", "ext")
arrow("M300 228 V240 H375 V249", "ing")
arrow("M450 228 V240 H375", "ing")
for i in range(4):
    y = 280 + i * 90
    arrow(f"M375 {y + 28} V{y + 60}", "ing")
P_UPSERT = "M402 558 H560 V330 H666"
P_VEC = "M402 648 H580 V560 H666"
arrow(P_UPSERT, "ing")
arrow(P_VEC, "ing")

P_Q = "M1180 210 V366"
P_Q1 = "M1180 210 V264"
P_Q2 = "M1180 312 V366"
P_ANS = "M1205 628 H1240 V196 H1206"
arrow(P_Q1, "qry")
arrow(P_Q2, "qry")
arrow("M1180 434 V500", "qry")
arrow("M1180 554 V600", "qry")
arrow(P_ANS, "qry")
arrow("M1148 400 H1072", "qry", both=True)
P_SQL = "M915 330 H734"
P_HYB = "M915 560 H734"
arrow(P_SQL, "qry")
arrow(P_HYB, "qry")

P_UI = "M1374 170 H1208"
arrow(P_UI, "ext", both=True)
arrow("M1374 400 H1212", "ext", both=True)
# Reranker: solo en consulta (reordena candidatos con la pregunta) -> herramientas de búsqueda
P_RR = "M1374 540 H1290 V665 H915"
EB = PAL["ext"][0]
add(f'<path d="{P_RR}" stroke="{EB}" stroke-width="1.9" fill="none"/>')  # sin punta: se une abajo
# Embeddings: el mismo modelo al indexar (embedder) y al consultar (vector de la pregunta)
P_EMB = "M1374 640 H1330 V692 H375 V672"
arrow(P_EMB, "ext")
add(f'<path d="M915 692 V665" stroke="{EB}" stroke-width="1.9" fill="none"/>')  # rama de embeddings, se une
arrow("M915 665 V594", "ext")  # una sola punta, hasta el final del bus de herramientas

arrow("M300 710 V795", "qa", dashed=True)
arrow("M700 710 V795", "qa", dashed=True)
arrow("M1000 710 V795", "qa", dashed=True)
arrow("M496 821 H672", "qa", dashed=True)
arrow("M728 821 H972", "qa", dashed=True)

tools = [("search", "Search articles"), ("table", "SQL decisions"), ("scales", "Precedents"),
         ("diff", "Version diff"), ("swap", "Crosswalk")]
qb = PAL["qry"][0]
add(f'<path d="M1072 250 V590 M915 250 V590" stroke="{qb}" stroke-width="1.9" fill="none"/>')
for i in range(len(tools)):
    y = 250 + i * 85
    add(f'<path d="M1072 {y} H1001" stroke="{qb}" stroke-width="1.9" fill="none" marker-end="url(#m_qry)"/>')
    add(f'<path d="M949 {y} H915" stroke="{qb}" stroke-width="1.9" fill="none"/>')

# ---------- paquetes animados
packet(P_FIA, "ext", 2.6)
packet("M375 306 V614", "ing", 3.6, 0.4)
packet(P_UPSERT, "ing", 3.0, 1.0)
packet(P_VEC, "ing", 3.0, 1.8)
packet(P_UI, "ext", 2.2, 0.2)
packet(P_Q, "qry", 2.0, 0.8)
packet(P_SQL, "qry", 2.0, 1.2)
packet(P_HYB, "qry", 2.0, 0.3)
packet(P_ANS, "qry", 3.0, 1.5)
packet(P_EMB, "ext", 5.0, 0.6)
packet(P_RR + " V594", "ext", 3.0, 1.1)

# ---------- íconos
icon("globe", 95, 280, "ext", label="FIA website", sub="decisions · regulations")
icon("flag", 95, 470, "ext", label="FastF1", sub="calendar · events")

icon("laptop", 300, 166, "ing", r=22, label="Local backfill", sub="2022 → today")
icon("actions", 450, 166, "ing", r=22, label="Manual run", sub="GitHub Actions")
steps = [("download", "Crawler"), ("doc", "Parser"), ("funnel", "Normaliser"), ("link", "Linker"), ("cube", "Embedder")]
for i, (g, name) in enumerate(steps):
    y = 280 + i * 90
    icon(g, 375, y, "ing", label=name, pos="right", dy=-9 if name in ("Linker", "Embedder") else 0, badge=i + 1)

icon("db", 700, 330, "data", r=30, label="Postgres", sub="tables · read-only views")
icon("vectors", 700, 560, "data", r=30, label="pgvector", sub="vector + full-text index")

icon("bolt", 1180, 182, "qry")
add('<text x="1180" y="138" class="lb" text-anchor="middle">FastAPI</text>')
add('<text x="1180" y="151" class="sb" text-anchor="middle">rate limit · LLM switch</text>')
icon("chat", 1180, 288, "qry", r=20, label="Rewriter", sub="follow-ups", pos="left", dy=-2)
icon("robot", 1180, 400, "qry", r=30)
add('<text x="1168" y="450" class="lb" text-anchor="end">Agent loop</text>')
add('<text x="1168" y="464" class="sb" text-anchor="end">plan · act · check</text>')
icon("pen", 1180, 528, "qry", r=22, label="Generator", pos="left", dy=4)
icon("shield", 1180, 628, "qry", r=22, label="Citation verifier", pos="left", dy=4)
for i, (g, name) in enumerate(tools):
    icon(g, 975, 250 + i * 85, "qry", r=20, label=name)

icon("browser", 1400, 170, "ext", label="Web UI", sub="GitHub Pages")
icon("sparkle", 1400, 400, "ext", label="LLM API", sub="agent · generator · judge")
icon("rerank", 1400, 540, "ext", label="Reranker", sub="query time only")
icon("dots", 1400, 640, "ext", label="Embeddings", sub="indexing + query")

icon("pulse", 300, 821, "qa", r=22, label="Ingestion monitor")
icon("merge", 470, 821, "qa", r=22, label="CI quality gate")
icon("flask", 700, 821, "qa", r=22, label="Evaluation harness")
icon("chart", 1000, 821, "qa", r=22, label="MLflow", sub="traces · eval runs")
icon("gear", 1180, 821, "qa", r=22, label="Config")

# ---------- etiquetas de flechas (encima de todo)
pill(262, 266, "PDF", "ext")
pill(520, 545, "upsert", "ing")
pill(525, 635, "vectors", "ing")
pill(823, 316, "SQL", "qry")
pill(823, 546, "hybrid search", "qry")
pill(1128, 238, "question + turns", "qry")
pill(1138, 340, "standalone", "qry")
pill(1262, 520, "answer", "qry")
pill(1112, 665, "rerank", "ext")
pill(640, 692, "embed", "ext")
pill(584, 808, "runs on relevant PRs", "qa")
pill(850, 808, "eval runs", "qa")
pill(1032, 735, "traces", "qa")

parts.extend(TABS)

# ---------- leyenda
ly = 940
lg = [("ing", "ingestion flow", False), ("qry", "query flow", False), ("ext", "external I/O · model calls", False),
      ("qa", "evaluation · telemetry", True)]
x = 24
for key, name, dashed in lg:
    base = PAL[key][0]
    dash = ' stroke-dasharray="6 5"' if dashed else ""
    add(f'<path d="M{x} {ly - 4} H{x + 36}" stroke="{base}" stroke-width="1.9"{dash} marker-end="url(#m_{key})"/>')
    add(f'<text x="{x + 46}" y="{ly}" class="al">{name}</text>')
    x += 46 + text_w(name, 11) + 34
add(f'<circle cx="{x + 6:.0f}" cy="{ly - 4}" r="8.5" fill="#fff" stroke="{PAL["ing"][0]}" stroke-width="1.6"/>'
    f'<text x="{x + 6:.0f}" y="{ly - 0.4}" class="bdg" fill="{PAL["ing"][0]}" text-anchor="middle">n</text>'
    f'<text x="{x + 22:.0f}" y="{ly}" class="al">ingestion stage</text>')
add(f'<text x="{WIDTH - 24}" y="{ly}" class="al" text-anchor="end">Detailed view: architecture.svg</text>')

# ---------- defs
grads = "".join(
    f'<linearGradient id="g_{k}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{v[1]}"/>'
    f'<stop offset="1" stop-color="{v[0]}"/></linearGradient>' for k, v in PAL.items())
markers = "".join(
    f'<marker id="m_{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
    f'<path d="M0,0 L10,5 L0,10 z" fill="{v[0]}"/></marker>' for k, v in PAL.items())

svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" width="{WIDTH}" height="{HEIGHT}">
  <title>F1 Stewards RAG — Architecture overview</title>
  <defs>
    {grads}
    {markers}
    <filter id="sh" x="-30%" y="-30%" width="160%" height="160%">
      <feDropShadow dx="0" dy="2.5" stdDeviation="3" flood-color="{NAVY}" flood-opacity="0.22"/>
    </filter>
    <pattern id="dots" width="22" height="22" patternUnits="userSpaceOnUse">
      <circle cx="2" cy="2" r="1" fill="#D5DCE8"/>
    </pattern>
    <style>
      text {{ font-family: Inter, -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; }}
      .tt {{ font-size: 26px; font-weight: 800; fill: {NAVY}; }}
      .tt2 {{ font-weight: 400; fill: #5B6B85; }}
      .st {{ font-size: 13px; fill: #667085; }}
      .tab {{ font-size: 11.5px; font-weight: 700; fill: #fff; letter-spacing: 0.8px; }}
      .lb {{ font-size: 12.5px; font-weight: 700; fill: {NAVY}; }}
      .sb {{ font-size: 10.5px; fill: #667085; }}
      .pl {{ font-size: 10.5px; font-weight: 600; }}
      .al {{ font-size: 11px; fill: #475467; }}
      .bdg {{ font-size: 10px; font-weight: 800; }}
    </style>
  </defs>
  {chr(10).join("  " + p for p in parts)}
</svg>
'''
Path(OUT).write_text(svg)
print("written", OUT)
