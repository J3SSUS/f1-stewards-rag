"""Generate database-schema.svg, the entity-relationship diagram of the database.

Usage:  python3 diagrams/make_schema.py

The tables are described by hand in TABLES: update them when a migration changes the schema.
"""

import sys
from pathlib import Path

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("database-schema.svg")

NAVY = "#14284B"
# Group: (strong colour, background of the header)
PAL = {
    "core": ("#2463B0", "#EEF4FD"),
    "dec": ("#5B3EAE", "#F4F0FD"),
    "ret": ("#17834F", "#EAF7F0"),
    "ops": ("#41506A", "#F2F4F8"),
    "view": ("#B36F00", "#FFF8EB"),
}
TABLE_W, ROW, HEAD = 250, 20, 32
COL = [60, 410, 760, 1110, 1460]
WIDTH, HEIGHT = 1780, 1372

# name: (group, x, y, access, columns). A column is "key name type"; key is PK, FK, PF (both)
# or -, and a type that ends in ? can be empty.
TABLES = {
    "events": ("core", COL[0], 160, "", """
        PK event_id bigint
        - season int
        - name text
        - round int?
        - event_date date?"""),
    "document_links": ("dec", COL[0], 420, "", """
        PK link_id bigint
        FK from_doc_id bigint
        - relation text
        FK to_event_id bigint
        - to_doc_number int
        FK to_doc_id bigint?"""),
    "source_documents": ("core", COL[1], 160, "", """
        PK doc_id bigint
        FK event_id bigint?
        - kind text
        - status text
        - title text
        - doc_number int?
        - url text?
        - sha256 text?
        - published_at timestamptz?
        - fetched_at timestamptz?
        - raw_text text?
        - norm_text text?
        - parse_error text?
        FK superseded_by bigint?"""),
    "decisions": ("dec", COL[2], 160, "", """
        PK decision_id bigint
        FK doc_id bigint
        FK event_id bigint
        - doc_number int
        - session text?
        - incident_time text?
        - fact text?
        - infringement text?
        - decision text
        - reason text?
        - penalty_type text
        - penalty_value numeric?
        - penalty_points int?
        - penalty_suspended boolean
        - outcome_status text
        FK outcome_doc_id bigint?"""),
    "regulation_issues": ("core", COL[2], 590, "", """
        PK issue_id bigint
        FK doc_id bigint
        - code text
        - section text?
        - season int
        - issue_no text
        - effective_from date
        - effective_to date?"""),
    "decision_cars": ("dec", COL[3], 160, "", """
        PK decision_car_id bigint
        FK decision_id bigint
        - car int?
        - driver text?
        - competitor text?"""),
    "decision_citations": ("dec", COL[3], 360, "", """
        PF decision_id bigint
        PK code text
        PK ref text
        FK article_id bigint?
        - resolution text"""),
    "articles": ("core", COL[3], 570, "read", """
        PK article_id bigint
        - code text
        - ref text
        - title text?
        - text text
        - text_sha256 text
        - parent_ref text?
        FK valid_from_issue bigint
        FK valid_to_issue bigint"""),
    "chunk_embeddings": ("ret", COL[4], 160, "read", """
        PF chunk_id bigint
        PK model text
        - embedding vector"""),
    "chunks": ("ret", COL[4], 284, "read", """
        PK chunk_id bigint
        FK article_id bigint?
        FK decision_id bigint?
        FK issue_id bigint?
        - chunking text
        - chunk_index int
        - context_header text
        - text text
        - tsv tsvector"""),
    "chunk_articles": ("ret", COL[4], 530, "read", """
        PF chunk_id bigint
        PF article_id bigint"""),
    "article_crosswalk": ("core", COL[4], 640, "", """
        PF old_article_id bigint
        PF new_article_id bigint
        - relation text
        - confidence real
        - validated_by text?"""),
    "answer_traces": ("ops", COL[0], 890, "insert", """
        PK trace_id uuid
        - question text
        - rewritten_question text?
        - steps jsonb
        - sql text?
        - citations jsonb
        - tokens int?
        - latency_ms int?
        - created_at timestamptz"""),
    "feedback": ("ops", COL[1], 890, "insert", """
        PK feedback_id bigint
        FK trace_id uuid
        - question text
        - rating smallint
        - comment text?
        - created_at timestamptz
        - reviewed boolean
        - promoted_to_eval boolean"""),
    "showcase": ("ops", COL[2], 890, "read", """
        PK showcase_id bigint
        - question text
        - answer text
        - citations jsonb
        - trace_ref uuid?
        - recorded_at timestamptz"""),
    "ingestion_runs": ("ops", COL[3], 890, "", """
        PK run_id bigint
        - mode text
        - window_from date
        - window_to date
        - started_at timestamptz
        - finished_at timestamptz?
        - new_docs int
        - changed_docs int
        - failed_docs int
        - status text"""),
    "app_settings": ("ops", COL[4], 890, "read", """
        PK key text
        - value jsonb
        - updated_at timestamptz"""),
    "schema_migrations": ("ops", COL[4], 1022, "", """
        PK filename text
        - sha256 text
        - applied_at timestamptz"""),
}

