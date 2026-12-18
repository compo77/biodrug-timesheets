"""Generate the database schema diagram as draw.io (.drawio) and SVG.

Run from the repo root:  python docs/schema/build_schema.py
The PNG is rendered from the SVG (see docs/schema/README.md).
"""
from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

OUT = Path(__file__).parent
WIDTH = 380
HEADER = 30
ROW = 22
PAD = 8
TOP = 60  # space for the title

# (name, x, y, [(field, type/notes, kind)]) ; kind: pk | fk | "" (plain)
TABLES = [
    ("users", 40, TOP, [
        ("id", "INT", "pk"),
        ("email", "VARCHAR(255) UNIQUE", ""),
        ("full_name", "VARCHAR(120)", ""),
        ("password_hash", "VARCHAR(255)", ""),
        ("role", "ENUM (2 values)", ""),
        ("is_active", "BOOLEAN", ""),
        ("vacation_days_per_year", "INT", ""),
        ("created_at", "DATETIME", ""),
    ]),
    ("notifications", 40, TOP + 290, [
        ("id", "INT", "pk"),
        ("user_id", "INT FK → users.id", "fk"),
        ("message", "VARCHAR(500)", ""),
        ("link", "VARCHAR(255) NULL", ""),
        ("is_read", "BOOLEAN", ""),
        ("created_at", "DATETIME", ""),
    ]),
    ("time_entries", 480, TOP, [
        ("id", "INT", "pk"),
        ("user_id", "INT FK → users.id", "fk"),
        ("work_date", "DATE INDEX", ""),
        ("start_time", "TIME", ""),
        ("end_time", "TIME", ""),
        ("break_minutes", "INT", ""),
        ("work_type", "ENUM (7 values)", ""),
        ("note", "VARCHAR(500) NULL", ""),
        ("hours", "NUMERIC(5,2)", ""),
        ("created_at", "DATETIME", ""),
        ("updated_at", "DATETIME", ""),
        ("edited_by_admin_id", "INT FK → users.id NULL", "fk"),
    ]),
    ("leave_requests", 480, TOP + 340, [
        ("id", "INT", "pk"),
        ("user_id", "INT FK → users.id", "fk"),
        ("leave_type", "ENUM (6 values)", ""),
        ("start_date", "DATE", ""),
        ("end_date", "DATE", ""),
        ("working_days", "INT", ""),
        ("note", "VARCHAR(500) NULL", ""),
        ("status", "ENUM (4 values)", ""),
        ("decided_by_id", "INT FK → users.id NULL", "fk"),
        ("decided_at", "DATETIME NULL", ""),
        ("decision_note", "VARCHAR(500) NULL", ""),
        ("created_at", "DATETIME", ""),
    ]),
]

# Relationships: (parent table, parent field, child table, child field)
RELATIONS = [
    ("users", "id", "time_entries", "user_id"),
    ("users", "full_name", "time_entries", "edited_by_admin_id"),
    ("users", "is_active", "leave_requests", "user_id"),
    ("users", "vacation_days_per_year", "leave_requests", "decided_by_id"),
    ("users", "id", "notifications", "user_id"),
]


def table_box(name, x, y, fields):
    h = HEADER + len(fields) * ROW + PAD
    return x, y, WIDTH, h


def row_y(y, idx):
    return y + HEADER + idx * ROW


def row_center(y, idx):
    return row_y(y, idx) + ROW / 2


def positions():
    pos = {}
    for name, x, y, fields in TABLES:
        for i, (f, _, _) in enumerate(fields):
            pos[(name, f)] = (x, row_center(y, i))
    return pos


