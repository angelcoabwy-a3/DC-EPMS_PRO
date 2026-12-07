"""Polish P5-A2: generated network zones diagram and design note (ADR-027)."""

from __future__ import annotations

import importlib.util
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "render_network_diagram.py"


def _load():
    spec = importlib.util.spec_from_file_location("render_network_diagram", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def rnd():
    return _load()


@pytest.fixture(scope="module")
def built(rnd):
    return rnd.build()


@pytest.fixture(scope="module")
def payload(rnd):
    return rnd.network_payload()


def test_committed_files_match_the_model(rnd):
    assert rnd.check() == []


def test_check_cli_exit_code(rnd):
    assert rnd.main(["--check"]) == 0


def test_output_is_deterministic(rnd, built):
    assert rnd.build() == built


def test_svg_is_well_formed_and_labelled(built):
    svg, _ = built
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")
    assert "DESIGN CONCEPT" in svg
    assert "not an IEC 62443-3-2 risk assessment" in svg


def test_every_zone_and_conduit_is_drawn(built, payload):
    svg, _ = built
    drawn_zones = set(re.findall(r'class="zone" data-id="([^"]+)"', svg))
    drawn_conduits = set(re.findall(r'class="conduit" data-id="([^"]+)"', svg))
    assert drawn_zones == {z["id"] for z in payload["zones"]}
    assert drawn_conduits == {c["id"] for c in payload["conduits"]}


def test_forbidden_2n_pair_is_drawn_and_gpu_fabric_marked_isolated(built):
    svg, _ = built
    assert 'class="forbidden" data-a="Z-OT-ELEC-A" data-b="Z-OT-ELEC-B"' in svg
    assert "isolated: no conduit allowed" in svg


def test_no_conduit_touches_the_gpu_fabric(payload):
    assert all("Z-IT-COMPUTE" not in (c["a"], c["b"]) for c in payload["conduits"])


def test_field_zones_sit_below_supervisory_and_dmz(rnd, payload):
    pos = rnd.layout(payload)
    assert pos["Z-OT-ELEC-A"][1] > pos["Z-OT-SCADA"][1] > pos["Z-DMZ"][1] > pos["Z-ENT"][1]
    # The two electrical zones share a row and do not overlap.
    a, b = pos["Z-OT-ELEC-A"], pos["Z-OT-ELEC-B"]
    assert a[1] == b[1]
    assert abs(a[0] - b[0]) >= rnd.BOX_W


def test_no_two_zone_boxes_overlap(rnd, payload):
    pos = list(rnd.layout(payload).values())
    for i, (x1, y1) in enumerate(pos):
        for x2, y2 in pos[i + 1 :]:
            overlap_x = abs(x1 - x2) < rnd.BOX_W
            overlap_y = abs(y1 - y2) < rnd.BOX_H
            assert not (overlap_x and overlap_y)


def test_svg_and_block_are_ascii_without_em_dashes(built):
    for text in built:
        assert "—" not in text
        assert text.isascii()


def test_md_block_lists_every_zone_conduit_and_check(built, payload):
    _, block = built
    for z in payload["zones"]:
        assert f"| {z['id']} |" in block
    for c in payload["conduits"]:
        assert f"| {c['id']} |" in block
    for c in payload["checks"]:
        assert f"| {c['id']} | {c['status']} |" in block


def test_md_block_numbers_come_from_size_fabrics(built, payload):
    _, block = built
    for phase, v in payload["fabrics"]["compute"].items():
        row = f"| {phase} | {v['racks']} | {v['gpus']} | {v['planes']} | {v['gbps_per_gpu']} | {v['leaves']} | {v['spines']} |"
        assert row in block
    for phase, v in payload["fabrics"]["management"].items():
        assert f"| {phase} | {v['racks']} | {v['ports_per_rack']} |" in block


def test_md_narrative_outside_the_markers_is_kept(rnd):
    md = rnd.MD_OUT.read_text(encoding="utf-8")
    assert md.startswith("# A3-Alpha network and IT layer design")
    assert "network_zones.svg" in md
    assert rnd.splice(md, "X").count("## Decisions") == 1


def test_splice_requires_both_markers_once(rnd):
    with pytest.raises(ValueError, match="markers exactly once"):
        rnd.splice("no markers here", "x")
    with pytest.raises(ValueError, match="markers exactly once"):
        rnd.splice(f"{rnd.BEGIN}\n{rnd.BEGIN}\n{rnd.END}", "x")


def test_check_reports_stale_files(rnd, tmp_path):
    svg = tmp_path / "n.svg"
    md = tmp_path / "n.md"
    svg.write_text("<svg/>", encoding="utf-8")
    md.write_text(f"# t\n\n{rnd.BEGIN}\nold\n{rnd.END}\n", encoding="utf-8")
    problems = rnd.check(svg, md)
    assert any("n.svg is stale" in p for p in problems)
    assert any("generated block is stale" in p for p in problems)


def test_check_reports_missing_markers_and_files(rnd, tmp_path):
    md = tmp_path / "n.md"
    md.write_text("# no markers\n", encoding="utf-8")
    assert any("markers" in p for p in rnd.check(tmp_path / "missing.svg", md))
    assert any("is missing" in p for p in rnd.check(tmp_path / "x.svg", tmp_path / "none.md"))


def test_crlf_checkout_is_not_drift(rnd, built, tmp_path):
    """Windows checkouts with core.autocrlf=true get CRLF; that is not drift."""
    svg, block = built
    md_text = rnd.splice(rnd.MD_OUT.read_text(encoding="utf-8"), block)
    svg_p = tmp_path / "n.svg"
    md_p = tmp_path / "n.md"
    svg_p.write_bytes(svg.replace("\n", "\r\n").encode("utf-8"))
    md_p.write_bytes(md_text.replace("\n", "\r\n").encode("utf-8"))
    assert rnd.check(svg_p, md_p) == []


def test_adr_027_links_the_diagram_and_the_note():
    adr = (ROOT / "docs" / "adr" / "ADR-027-network-and-it-layer.md").read_text(encoding="utf-8")
    assert "network_zones.svg" in adr
    assert "NETWORK_DESIGN.md" in adr
