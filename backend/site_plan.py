"""Campus site plan for A3-Alpha (polish P3-C, ADR-026).

Pure module: reads ``config/design/site_plan.yml``, expands the rows of
counted equipment unit by unit, and checks the plan against the files
that own each figure. No I/O besides reading YAML; the FastAPI route is
registered by ``register_site_plan_routes``.

Provenance: the lot and every dimension are ASSUMPTION (operator
decision D5, no real parcel). Unit counts are DESIGN, read from their
owners, never typed in the plan:

* Phase 1 generators: ``config/power_plant.yml`` units_per_path;
* Building D generators per bus section and BESS blocks per path:
  ``backend/design_model.py`` (ADR-021);
* Building A and B floor areas: ``config/site_model_v2.yml`` rooms.

Check statuses follow the design model: PASS, WARN, FAIL.
"""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
_DEFAULT = ROOT / "config" / "design" / "site_plan.yml"
_POWER_PLANT = ROOT / "config" / "power_plant.yml"
_SITE_V2 = ROOT / "config" / "site_model_v2.yml"

KINDS_COUNTED = ("generator", "bess")
EPS = 1e-6


# ── geometry ─────────────────────────────────────────────────────────
def _rect(r: dict[str, Any]) -> tuple[float, float, float, float]:
    """(x0, y0, x1, y1) of a {x, y, w, d} rectangle."""
    x, y, w, d = (float(r[k]) for k in ("x", "y", "w", "d"))
    if w <= 0 or d <= 0:
        raise ValueError(f"rectangle with non-positive size: {r}")
    return x, y, x + w, y + d


def gap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    """Clear distance between two axis-aligned rectangles; negative when
    they overlap (the depth of the overlap along the shallower axis)."""
    dx = max(b[0] - a[2], a[0] - b[2])
    dy = max(b[1] - a[3], a[1] - b[3])
    if dx < 0 and dy < 0:
        return max(dx, dy)
    if dx < 0:
        return dy
    if dy < 0:
        return dx
    return math.hypot(dx, dy)


def _inside(
    inner: tuple[float, float, float, float], outer: tuple[float, float, float, float]
) -> bool:
    return (
        inner[0] >= outer[0] - EPS
        and inner[1] >= outer[1] - EPS
        and inner[2] <= outer[2] + EPS
        and inner[3] <= outer[3] + EPS
    )


# ── owners of the counts ─────────────────────────────────────────────
def design_counts(power_plant: Path = _POWER_PLANT) -> dict[str, Any]:
    """Unit counts read from the files that own them."""
    from backend.design_model import get_design

    plant = yaml.safe_load(power_plant.read_text(encoding="utf-8"))
    d = get_design()
    inp, totals = d["inputs"], d["sizing"]["totals"]
    paths = len(inp["redundancy"]["paths"])
    sections = int(inp["generators"].get("bus_sections_per_path", 1))
    gens_total = int(totals["generators"])
    if gens_total % (paths * sections):
        raise ValueError("Building D generators do not split evenly by path and section")
    blocks_total = float(totals["bess_mwh"]) / float(inp["bess"]["block_mwh"])
    if abs(blocks_total - round(blocks_total)) > EPS or round(blocks_total) % paths:
        raise ValueError("Building D BESS energy is not a whole number of blocks per path")
    return {
        "phase1_generators_per_path": int(plant["generators"]["units_per_path"]),
        "phase1_paths": len(plant["design_basis"]["paths"]),
        "building_d_generators_per_section": gens_total // (paths * sections),
        "building_d_generators_total": gens_total,
        "building_d_bess_blocks_per_path": int(round(blocks_total)) // paths,
        "building_d_bess_mwh": float(totals["bess_mwh"]),
        "building_d_paths": paths,
        "building_d_sections_per_path": sections,
    }