VIEWS = [
    ("v_decisions", ["One row per decision, with its cars", "and final outcome", "from decisions, decision_cars,", "events, source_documents"]),
    ("v_decision_citations", ["One row per decision and cited", "article, with its resolution", "from decision_citations, decisions,", "events, source_documents"]),
    ("v_articles", ["One row per article version, with", "its dates in force", "from articles, regulation_issues,", "source_documents"]),
    ("v_freshness", ["Always one row: newest document", "and last successful run", "from source_documents, events,", "ingestion_runs"]),
]

parts = []
add = parts.append


def columns(table):
    return [line.split() for line in TABLES[table][4].strip().splitlines()]


def row_y(table, column):
    names = [c[1] for c in columns(table)]
    return TABLES[table][2] + HEAD + ROW * names.index(column) + ROW / 2 + 2


def height(table):
    return HEAD + ROW * len(columns(table)) + 8


def badge(right, y, access):
    label, colour = {"read": ("READ", "#17834F"), "insert": ("INSERT", "#C2410C")}[access]
    w = 12 + 6.6 * len(label)
    add(f'<rect x="{right - w:.1f}" y="{y}" width="{w:.1f}" height="16" rx="8" fill="{colour}"/>')
    add(f'<text x="{right - w / 2:.1f}" y="{y + 11.5}" class="bdg" text-anchor="middle">{label}</text>')


def draw_table(name):
    group, x, y, access, _ = TABLES[name]
    base, tint = PAL[group]
    h = height(name)
    add(f'<rect x="{x}" y="{y}" width="{TABLE_W}" height="{h}" rx="8" fill="#fff" filter="url(#sh)"/>')
    add(f'<path d="M{x} {y + HEAD} V{y + 8} a8 8 0 0 1 8 -8 H{x + TABLE_W - 8} a8 8 0 0 1 8 8 V{y + HEAD} Z" fill="{tint}"/>')
    add(f'<rect x="{x}" y="{y}" width="{TABLE_W}" height="{h}" rx="8" fill="none" stroke="{base}" stroke-width="1.3"/>')
    add(f'<path d="M{x} {y + HEAD} H{x + TABLE_W}" stroke="{base}" stroke-width="1.3"/>')
    add(f'<text x="{x + 12}" y="{y + 21}" class="tn" fill="{base}">{name}</text>')
    if access:
        badge(x + TABLE_W - 10, y + 8, access)
    for key, column, kind in columns(name):
        cy = row_y(name, column) + 4
        for i, tag in enumerate({"PK": ["PK"], "FK": ["FK"], "PF": ["PK", "FK"], "-": []}[key]):
            add(f'<text x="{x + 10 + 17 * i}" y="{cy}" class="key" fill="{base if tag == "PK" else "#98A2B3"}">{tag}</text>')
        weight = " b" if key in ("PK", "PF") else ""
        add(f'<text x="{x + 48}" y="{cy}" class="cn{weight}">{column}</text>')
        add(f'<text x="{x + TABLE_W - 10}" y="{cy}" class="ct" text-anchor="end">{kind}</text>')


def side(table, column, which):
    x = TABLES[table][1]
    return (x if which == "left" else x + TABLE_W), row_y(table, column)


def relation(child, parent, colour, via, optional=False, one=False):
    """Line from child to parent. `child` and `parent` are (table, column, side); `via` is the x
    of the vertical, or (x, y, x) to go over the tables."""
    (cx, cy), (px, py) = side(*child), side(*parent)
    cd, pd = (-1 if child[2] == "left" else 1), (-1 if parent[2] == "left" else 1)
    middle = f"H{via}" if isinstance(via, (int, float)) else f"H{via[0]} V{via[1]} H{via[2]}"
    dash = ' stroke-dasharray="5 4"' if optional else ""
    style = f'stroke="{colour}" stroke-width="1.6" fill="none"'
    add(f'<path d="M{cx + 11 * cd} {cy} {middle} V{py} H{px}" {style} stroke-linejoin="round"{dash}/>')
    if one:  # one row of the child per parent
        add(f'<path d="M{cx} {cy} h{11 * cd} M{cx + 7 * cd} {cy - 5} v10" {style}/>')
    else:  # crow's foot: many rows of the child per parent
        add(f'<path d="M{cx} {cy - 5} L{cx + 11 * cd} {cy} L{cx} {cy + 5} M{cx} {cy} h{11 * cd}" {style}/>')
    add(f'<path d="M{px + 7 * pd} {py - 5} v10" {style}/>')


