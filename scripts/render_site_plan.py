"""Render the A3-Alpha campus site plan to SVG (polish P3-C, ADR-026).

Reads config/design/site_plan.yml through backend/site_plan.py (the same
expansion and checks the API serves) and writes
frontend/assets/img/design/site_plan.svg. Deterministic output, so
``--check`` fails when the committed drawing no longer matches the YAML.

Usage:
    python scripts/render_site_plan.py            # write the SVG
    python scripts/render_site_plan.py --check    # drift check, exit 1 on drift
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.site_plan import load_plan, site_plan_payload  # noqa: E402

OUT = ROOT / "frontend" / "assets" / "img" / "design" / "site_plan.svg"

SCALE = 2.4  # px per metre
MARGIN_L, MARGIN_T, MARGIN_R, MARGIN_B = 40, 70, 40, 150

# Operating-layer palette (ISA-101 spirit): grey canvas, colour by class.
COL = {
    "bg": "#0B0D10",
    "lot": "#14181D",
    "line": "#5A6270",
    "text": "#E4E7EB",
    "muted": "#8A93A0",
    "building": "#2A313A",
    "building_d": "#1D2A33",
    "area": "#1C2128",
    "generator": "#B38A2E",
    "bess": "#3F8F6B",
    "path_a": "#00B8D4",
    "path_b": "#A78BFA",
}


def _fmt(v: float) -> str:
    s = f"{v:.1f}"
    return s[:-2] if s.endswith(".0") else s


def _box(r: dict[str, Any], lot_d: float) -> tuple[float, float, float, float]:
    x = MARGIN_L + float(r["x"]) * SCALE
    y = MARGIN_T + (lot_d - float(r["y"]) - float(r["d"])) * SCALE
    return x, y, float(r["w"]) * SCALE, float(r["d"]) * SCALE


def _rect(
    r: dict[str, Any], lot_d: float, fill: str, stroke: str, sw: float = 1.0, extra: str = ""
) -> str:
    x, y, w, h = _box(r, lot_d)
    return (
        f'<rect x="{_fmt(x)}" y="{_fmt(y)}" width="{_fmt(w)}" height="{_fmt(h)}" '
        f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{extra}/>'
    )


def _label(
    r: dict[str, Any], lot_d: float, text: str, size: float = 11, fill: str | None = None
) -> str:
    x, y, w, h = _box(r, lot_d)
    return (
        f'<text x="{_fmt(x + w / 2)}" y="{_fmt(y + h / 2 + size / 3)}" text-anchor="middle" '
        f'font-size="{size}" fill="{fill or COL["text"]}">{escape(text)}</text>'
    )


def render() -> str:
    p = site_plan_payload()
    plan = load_plan()
    lot = plan["lot"]
    lw, ld = float(lot["w"]), float(lot["d"])
    width = int(MARGIN_L + lw * SCALE + MARGIN_R)
    height = int(MARGIN_T + ld * SCALE + MARGIN_B)
    out: list[str] = []
    out.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
        f'height="{height}" font-family="Segoe UI, Roboto, Arial, sans-serif" role="img" '
        f'aria-label="A3-Alpha campus site plan, design concept">'
    )
    out.append(f'<rect width="{width}" height="{height}" fill="{COL["bg"]}"/>')
    out.append(
        f'<text x="{MARGIN_L}" y="30" font-size="18" font-weight="600" fill="{COL["text"]}">'
        "A3-Alpha Toronto Area: campus site plan</text>"
    )
    out.append(
        f'<text x="{MARGIN_L}" y="52" font-size="12" fill="{COL["muted"]}">'
        f"DESIGN CONCEPT, simulated facility. Lot {_fmt(lw)} x {_fmt(ld)} m ({p['lot_ha']:g} ha) and every "
        "dimension are assumptions (decision D5). Unit counts come from the design model.</text>"
    )
    # Lot and buildable area.
    out.append(_rect({"x": 0, "y": 0, "w": lw, "d": ld}, ld, COL["lot"], COL["line"], 1.5))
    b = p["buildable"]
    out.append(_rect(b, ld, "none", COL["line"], 1, ' stroke-dasharray="6 5"'))
    for a in plan["areas"]:
        out.append(_rect(a["rect"], ld, COL["area"], COL["line"]))
        out.append(
            _label(a["rect"], ld, a["label"].split(" (")[0].split(":")[0], 9.5, COL["muted"])
        )
    for bl in plan["buildings"]:
        fill = COL["building_d"] if bl["id"] == "building_d" else COL["building"]
        out.append(_rect(bl["rect"], ld, fill, COL["text"], 1.2))
        out.append(_label(bl["rect"], ld, bl["label"].split(" (")[0], 13))
    for u in p["units"]:
        fill = COL[u["kind"]]
        stroke = COL["path_a"] if u["path"] == "a" else COL["path_b"]
        out.append(_rect(u["rect"], ld, fill, stroke, 1.0))
    # Row captions.
    for row in plan["rows"]:
        first = next(u for u in p["units"] if u["row"] == row["id"])
        n = sum(1 for u in p["units"] if u["row"] == row["id"])
        x, y, _, _ = _box(first["rect"], ld)
        tag = "GEN" if row["kind"] == "generator" else "BESS"
        out.append(
            f'<text x="{_fmt(x)}" y="{_fmt(y - 4)}" font-size="9.5" fill="{COL["muted"]}">'
            f"{tag} {escape(row['path'].upper())} x{n}</text>"
        )
    # North arrow (plan north).
    nx, ny = width - MARGIN_R - 20, MARGIN_T + 30
    out.append(
        f'<path d="M {nx} {ny - 22} L {nx + 8} {ny} L {nx} {ny - 6} L {nx - 8} {ny} Z" '
        f'fill="{COL["text"]}"/><text x="{nx}" y="{ny + 14}" text-anchor="middle" font-size="11" '
        f'fill="{COL["text"]}">N</text>'
    )
    # Scale bar, 50 m.
    sy = MARGIN_T + ld * SCALE + 30
    sx = MARGIN_L
    out.append(
        f'<line x1="{sx}" y1="{sy}" x2="{_fmt(sx + 50 * SCALE)}" y2="{sy}" stroke="{COL["text"]}" '
        f'stroke-width="2"/><text x="{_fmt(sx + 50 * SCALE + 8)}" y="{sy + 4}" font-size="11" '
        f'fill="{COL["text"]}">50 m</text>'
    )
    # Legend.
    lx, ly = MARGIN_L + 180, sy - 6
    items = [
        (COL["generator"], COL["path_a"], "Generator, path A"),
        (COL["generator"], COL["path_b"], "Generator, path B"),
        (COL["bess"], COL["line"], "BESS block (2.5 MWh)"),
        ("none", COL["line"], "Setback line (dashed)"),
    ]
    for i, (fill, stroke, text) in enumerate(items):
        x = lx + i * 190
        dash = ' stroke-dasharray="4 3"' if fill == "none" else ""
        out.append(
            f'<rect x="{x}" y="{ly}" width="14" height="12" fill="{fill}" stroke="{stroke}" '
            f'stroke-width="1.5"{dash}/><text x="{x + 20}" y="{ly + 10}" font-size="11" '
            f'fill="{COL["text"]}">{escape(text)}</text>'
        )
    # Checks summary.
    passed = sum(1 for c in p["checks"] if c["status"] == "PASS")
    out.append(
        f'<text x="{MARGIN_L}" y="{sy + 34}" font-size="11" fill="{COL["muted"]}">'
        f"Validator (backend/site_plan.py): {passed} of {len(p['checks'])} checks pass. "
        "Not modelled: Building D heat rejection, roads, fire lanes, drainage, fencing.</text>"
    )
    out.append(
        f'<text x="{MARGIN_L}" y="{sy + 54}" font-size="11" fill="{COL["muted"]}">'
        "Setbacks and clearances are assumptions to verify against the zoning by-law, NFPA 37 and "
        "NFPA 855 editions in force.</text>"
    )
    out.append("</svg>")
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="fail when the committed SVG is stale")
    args = ap.parse_args()
    p = site_plan_payload()
    if not p["passed"]:
        for c in p["checks"]:
            if c["status"] == "FAIL":
                print(f"[FAIL] {c['id']}: {c['detail']}")
        return 1
    svg = render()
    if args.check:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != svg:
            print(f"[FAIL] {OUT.relative_to(ROOT)} is stale; run scripts/render_site_plan.py")
            return 1
        print(f"[OK] {OUT.relative_to(ROOT)} matches config/design/site_plan.yml")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(svg, encoding="utf-8", newline="\n")
    print(f"[OK] wrote {OUT.relative_to(ROOT)} ({len(svg):,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