def _floor_areas(site_v2: Path = _SITE_V2) -> dict[str, float]:
    m = yaml.safe_load(site_v2.read_text(encoding="utf-8"))
    return {
        b["id"]: float(sum(float(r.get("area_m2") or 0) for r in b.get("rooms", [])))
        for b in m.get("buildings", [])
    }


def _hall_extent_m() -> tuple[float, float]:
    from backend.design_model import get_design

    ext = get_design()["layout"]["extent_mm"]
    return float(ext["x"]) / 1000.0, float(ext["y"]) / 1000.0


# ── load + expand ────────────────────────────────────────────────────
def load_plan(path: str | Path | None = None) -> dict[str, Any]:
    p = Path(path) if path else _DEFAULT
    plan = yaml.safe_load(p.read_text(encoding="utf-8"))
    if not isinstance(plan, dict) or plan.get("version") != 1:
        raise ValueError(f"{p}: unsupported site plan (version 1 expected)")
    for key in ("lot", "rules", "buildings", "areas", "rows"):
        if key not in plan:
            raise ValueError(f"{p}: missing section {key!r}")
    return plan


def expand_rows(plan: dict[str, Any], counts: dict[str, Any]) -> list[dict[str, Any]]:
    """One object per counted unit: id ``<row>_<nn>``."""
    units: list[dict[str, Any]] = []
    for row in plan["rows"]:
        key = row["count_from"]
        if key not in counts:
            raise ValueError(f"row {row['id']}: unknown count_from {key!r}")
        n = int(counts[key])
        ox, oy = float(row["origin"]["x"]), float(row["origin"]["y"])
        px, py = float(row["pitch"]["x"]), float(row["pitch"]["y"])
        uw, ud = float(row["unit"]["w"]), float(row["unit"]["d"])
        for i in range(n):
            units.append(
                {
                    "id": f"{row['id']}_{i + 1:02d}",
                    "row": row["id"],
                    "kind": row["kind"],
                    "phase": int(row["phase"]),
                    "path": row.get("path"),
                    "rect": {"x": ox + i * px, "y": oy + i * py, "w": uw, "d": ud},
                }
            )
    return units


def _objects(plan: dict[str, Any], units: list[dict[str, Any]]) -> list[dict[str, Any]]:
    objs: list[dict[str, Any]] = []
    for b in plan["buildings"]:
        objs.append(
            {"id": b["id"], "kind": "building", "phase": int(b["phase"]), "rect": b["rect"]}
        )
    for a in plan["areas"]:
        objs.append({"id": a["id"], "kind": "area", "phase": int(a["phase"]), "rect": a["rect"]})
    objs.extend(units)
    return objs


# ── checks ───────────────────────────────────────────────────────────
def _required_gap(a: dict[str, Any], b: dict[str, Any], rules: dict[str, Any]) -> float:
    kinds = {a["kind"], b["kind"]}
    need = float(rules["default_clearance"])
    if kinds == {"generator", "building"}:
        need = max(need, float(rules["generator_to_building"]))
    if kinds == {"bess", "building"}:
        need = max(need, float(rules["bess_to_building"]))
    if kinds == {"bess", "generator"}:
        need = max(need, float(rules["bess_to_generator"]))
    return need


