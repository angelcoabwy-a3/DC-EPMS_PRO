"""DC-EPMS-090 (decision D13): Building D racks are GB300 NVL72.

"GB300 NVL144" is not a product (NVL144 was the first branding of Vera
Rubin, later renamed NVL72). This fence keeps the old label out of code,
config, the UI and current docs. History (CHANGELOG) and the two notes
that explain the correction may still quote it.
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {
    "CHANGELOG.md",
    "docs/adr/ADR-027-network-and-it-layer.md",
    "docs/design/NETWORK_DESIGN.md",
    "tests/test_rack_label.py",
}
SKIP_DIRS = {
    "node_modules",
    "__pycache__",
    "_legacy_backup",
    "data",
    "logs",
    "build",
    "dist",
    "out",
}
SUFFIXES = {".py", ".js", ".html", ".css", ".yml", ".yaml", ".md", ".json", ".toml"}


def _files():
    # os.walk with pruning: never descend into .venv, node_modules or other
    # heavy folders. DC-EPMS-093: the first version used rglob and filtered
    # afterwards, so on the operator's Windows checkout it stat-ed every
    # file in .venv and hit the 30 s pytest timeout.
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for name in filenames:
            if os.path.splitext(name)[1] in SUFFIXES:
                yield (Path(dirpath) / name).relative_to(ROOT)


def test_no_nvl144_label_outside_history():
    hits = []
    for rel in _files():
        if rel.as_posix() in ALLOWED:
            continue
        try:
            text = (ROOT / rel).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if "NVL144" in text:
            hits.append(rel.as_posix())
    assert hits == []


def test_building_d_rack_model_and_provisioned_allocation():
    bd = yaml.safe_load((ROOT / "config" / "design" / "building_d.yml").read_text(encoding="utf-8"))
    assert bd["it"]["rack_model"].startswith("NVIDIA GB300 NVL72")
    assert "provisioned" in bd["it"]["rack_model"]
    assert bd["it"]["rack_kw"] == 200
