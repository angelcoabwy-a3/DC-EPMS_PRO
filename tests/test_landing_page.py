"""Polish P3-A: public landing page (decision D4 = A).

Every figure the landing states is derived here from its source, so the
page cannot drift from the platform. The landing is static: no script,
no protected API, no account names.
"""

from __future__ import annotations

import re
import struct
from pathlib import Path

import pytest
import yaml

from backend.auth.session_gate import is_public_path

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def landing() -> str:
    m = re.search(
        r'<div class="view landing" id="view-login" hidden>(.*?)\n            </div>\n', HTML, re.S
    )
    assert m, "landing view not found"
    return m.group(1)


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def test_ups_and_generator_counts_match_the_closed_design(landing):
    plant = yaml.safe_load((ROOT / "config" / "power_plant.yml").read_text(encoding="utf-8"))
    paths = len(plant["design_basis"]["paths"])
    ups = plant["ups"]["units_per_path"] * paths
    gens = plant["generators"]["units_per_path"] * paths
    kv = plant["generators"]["voltage_v"] / 1000
    assert f"{ups} UPS blocks and {gens} generators at {kv:g} kV" in _text(landing)


def test_building_d_rack_count_matches_the_design_model(landing):
    d = yaml.safe_load((ROOT / "config" / "design" / "building_d.yml").read_text(encoding="utf-8"))
    racks = next(v["racks"] for v in d.values() if isinstance(v, dict) and "racks" in v)
    assert f"{racks} racks" in _text(landing)


def test_adr_count_matches_docs(landing):
    n = len(list((ROOT / "docs" / "adr").glob("ADR-*.md")))
    assert re.search(rf"<strong>{n}</strong><span>architecture decision records", landing)


def test_drill_count_matches_the_drill_library(landing):
    n = len(list((ROOT / "config" / "training_drills").glob("DRILL-*.json")))
    assert f"{n} graded drills" in _text(landing)
    assert re.search(rf"<strong>{n}</strong><span>graded operator drills", landing)


def test_test_count_claim_is_a_lower_bound(landing):
    assert "<strong>3,000+</strong>" in landing
    py = sum(
        len(re.findall(r"^\s*(?:async )?def test_", p.read_text(encoding="utf-8"), re.M))
        for p in (ROOT / "tests").rglob("*.py")
    )
    js = sum(
        len(re.findall(r"^\s*(?:it|test)\(", p.read_text(encoding="utf-8"), re.M))
        for p in (ROOT / "tests" / "frontend").glob("*.js")
    )
    assert py + js >= 3000  # parametrised cases make the run count higher


def test_no_account_names_or_scripts_on_the_public_page(landing):
    assert "<script" not in landing
    assert "Demo users" not in HTML
    text = _text(landing)
    # Account ids, or the old "operator / technician / ..." list. The word
    # "operator" alone is ordinary text ("operator drills").
    for name in ("safety_a", "safety_b"):
        assert name not in text, name
    assert not re.search(r"operator\s*/\s*technician", text)
    assert not re.search(r"\bmanager\b", text)


def test_login_hooks_are_kept(landing):
    for hook in (
        'id="login-username"',
        'id="login-password"',
        "data-login-form",
        "data-login-submit",
        "data-login-error",
        "data-login-banner",
    ):
        assert hook in landing, hook


def test_external_links_do_not_leak_the_opener(landing):
    for tag in re.findall(r'<a [^>]*target="_blank"[^>]*>', landing):
        assert 'rel="noopener noreferrer"' in tag


def test_demo_link_points_at_the_public_demo(landing):
    assert 'href="/?demo=1"' in landing


def _webp_size(path: Path) -> tuple[int, int]:
    b = path.read_bytes()
    assert b[:4] == b"RIFF", path
    assert b[8:12] == b"WEBP", path
    chunk = b[12:16]
    if chunk == b"VP8 ":
        w, h = struct.unpack("<HH", b[26:30])
        return w & 0x3FFF, h & 0x3FFF
    if chunk == b"VP8L":
        bits = int.from_bytes(b[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b"VP8X":
        return int.from_bytes(b[24:27], "little") + 1, int.from_bytes(b[27:30], "little") + 1
    raise AssertionError(f"unknown webp chunk {chunk!r}")


def test_screenshots_exist_are_public_and_sized(landing):
    imgs = re.findall(r'<img src="([^"]+)" width="(\d+)" height="(\d+)"', landing)
    assert len(imgs) == 4
    for src, w, h in imgs:
        assert is_public_path(src), src  # served without a session
        path = ROOT / "frontend" / src.lstrip("/")
        assert path.exists(), src
        assert _webp_size(path) == (int(w), int(h)), src
        assert path.stat().st_size < 150_000, f"{src} too heavy for a landing"


def test_every_landing_class_has_a_css_rule(landing):
    css = (ROOT / "frontend" / "assets" / "app.css").read_text(encoding="utf-8")
    classes = {c for attr in re.findall(r'class="([^"]+)"', landing) for c in attr.split()}
    for cls in sorted(c for c in classes if c.startswith("landing")):
        assert f".{cls}" in css, cls


def test_pinned_percentage_channels_stay_within_0_100():
    """DC-EPMS-085: BESS SOC pinned at 100 % read 101 % after jitter."""
    import backend.telemetry_simulator as ts
    from backend.site_model import SiteModel

    site = SiteModel(ROOT / "config" / "site_model.yml")
    site.load()
    sim = ts.TelemetrySimulator(site, seed=3)
    socs = [c for c in sim.get_window(n_samples=1) if c.endswith("_pct")]
    assert socs
    ts.set_state_overlay(lambda: {c: 100.0 for c in socs})
    try:
        for _ in range(20):
            w = sim.get_window(n_samples=5)
            for c in socs:
                assert w[c].max() <= 100.0
                assert w[c].min() >= 0.0
    finally:
        ts.set_state_overlay(None)
