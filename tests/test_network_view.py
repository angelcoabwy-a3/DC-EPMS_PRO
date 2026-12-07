"""Polish P5-B (D12): Network & Zones view contract.

The view (frontend/assets/js/views/network.js) reads GET /api/design/network
and the generated diagram. These tests pin what it consumes, so a change
in the model payload or the generator cannot silently break the view.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.network_model import register_network_routes

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
VIEW = (ROOT / "frontend" / "assets" / "js" / "views" / "network.js").read_text(encoding="utf-8")
SVG = ROOT / "frontend" / "assets" / "img" / "design" / "network_zones.svg"


def _payload() -> dict:
    app = FastAPI()
    register_network_routes(app)
    return TestClient(app).get("/api/design/network").json()


def test_payload_has_every_field_the_view_reads():
    p = _payload()
    for key in (
        "status",
        "provenance",
        "zones",
        "conduits",
        "ot_networks",
        "fabrics",
        "assets",
        "checks",
        "notes",
    ):
        assert key in p, key
    for z in p["zones"]:
        assert {"id", "level", "kind", "sl_t", "name", "assets"} <= set(z)
    for c in p["conduits"]:
        assert {"id", "a", "b", "direction", "protocols"} <= set(c)
    for a in p["assets"]:
        assert {"id", "source", "kind", "path", "zone", "writable"} <= set(a)
    for ph in p["fabrics"]["compute"].values():
        assert {"racks", "gpus", "planes", "gbps_per_gpu", "leaves", "spines"} <= set(ph)
    for ph in p["fabrics"]["front_end"].values():
        assert {"endpoints", "leaves", "spines"} <= set(ph)
    for ph in p["fabrics"]["management"].values():
        assert {"ports_per_rack", "switches"} <= set(ph)
    assert {c["status"] for c in p["checks"]} <= {"PASS", "WARN", "FAIL"}


def test_diagram_ids_match_the_payload_and_it_declares_the_map_height():
    p = _payload()
    root = ET.fromstring(SVG.read_text(encoding="utf-8"))
    ns = "{http://www.w3.org/2000/svg}"
    zones = {e.get("data-id") for e in root.iter(f"{ns}rect") if e.get("class") == "zone"}
    conduits = {e.get("data-id") for e in root.iter(f"{ns}line") if e.get("class") == "conduit"}
    assert zones == {z["id"] for z in p["zones"]}
    assert conduits == {c["id"] for c in p["conduits"]}
    crop = int(root.get("data-diagram-height"))
    assert 0 < crop < float(root.get("viewBox").split()[3])


def test_view_fetches_the_endpoint_and_the_diagram_and_never_writes():
    assert "'/api/design/network'" in VIEW
    assert "'/assets/img/design/network_zones.svg'" in VIEW
    # ADR-006: no POST, PUT, PATCH or DELETE from this view.
    assert not re.search(r"method\s*:\s*['\"](POST|PUT|PATCH|DELETE)", VIEW, re.IGNORECASE)


def test_nav_item_sits_in_ot_and_integration():
    group = HTML[HTML.index('id="nav-group-ot"') : HTML.index('data-nav-group="labs"')]
    assert 'data-route="network"' in group
    assert "Network &amp; Zones" in group
    assert '<div class="view" id="view-network" hidden></div>' in HTML
