"""Polish P3-B: Facility Overview home (decision D1 = A).

The home copy states facts about the plant, the drills and Building D.
Each one is derived here from its source so the page cannot drift.
The DRILL-01 call to action must open the drill, never start it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
HOME_JS = (ROOT / "frontend" / "assets" / "js" / "views" / "home.js").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def home() -> str:
    start = HTML.index('<div class="view" id="view-overview">')
    end = HTML.index("<!-- /view-overview -->")
    return HTML[start:end]


@pytest.fixture(scope="module")
def bands(home: str) -> str:
    return home[home.index('id="home-capabilities"') : home.index('<div class="agent-panel">')]


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).replace("&amp;", "&")


def test_drill_count_matches_the_drill_library(bands):
    n = len(list((ROOT / "config" / "training_drills").glob("DRILL-*.json")))
    m = re.search(r"(\d+) timed switching drills", _text(bands))
    assert m, "drill count sentence missing"
    assert int(m.group(1)) == n


def test_drill_01_copy_matches_its_definition(bands):
    drill = json.loads((ROOT / "config" / "training_drills" / "DRILL-01.json").read_text("utf-8"))
    text = _text(bands)
    assert drill["path"] == "a"
    assert "Run DRILL-01: utility loss on path A" in text
    assert drill["title"].lower().startswith("utility loss on path a")
    # Facts the CTA repeats must be in the drill summary.
    for fact in ("27.5 kV", "UPS bank A", "52-GM"):
        assert fact in drill["summary"], fact
        assert fact in text, fact
    # "written to the ledger": the training session carries a ledger id.
    assert "ledger_entry_id" in (ROOT / "backend" / "training.py").read_text("utf-8")


def test_voltages_match_the_closed_design(bands):
    plant = yaml.safe_load((ROOT / "config" / "power_plant.yml").read_text("utf-8"))
    assert plant["generators"]["voltage_v"] == 13800
    v2 = (ROOT / "config" / "site_model_v2.yml").read_text("utf-8")
    assert "27.5 kV utility intake" in v2
    text = _text(bands)
    assert "27.5 kV utility" in text
    assert "13.8 kV generator bus" in text


def test_building_d_copy_matches_the_design_inputs(bands):
    raw = (ROOT / "config" / "design" / "building_d.yml").read_text("utf-8")
    assert yaml.safe_load(raw)
    text = _text(bands)
    racks = re.search(r"Building D: (\d+) GB300 racks on (\d+) VDC unipolar TN-S", text)
    assert racks, "Building D sentence missing"
    nominal = re.search(r"^\s*nominal_v:\s*(\d+)", raw, re.M)
    assert nominal
    assert int(racks.group(2)) == int(nominal.group(1))
    assert "Design concept" in text


def test_building_d_rack_count_from_yaml(bands):
    raw = (ROOT / "config" / "design" / "building_d.yml").read_text("utf-8")
    m = re.search(r"^\s*racks:\s*(\d+)", raw, re.M)
    assert m
    assert f"Building D: {m.group(1)} GB300 racks" in _text(bands)


def test_no_network_tile_until_the_layer_exists(home):
    assert 'data-home-tile="network"' not in home
    assert "Network" not in _text(home[home.index('id="home-capabilities"') :])


def test_call_to_action_never_starts_a_drill():
    # The home only pre-selects and navigates; /api/training/start stays
    # a human action inside Power & UPS (FACILITY_MANAGER session).
    assert "/api/training" not in HOME_JS
    assert "trStart" not in HOME_JS
    assert "fetch(" not in HOME_JS


def test_home_copy_style(bands, home):
    hdr = home[: home.index('<div id="advisory-zone">')]
    for chunk in (bands, hdr):
        assert "—" not in chunk, "em-dash in home copy"
        assert "&mdash;" not in chunk
    assert "67 MW total" in _text(hdr)
    assert not re.search(r"trif(&aacute;|á|a)sico", HTML)
