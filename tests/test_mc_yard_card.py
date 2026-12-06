"""DC-EPMS-078 and DC-EPMS-079.

078: the Mission Control Yard card states the closed plant design
     (config/power_plant.yml, ADR-013), not the retired 4 x 2 MW / 480 V ATS
     design, and does not claim a live NOMINAL state it does not compute.
079: no user-facing text gives "Q2 2026" (a date now in the past) as the
     Building D target.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")


def _yard_card() -> str:
    m = re.search(
        r'<div class="mc-overlay-card mc-overlay-card-yard".*?DESIGN BASIS</div>', HTML, re.S
    )
    assert m, "Yard card not found or not labelled DESIGN BASIS"
    return m.group(0)


def _val(card: str, key: str) -> str:
    m = re.search(rf'data-yard="{key}">([^<]+)<', card)
    assert m, f"data-yard={key} missing"
    return m.group(1).replace("&times;", "x").replace(" ", "")


@pytest.fixture(scope="module")
def plant() -> dict:
    return yaml.safe_load((ROOT / "config" / "power_plant.yml").read_text(encoding="utf-8"))


def test_generators_match_power_plant(plant):
    g = plant["generators"]
    paths = len(plant["design_basis"]["paths"])
    mw = g["rated_kw"] / 1000.0
    card = _yard_card()
    assert _val(card, "gens") == f"{paths * g['units_per_path']}x{mw:g}MW"
    assert f"gen, {g['units_per_path']} per path" in card


def test_generation_voltage_and_transfer_match_power_plant(plant):
    card = _yard_card()
    kv = plant["generators"]["voltage_v"] / 1000.0
    assert f"{kv:g} kV gen" in card
    assert plant["transfer"]["kind"] == "mv_transfer_controller"
    assert _val(card, "transfer") == "52-U/GM"


def test_utility_voltage_matches_phase1_feeds():
    site = yaml.safe_load((ROOT / "config" / "site_model.yml").read_text(encoding="utf-8"))
    kvs = set()
    for section in site.values():
        if isinstance(section, dict):
            for cid in ("utility_feed_a", "utility_feed_b"):
                c = section.get(cid)
                if isinstance(c, dict) and "voltage_kv" in c:
                    kvs.add(float(c["voltage_kv"]))
    assert kvs == {27.5}
    assert _val(_yard_card(), "utility-kv") == "27.5kV"


def test_retired_design_and_fake_state_are_gone():
    card = _yard_card()
    assert "ATS" not in card
    assert "2 MW genset" not in card
    assert "4&times; 2 MW" not in card
    assert "NOMINAL" not in card


@pytest.mark.parametrize(
    "rel",
    [
        "frontend/index.html",
        "frontend/assets/js/core/asset_engineering.js",
        "frontend/assets/js/views/mission_control.js",
        "backend/multi_agent.py",
    ],
)
def test_no_user_facing_q2_2026_target(rel):
    text = (ROOT / rel).read_text(encoding="utf-8")
    # Comments may keep the history; rendered strings may not.
    code = "\n".join(
        ln for ln in text.splitlines() if not ln.lstrip().startswith(("#", "//", "*", "/*", "<!--"))
    )
    assert not re.search(r"Q2[ -]2026", code), f"{rel} still shows Q2 2026"


def test_pue_targets_phase2_description_has_no_past_date():
    cfg = yaml.safe_load((ROOT / "config" / "pue_targets.yml").read_text(encoding="utf-8"))
    assert "2026" not in cfg["phase_2"]["description"]