def build_svg(path: Path):
    lines = []
    tbl = {n: (x, y, fields) for n, x, y, fields in TABLES}
    width = 880
    height = max(y + table_box(n, x, y, f)[3] for n, x, y, f in TABLES) + 90

    def field_index(t, f):
        return [x[0] for x in tbl[t][2]].index(f)

    def center(t, f):
        x, y, fields = tbl[t]
        return x, row_center(y, field_index(t, f))

    # Relationship lines (orthogonal), routed through the 80px gap between columns.
    routes = {
        ("users", "id", "time_entries", "user_id"): (440,),
        ("users", "full_name", "time_entries", "edited_by_admin_id"): (420,),
        ("users", "is_active", "leave_requests", "user_id"): (452,),
        ("users", "vacation_days_per_year", "leave_requests", "decided_by_id"): (430,),
    }
    for (pt, pf, ct, cf) in RELATIONS:
        px, py = center(pt, pf)
        cx, cy = center(ct, cf)
        if (pt, pf, ct, cf) in routes:
            ch = routes[(pt, pf, ct, cf)][0]
            d = f"M{px + WIDTH},{py} H{ch} V{cy} H{cx}"
            lines.append(f'<path d="{d}" fill="none" stroke="#6b7889" stroke-width="1.6"/>')
            lines.append(f'<text x="{px + WIDTH + 6}" y="{py - 4}" class="card">1</text>')
            lines.append(f'<text x="{cx - 16}" y="{cy - 4}" class="card">N</text>')
        else:  # users -> notifications: straight down
            ux = px - WIDTH / 2 + 0
            x0 = tbl[pt][0] + WIDTH / 2
            y0 = tbl[pt][1] + HEADER + len(tbl[pt][2]) * ROW + PAD
            y1 = tbl[ct][1]
            lines.append(f'<path d="M{x0},{y0} V{y1}" fill="none" stroke="#6b7889" stroke-width="1.6"/>')
            lines.append(f'<text x="{x0 + 6}" y="{y0 + 16}" class="card">1</text>')
            lines.append(f'<text x="{x0 + 6}" y="{y1 - 6}" class="card">N</text>')

    boxes = []
    for name, x, y, fields in TABLES:
        w, h = WIDTH, HEADER + len(fields) * ROW + PAD
        boxes.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="#ffffff" stroke="#3d7fd0" stroke-width="1.5"/>')
        boxes.append(f'<rect x="{x}" y="{y}" width="{w}" height="{HEADER}" rx="8" fill="#3d7fd0"/>')
        boxes.append(f'<rect x="{x}" y="{y + HEADER - 8}" width="{w}" height="8" fill="#3d7fd0"/>')
        boxes.append(f'<text x="{x + 12}" y="{y + 20}" class="head">{escape(name)}</text>')
        for i, (f, t, kind) in enumerate(fields):
            ry = row_y(y, i)
            if i % 2 == 1:
                boxes.append(f'<rect x="{x + 1}" y="{ry}" width="{w - 2}" height="{ROW}" fill="#f6f8fb"/>')
            weight = "bold" if kind == "pk" else "normal"
            tag = "PK" if kind == "pk" else ("FK" if kind == "fk" else "")
            if tag:
                boxes.append(f'<rect x="{x + 10}" y="{ry + 4}" width="26" height="14" rx="4" class="pill {tag.lower()}"/>')
                boxes.append(f'<text x="{x + 23}" y="{ry + 14.5}" class="tag" text-anchor="middle">{tag}</text>')
            boxes.append(f'<text x="{x + 44}" y="{ry + 15}" class="field" font-weight="{weight}">{escape(f)}</text>')
            boxes.append(f'<text x="{x + w - 12}" y="{ry + 15}" class="type" text-anchor="end">{escape(t)}</text>')

    legend_y = height - 36
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        "<style>",
        "text{font-family:Helvetica,Arial,sans-serif}",
        ".title{font-size:20px;font-weight:700;fill:#1f2a3c}",
        ".sub{font-size:12px;fill:#6b7889}",
        ".head{font-size:14px;font-weight:700;fill:#ffffff}",
        ".field{font-size:12px;fill:#1f2a3c}",
        ".type{font-size:11px;fill:#6b7889}",
        ".tag{font-size:9px;font-weight:700;fill:#ffffff}",
        ".pill.pk{fill:#e0a20e}",
        ".pill.fk{fill:#2c64ad}",
        ".card{font-size:12px;font-weight:700;fill:#3d7fd0}",
        ".legend{font-size:11px;fill:#6b7889}",
        "</style>",
        f'<rect width="{width}" height="{height}" fill="#f3f5f9"/>',
        '<text x="40" y="32" class="title">BioDrug Timesheets · database schema</text>',
        '<text x="40" y="50" class="sub">Tables from app/models.py · 1 = one, N = many · PK primary key, FK foreign key</text>',
        *lines,
        *boxes,
        f'<text x="40" y="{legend_y}" class="legend">Relationships: users 1—N time_entries (user, edited by admin), users 1—N leave_requests (requester, decided by), users 1—N notifications</text>',
        "</svg>",
    ]
    path.write_text("\n".join(svg), encoding="utf-8")


def build_drawio(path: Path):
    cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
    fid = 2
    row_ids = {}
    for name, x, y, fields in TABLES:
        tid = f"t{fid}"; fid += 1
        h = HEADER + len(fields) * ROW + PAD
        style = ("swimlane;fontStyle=1;startSize=30;rounded=1;fillColor=#3d7fd0;"
                 "fontColor=#FFFFFF;strokeColor=#3d7fd0;swimlaneFillColor=#FFFFFF;")
        cells.append(f'<mxCell id="{tid}" value={quoteattr(name)} style="{style}" vertex="1" parent="1">'
                     f'<mxGeometry x="{x}" y="{y}" width="{WIDTH}" height="{h}" as="geometry"/></mxCell>')
        for i, (f, t, kind) in enumerate(fields):
            rid = f"r{fid}"; fid += 1
            row_ids[(name, f)] = rid
            label = f"{'🔑 ' if kind == 'pk' else ''}{f}  :  {t}"
            rstyle = "text;align=left;verticalAlign=middle;spacingLeft=10;html=0;" + ("fontStyle=1;" if kind == "pk" else "")
            cells.append(f'<mxCell id="{rid}" value={quoteattr(label)} style="{rstyle}" vertex="1" parent="{tid}">'
                         f'<mxGeometry x="0" y="{HEADER + i * ROW}" width="{WIDTH}" height="{ROW}" as="geometry"/></mxCell>')
    for pt, pf, ct, cf in RELATIONS:
        eid = f"e{fid}"; fid += 1
        cells.append(
            f'<mxCell id="{eid}" style="edgeStyle=orthogonalEdgeStyle;rounded=0;endArrow=ERmany;endFill=0;'
            f'startArrow=ERone;startFill=0;strokeColor=#6b7889;" edge="1" parent="1" '
            f'source="{row_ids[(pt, pf)]}" target="{row_ids[(ct, cf)]}"><mxGeometry relative="1" as="geometry"/></mxCell>'
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<mxfile host="app.diagrams.net" agent="build_schema.py" version="24.0.0">\n'
        '  <diagram name="Schema" id="schema">\n'
        '    <mxGraphModel dx="1200" dy="800" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" '
        'arrows="1" fold="1" page="1" pageScale="1" pageWidth="1100" pageHeight="900" math="0" shadow="0">\n'
        '      <root>\n        ' + "\n        ".join(cells) + '\n      </root>\n'
        '    </mxGraphModel>\n  </diagram>\n</mxfile>\n'
    )
    path.write_text(xml, encoding="utf-8")


if __name__ == "__main__":
    build_drawio(OUT / "schema.drawio")
    build_svg(OUT / "schema.svg")
    print("wrote", OUT / "schema.drawio", "and", OUT / "schema.svg")