# ---------- title
add(f'<rect width="{WIDTH}" height="{HEIGHT}" fill="#FBFCFE"/>')
add('<text x="30" y="44" class="tt">F1 Stewards RAG <tspan class="tt2">· Database schema</tspan></text>')
add('<text x="30" y="67" class="st">Supabase (Postgres 17 + pgvector) · schema public · Row Level Security on every table</text>')

# ---------- operations band (no relations with the rest)
add(f'<rect x="30" y="850" width="{WIDTH - 60}" height="300" rx="14" fill="{PAL["ops"][1]}" fill-opacity="0.6" stroke="{PAL["ops"][0]}" stroke-opacity="0.35"/>')
add(f'<text x="{COL[0]}" y="875" class="zone" fill="{PAL["ops"][0]}">OPERATIONS</text>')

# ---------- relations, under the tables
EVENT, DOC, ISSUE, ART, DEC, CHUNK = "#B36F00", "#2463B0", "#0E7C86", "#B4326B", "#5B3EAE", "#17834F"
TOP = 132
ev, doc, docr = ("events", "event_id", "right"), ("source_documents", "doc_id", "left"), ("source_documents", "doc_id", "right")
issue, art = ("regulation_issues", "issue_id", "right"), ("articles", "article_id", "right")
dec, chunk = ("decisions", "decision_id", "right"), ("chunks", "chunk_id", "right")

relation(("source_documents", "event_id", "left"), ev, EVENT, 340, optional=True)
relation(("decisions", "event_id", "left"), ev, EVENT, (728, TOP, 340))
relation(("document_links", "to_event_id", "left"), ("events", "event_id", "left"), EVENT, 36)
relation(("source_documents", "superseded_by", "left"), doc, DOC, 378, optional=True)
relation(("document_links", "from_doc_id", "right"), doc, DOC, 378)
relation(("document_links", "to_doc_id", "right"), doc, DOC, 378, optional=True)
relation(("decisions", "doc_id", "left"), docr, DOC, 692, one=True)
relation(("decisions", "outcome_doc_id", "left"), docr, DOC, 692, optional=True)
relation(("regulation_issues", "doc_id", "left"), docr, DOC, 692)
relation(("articles", "valid_from_issue", "left"), issue, ISSUE, 1050)
relation(("articles", "valid_to_issue", "left"), issue, ISSUE, 1050)
relation(("decision_cars", "decision_id", "left"), dec, DEC, 1050)
relation(("decision_citations", "decision_id", "left"), dec, DEC, 1050)
relation(("chunks", "decision_id", "left"), dec, DEC, (1428, TOP, 1050), optional=True)
relation(("decision_citations", "article_id", "right"), art, ART, 1392, optional=True)
relation(("chunks", "article_id", "left"), art, ART, 1392, optional=True)
relation(("chunks", "issue_id", "left"), issue, ISSUE, (1410, TOP - 12, 1068), optional=True)
relation(("chunk_articles", "article_id", "left"), art, ART, 1392)
relation(("article_crosswalk", "old_article_id", "left"), art, ART, 1392)
relation(("article_crosswalk", "new_article_id", "left"), art, ART, 1392)
relation(("chunk_embeddings", "chunk_id", "right"), chunk, CHUNK, 1742)
relation(("chunk_articles", "chunk_id", "right"), chunk, CHUNK, 1742)
relation(("feedback", "trace_id", "left"), ("answer_traces", "trace_id", "right"), PAL["ops"][0], 350)

for table in TABLES:
    draw_table(table)

