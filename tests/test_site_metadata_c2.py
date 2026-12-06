"""DC-EPMS-061: site metadata follows Path C2 (67 MW IT), not the old 40 / 56 MW.

The IT figure is derived from config/pue_targets.yml (rack_count x rack_kw
per phase) and the facility figure from the same file's design PUE targets.
Both site models (legacy and v2) must carry the same values.
"""

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def _load(rel: str) -> dict:
    return yaml.safe_load((ROOT / rel).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def pue() -> dict:
    return _load("config/pue_targets.yml")


def _expected(pue: dict) -> tuple[float, float]:
    it_mw = 0.0
    facility_mw = 0.0
    for phase in ("phase_1", "phase_2"):
        p = pue[phase]
        mw = p["rack_count"] * p["rack_kw"] / 1000.0
        it_mw += mw
        facility_mw += mw * p["target_pue"]
    return it_mw, facility_mw


@pytest.mark.parametrize("rel", ["config/site_model.yml", "config/site_model_v2.yml"])
def test_site_capacity_matches_path_c2(rel: str, pue: dict) -> None:
    site = _load(rel)["site"]
    it_mw, facility_mw = _expected(pue)
    assert site["it_capacity_mw"] == pytest.approx(it_mw, abs=0.01)
    assert site["total_capacity_mw"] == pytest.approx(facility_mw, abs=0.01)


def test_path_c2_it_total_rounds_to_67_mw(pue: dict) -> None:
    it_mw, _ = _expected(pue)
    assert round(it_mw) == 67


def test_old_40_56_figures_are_gone() -> None:
    text = (ROOT / "config/site_model.yml").read_text(encoding="utf-8")
    assert "40 MW IT design load" not in text
    site = _load("config/site_model.yml")["site"]
    assert site["it_capacity_mw"] != 40.0
    assert site["total_capacity_mw"] != 56.0