def check_plan(plan: dict[str, Any], counts: dict[str, Any] | None = None) -> dict[str, Any]:
    counts = counts if counts is not None else design_counts()
    units = expand_rows(plan, counts)
    objs = _objects(plan, units)
    rules = plan["rules"]
    lot = plan["lot"]
    sb = lot["setbacks"]
    buildable = (
        float(sb["west"]),
        float(sb["south"]),
        float(lot["w"]) - float(sb["east"]),
        float(lot["d"]) - float(sb["north"]),
    )
    out: list[dict[str, Any]] = []

    def add(cid: str, ok: bool, text: str, warn: bool = False) -> None:
        out.append(
            {"id": cid, "status": "PASS" if ok else ("WARN" if warn else "FAIL"), "detail": text}
        )

    ids = [o["id"] for o in objs]
    dup = sorted({i for i in ids if ids.count(i) > 1})
    add(
        "SP-IDS",
        not dup,
        "object ids are unique" if not dup else f"duplicate ids: {', '.join(dup)}",
    )

    outside = [o["id"] for o in objs if not _inside(_rect(o["rect"]), buildable)]
    add(
        "SP-SETBACK",
        not outside,
        "every object inside the lot minus setbacks"
        if not outside
        else f"outside the buildable area: {', '.join(outside[:8])}",
    )

    # Pairwise clearances. Units of one row are spaced by the row pitch,
    # checked separately (SP-ROW-PITCH).
    tight: list[str] = []
    worst: dict[str, float] = {}
    rects = [(o, _rect(o["rect"])) for o in objs]
    for i in range(len(rects)):
        a, ra = rects[i]
        for j in range(i + 1, len(rects)):
            b, rb = rects[j]
            if a.get("row") and a.get("row") == b.get("row"):
                continue
            g = gap(ra, rb)
            need = _required_gap(a, b, rules)
            key = "-".join(sorted({a["kind"], b["kind"]}))
            worst[key] = min(worst.get(key, math.inf), g)
            if g < need - EPS:
                tight.append(f"{a['id']} / {b['id']} {g:.1f} m < {need:g} m")
    add(
        "SP-CLEARANCE",
        not tight,
        "clearances met (" + ", ".join(f"{k} {v:.1f} m" for k, v in sorted(worst.items())) + ")"
        if not tight
        else f"{len(tight)} pair(s) too close: " + "; ".join(tight[:5]),
    )

    pitch_bad = []
    for row in plan["rows"]:
        px, py = float(row["pitch"]["x"]), float(row["pitch"]["y"])
        uw, ud = float(row["unit"]["w"]), float(row["unit"]["d"])
        clear = (px - uw) if px else (py - ud)
        if (px and py) or clear < float(rules["default_clearance"]) - EPS:
            pitch_bad.append(f"{row['id']} clear {clear:.1f} m")
    add(
        "SP-ROW-PITCH",
        not pitch_bad,
        f"units inside every row at least {rules['default_clearance']} m apart"
        if not pitch_bad
        else "; ".join(pitch_bad),
    )

    # Counts against their owners.
    by_row: dict[str, int] = {}
    for u in units:
        by_row[u["row"]] = by_row.get(u["row"], 0) + 1
    p1 = sum(
        n
        for r, n in by_row.items()
        if _row(plan, r)["kind"] == "generator" and _row(plan, r)["phase"] == 1
    )
    p1_need = counts["phase1_generators_per_path"] * counts["phase1_paths"]
    add("SP-GEN-P1", p1 == p1_need, f"Phase 1 generators placed {p1} = power_plant.yml {p1_need}")
    d_g = sum(
        n
        for r, n in by_row.items()
        if _row(plan, r)["kind"] == "generator" and _row(plan, r)["phase"] == 2
    )
    add(
        "SP-GEN-D",
        d_g == counts["building_d_generators_total"],
        f"Building D generators placed {d_g} = design model {counts['building_d_generators_total']}",
    )
    d_rows = [r for r in plan["rows"] if r["kind"] == "generator" and int(r["phase"]) == 2]
    per_path_sections = {p: sum(1 for r in d_rows if r.get("path") == p) for p in ("a", "b")}
    add(
        "SP-GEN-D-SECTIONS",
        all(v == counts["building_d_sections_per_path"] for v in per_path_sections.values()),
        f"one Building D generator row per 13.8 kV bus section: {per_path_sections}",
    )
    blocks = sum(n for r, n in by_row.items() if _row(plan, r)["kind"] == "bess")
    blocks_need = counts["building_d_bess_blocks_per_path"] * counts["building_d_paths"]
    add(
        "SP-BESS-D",
        blocks == blocks_need,
        f"Building D BESS blocks placed {blocks} = design model {blocks_need} "
        f"({counts['building_d_bess_mwh']:g} MWh installed)",
    )

    # 2N: path A and path B plant of the same phase kept apart.
    sep_need = float(rules["path_separation"])
    seps: dict[int, float] = {}
    for phase in (1, 2):
        pa = [_rect(u["rect"]) for u in units if u["phase"] == phase and u["path"] == "a"]
        pb = [_rect(u["rect"]) for u in units if u["phase"] == phase and u["path"] == "b"]
        if pa and pb:
            seps[phase] = min(gap(x, y) for x in pa for y in pb)
    add(
        "SP-2N-SEPARATION",
        all(v >= sep_need - EPS for v in seps.values()) and bool(seps),
        "path A to path B plant: "
        + ", ".join(f"phase {k} {v:.1f} m" for k, v in sorted(seps.items()))
        + f" (minimum {sep_need:g} m)",
    )

    # Buildings hold what the models put in them.
    areas = _floor_areas()
    for b in plan["buildings"]:
        src = b.get("floor_area_from")
        if src:
            r = b["rect"]
            fp = float(r["w"]) * float(r["d"])
            need = areas.get(src, 0.0)
            add(
                f"SP-AREA-{b['id'].upper()}",
                need > 0 and fp >= need,
                f"{b['label']} footprint {fp:,.0f} m2 >= rooms in site_model_v2 {need:,.0f} m2",
            )
        if b.get("hall_from") == "building_d_design":
            hx, hy = _hall_extent_m()
            r = b["rect"]
            fits = (float(r["w"]) >= hx and float(r["d"]) >= hy) or (
                float(r["w"]) >= hy and float(r["d"]) >= hx
            )
            add(
                "SP-HALL-D",
                fits,
                f"{b['label']} {r['w']} x {r['d']} m holds the DH1 rack extent {hx:g} x {hy:g} m",
            )

    lot_ha = float(lot["w"]) * float(lot["d"]) / 10_000.0
    return {
        "checks": out,
        "units": units,
        "counts": counts,
        "buildable": {
            "x": buildable[0],
            "y": buildable[1],
            "w": buildable[2] - buildable[0],
            "d": buildable[3] - buildable[1],
        },
        "lot_ha": round(lot_ha, 2),
        "passed": all(c["status"] != "FAIL" for c in out),
    }