# ---------- views
VY = 1180
base, tint = PAL["view"]
add(f'<rect x="30" y="{VY}" width="{WIDTH - 60}" height="136" rx="14" fill="{tint}" fill-opacity="0.7" stroke="{base}" stroke-opacity="0.4"/>')
add(f'<text x="{COL[0]}" y="{VY + 24}" class="zone" fill="{base}">VIEWS</text>')
for x, (name, lines) in zip(COL, VIEWS):
    add(f'<rect x="{x}" y="{VY + 36}" width="{TABLE_W}" height="88" rx="8" fill="#fff" stroke="{base}" stroke-width="1.2"/>')
    add(f'<text x="{x + 12}" y="{VY + 55}" class="tn" fill="{base}">{name}</text>')
    badge(x + TABLE_W - 10, VY + 42, "read")
    for i, line in enumerate(lines):
        add(f'<text x="{x + 12}" y="{VY + 72 + 14 * i}" class="{"vd" if i < 2 else "vs"}">{line}</text>')
x = COL[4]
badge(x + 50, VY + 44, "read")
add(f'<text x="{x + 60}" y="{VY + 56}" class="al">rag_reader can SELECT</text>')
badge(x + 50, VY + 68, "insert")
add(f'<text x="{x + 60}" y="{VY + 80}" class="al">rag_writer can INSERT</text>')
add(f'<text x="{x}" y="{VY + 104}" class="al">No badge: only the ingestion</text>')
add(f'<text x="{x}" y="{VY + 118}" class="al">pipeline has access</text>')

# ---------- legend
ly = HEIGHT - 24
x = 30
for group, label in (("core", "Core"), ("dec", "Decisions"), ("ret", "Retrieval"), ("ops", "Operations"), ("view", "Views")):
    add(f'<rect x="{x}" y="{ly - 11}" width="16" height="14" rx="3" fill="{PAL[group][1]}" stroke="{PAL[group][0]}" stroke-width="1.3"/>')
    add(f'<text x="{x + 23}" y="{ly}" class="al">{label}</text>')
    x += 42 + 7 * len(label)
x += 20
s = f'stroke="{NAVY}" stroke-width="1.6" fill="none"'
add(f'<path d="M{x} {ly - 9} l11 5 l-11 5 M{x} {ly - 4} h50 M{x + 43} {ly - 9} v10" {s}/>')
add(f'<text x="{x + 60}" y="{ly}" class="al">many rows to one</text>')
x += 180
add(f'<path d="M{x} {ly - 4} h50 M{x + 7} {ly - 9} v10 M{x + 43} {ly - 9} v10" {s}/>')
add(f'<text x="{x + 60}" y="{ly}" class="al">one to one</text>')
x += 145
add(f'<path d="M{x} {ly - 4} h50" {s} stroke-dasharray="5 4"/>')
add(f'<text x="{x + 60}" y="{ly}" class="al">the key can be empty</text>')
x += 205
add(f'<text x="{x}" y="{ly}" class="al"><tspan class="ct">type?</tspan>  the column can be empty</text>')
x += 205
add(f'<text x="{x}" y="{ly}" class="al">Lines that share a vertical go to the same table; their colour is the table they point to</text>')

svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" width="{WIDTH}" height="{HEIGHT}">
  <title>F1 Stewards RAG — Database schema</title>
  <defs>
    <filter id="sh" x="-10%" y="-10%" width="120%" height="125%">
      <feDropShadow dx="0" dy="2" stdDeviation="2.5" flood-color="{NAVY}" flood-opacity="0.14"/>
    </filter>
    <style>
      text {{ font-family: Inter, -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; }}
      .tt {{ font-size: 26px; font-weight: 800; fill: {NAVY}; }}
      .tt2 {{ font-weight: 400; fill: #5B6B85; }}
      .st {{ font-size: 13px; fill: #667085; }}
      .zone {{ font-size: 12px; font-weight: 700; letter-spacing: 1.2px; }}
      .tn {{ font-size: 13.5px; font-weight: 700; }}
      .key {{ font-size: 9px; font-weight: 700; }}
      .cn {{ font-family: "SF Mono", Menlo, Consolas, monospace; font-size: 11px; fill: #344054; }}
      .ct {{ font-family: "SF Mono", Menlo, Consolas, monospace; font-size: 10px; fill: #7A869A; }}
      .b {{ font-weight: 700; fill: {NAVY}; }}
      .vd {{ font-size: 11.5px; fill: #344054; }}
      .vs {{ font-size: 10.5px; fill: #667085; }}
      .al {{ font-size: 11.5px; fill: #475467; }}
      .bdg {{ font-size: 9px; font-weight: 800; fill: #fff; letter-spacing: 0.4px; }}
    </style>
  </defs>
  {chr(10).join("  " + p for p in parts)}
</svg>
'''
OUT.write_text(svg)
print("written", OUT)
