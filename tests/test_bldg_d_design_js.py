"""Drift fence: the Building D numbers the Power SLD draws
(frontend/assets/js/core/bldg_d_design.js) must equal the ADR-021
design model sizing (backend/design_model.py)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend import design_model as dm  # noqa: E402

JS = (PROJECT_ROOT / "frontend/assets/js/core/bldg_d_design.js").read_text(encoding="utf-8")


def _block(name: str) -> str:
    m = re.search(name + r": Object\.freeze\(\{(.*?)\}\)", JS, re.S)
    assert m, f"block {name} not found"
    return m.group(1)


def _num(block: str, key: str) -> float:
    m = re.search(rf"\b{key}: ([0-9.]+)", block)
    assert m, f"{key} not found"
    return float(m.group(1))


def _chain() -> dict:
    return {c["id"]: c for c in dm.get_design()["sizing"]["chain"]}


def test_farm_matches_design():
    g = _chain()["generators"]
    farm = _block("farm")
    assert _num(farm, "sections") == g["sections"]
    assert _num(farm, "perSection") == g["per_section"]
    assert _num(farm, "requiredPerSection") * g["sections"] == g["required_units"]
    assert _num(farm, "unitMw") * 1000 == g["unit"]["value"]
    assert _num(farm, "sectionBusA") == _chain()["gen_bus"]["rating"]["value"]


def test_stepup_matches_design():
    st = _chain()["stepup_transformers"]
    block = _block("stepup")
    assert _num(block, "units") == st["per_path"]
    assert _num(block, "mva") == st["unit"]["value"]


def test_rectifier_matches_design():
    r = _chain()["mv_rectifiers"]
    block = _block("rectifier")
    assert _num(block, "sections") * _num(block, "perSection") == r["per_path"]
    assert _num(block, "perSection") == r["per_section"]
    assert _num(block, "requiredPerSection") == r["required_per_section"]
    assert _num(block, "unitMw") * 1000 == r["unit"]["value"]
