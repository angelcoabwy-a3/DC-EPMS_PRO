"""Campus site plan (polish P3-C, ADR-026).

The plan is an assumption (decision D5) but its unit counts are not:
they come from power_plant.yml and the Building D design model. The
validator must catch overlaps, setback breaches, short clearances and
count drift; the committed drawing must match the YAML.
"""

from __future__ import annotations

import copy
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.design_model import get_design
from backend.site_plan import (
    check_plan,
    design_counts,
    expand_rows,
    gap,
    load_plan,
    register_site_plan_routes,
    site_plan_payload,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def plan():
    return load_plan()


@pytest.fixture(scope="module")
def counts():
    return design_counts()


def _status(result, cid):
    return next(c for c in result["checks"] if c["id"] == cid)["status"]


def _row(plan, rid):
    return next(r for r in plan["rows"] if r["id"] == rid)


# ── geometry helper ────────────────────────────────────────────────
def test_gap_between_rectangles():
    a = (0, 0, 10, 10)
    assert gap(a, (13, 0, 20, 10)) == 3  # side by side
    assert gap(a, (0, 14, 10, 20)) == 4  # stacked
    assert gap(a, (13, 14, 20, 20)) == pytest.approx(5)  # diagonal 3-4-5
    assert gap(a, (8, 8, 20, 20)) < 0  # overlap
    assert gap(a, (10, 0, 20, 10)) == 0  # touching


# ── counts come from their owners ──────────────────────────────────
def test_counts_match_power_plant_and_design_model(counts):
    plant = yaml.safe_load((ROOT / "config" / "power_plant.yml").read_text("utf-8"))
    assert counts["phase1_generators_per_path"] == plant["generators"]["units_per_path"]
    assert counts["phase1_paths"] == len(plant["design_basis"]["paths"])
    d = get_design()
    assert counts["building_d_generators_total"] == d["sizing"]["totals"]["generators"]
    blocks = d["sizing"]["totals"]["bess_mwh"] / d["inputs"]["bess"]["block_mwh"]
    assert counts["building_d_bess_blocks_per_path"] * counts["building_d_paths"] == blocks


def test_no_count_is_typed_in_the_plan():
    raw = (ROOT / "config" / "design" / "site_plan.yml").read_text("utf-8")
    plan = yaml.safe_load(raw)
    for row in plan["rows"]:
        assert "count" not in row, row["id"]
        assert row["count_from"]


def test_expanded_units_per_row(plan, counts):
    units = expand_rows(plan, counts)
    by_row = {}
    for u in units:
        by_row[u["row"]] = by_row.get(u["row"], 0) + 1
    assert by_row["gen_p1_a"] == by_row["gen_p1_b"] == counts["phase1_generators_per_path"]
    for rid in ("gen_d_a1", "gen_d_a2", "gen_d_b1", "gen_d_b2"):
        assert by_row[rid] == counts["building_d_generators_per_section"]
    assert by_row["bess_d_a"] == by_row["bess_d_b"] == counts["building_d_bess_blocks_per_path"]
    assert len({u["id"] for u in units}) == len(units)


# ── the committed plan passes ──────────────────────────────────────
def test_committed_plan_passes_every_check(plan):
    r = check_plan(plan)
    bad = [c for c in r["checks"] if c["status"] != "PASS"]
    assert not bad, bad
    assert r["passed"]
    ids = {c["id"] for c in r["checks"]}
    for cid in (
        "SP-SETBACK",
        "SP-CLEARANCE",
        "SP-ROW-PITCH",
        "SP-GEN-P1",
        "SP-GEN-D",
        "SP-GEN-D-SECTIONS",
        "SP-BESS-D",
        "SP-2N-SEPARATION",
        "SP-HALL-D",
    ):
        assert cid in ids


# ── the validator catches what it claims to ────────────────────────
def test_detects_a_setback_breach(plan):
    p = copy.deepcopy(plan)
    next(b for b in p["buildings"] if b["id"] == "building_c")["rect"]["y"] = 5
    assert _status(check_plan(p), "SP-SETBACK") == "FAIL"


def test_detects_an_overlap(plan):
    p = copy.deepcopy(plan)
    next(b for b in p["buildings"] if b["id"] == "building_b")["rect"]["x"] = 70
    r = check_plan(p)
    assert _status(r, "SP-CLEARANCE") == "FAIL"
    assert not r["passed"]


def test_detects_a_generator_too_close_to_a_building(plan):
    p = copy.deepcopy(plan)
    _row(p, "gen_p1_a")["origin"]["y"] = 123  # 3 m from Building A, rule is 6 m
    assert _status(check_plan(p), "SP-CLEARANCE") == "FAIL"


def test_detects_a_tight_row_pitch(plan):
    p = copy.deepcopy(plan)
    _row(p, "gen_d_b1")["pitch"]["x"] = 6.0  # 1.5 m clear
    assert _status(check_plan(p), "SP-ROW-PITCH") == "FAIL"


def test_detects_count_drift(plan, counts):
    c = dict(
        counts, building_d_generators_per_section=counts["building_d_generators_per_section"] + 1
    )
    c["building_d_generators_total"] = counts["building_d_generators_total"]
    assert _status(check_plan(plan, c), "SP-GEN-D") == "FAIL"


def test_detects_paths_placed_together(plan):
    p = copy.deepcopy(plan)
    _row(p, "gen_p1_b")["origin"]["x"] = 100  # 10 m from path A row end, rule is 25 m
    assert _status(check_plan(p), "SP-2N-SEPARATION") == "FAIL"


def test_detects_a_hall_that_does_not_fit(plan):
    p = copy.deepcopy(plan)
    d = next(b for b in p["buildings"] if b["id"] == "building_d")
    d["rect"]["w"], d["rect"]["d"] = 20, 20
    assert _status(check_plan(p), "SP-HALL-D") == "FAIL"


def test_rejects_an_unknown_count_owner(plan, counts):
    p = copy.deepcopy(plan)
    _row(p, "bess_d_a")["count_from"] = "typed_by_hand"
    with pytest.raises(ValueError, match="unknown count_from"):
        expand_rows(p, counts)


# ── provenance and the route ───────────────────────────────────────
def test_payload_says_what_is_assumed():
    p = site_plan_payload()
    assert "ASSUMPTION" in p["provenance"]
    assert "DESIGN CONCEPT" in p["status"]
    assert p["lot_ha"] == pytest.approx(p["lot"]["w"] * p["lot"]["d"] / 10_000)


def test_route_is_read_only():
    app = FastAPI()
    register_site_plan_routes(app)
    c = TestClient(app)
    r = c.get("/api/design/site-plan")
    assert r.status_code == 200
    body = r.json()
    assert body["passed"] is True
    k = design_counts()
    expected = (
        k["phase1_generators_per_path"] * k["phase1_paths"]
        + k["building_d_generators_total"]
        + k["building_d_bess_blocks_per_path"] * k["building_d_paths"]
    )
    assert len(body["units"]) == expected == 18 + 52 + 12
    assert c.post("/api/design/site-plan").status_code == 405


def test_committed_drawing_matches_the_yaml():
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "render_site_plan.py"), "--check"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    assert r.returncode == 0, r.stdout + r.stderr


def test_campus_drill_ids_exist_in_the_plan(plan):
    """P4-B1: core/campus_model.js maps these plan ids to the home drill
    targets; renaming one in the YAML would silently drop a drill."""
    js = (ROOT / "frontend" / "assets" / "js" / "core" / "campus_model.js").read_text("utf-8")
    block = js[
        js.index("export const DRILL_IDS") : js.index("});", js.index("export const DRILL_IDS"))
    ]
    keys = re.findall(r"^\s*(\w+):", block, re.M)
    assert keys == ["building_a", "building_b", "building_d", "utility_sub_p1"]
    ids = {b["id"] for b in plan["buildings"]} | {a["id"] for a in plan["areas"]}
    for k in keys:
        assert k in ids, k
    assert "substation_35kv" in ids  # Building D flow source