def _row(plan: dict[str, Any], row_id: str) -> dict[str, Any]:
    for r in plan["rows"]:
        if r["id"] == row_id:
            return {"kind": r["kind"], "phase": int(r["phase"])}
    raise KeyError(row_id)


@lru_cache(maxsize=1)
def _cached(path: str) -> dict[str, Any]:
    plan = load_plan(path)
    return {"plan": plan, **check_plan(plan)}


def site_plan_payload(path: str | Path | None = None) -> dict[str, Any]:
    d = _cached(str(Path(path) if path else _DEFAULT))
    plan = d["plan"]
    return {
        "status": plan.get("status", "DESIGN CONCEPT"),
        "provenance": "ASSUMPTION: lot and dimensions (decision D5); DESIGN: unit counts from their owners",
        "site": plan.get("site"),
        "lot": plan["lot"],
        "lot_ha": d["lot_ha"],
        "buildable": d["buildable"],
        "rules": plan["rules"],
        "buildings": plan["buildings"],
        "areas": plan["areas"],
        "rows": plan["rows"],
        "units": d["units"],
        "counts": d["counts"],
        "checks": d["checks"],
        "passed": d["passed"],
        "notes": plan.get("notes", []),
    }


def register_site_plan_routes(app: Any) -> None:
    """Read-only route (ADR-006)."""

    @app.get("/api/design/site-plan")
    async def get_site_plan() -> dict[str, Any]:
        return site_plan_payload()
