"""Network and IT layer design (polish P5-A1, ADR-027).

Every site-model component and BMS tag sits in a zone; the conduits keep
2N, the DMZ and IT isolation; fabric sizes follow the rack counts owned
elsewhere; OT Security reads the same model. The validator must catch
what it claims to catch.
"""

from __future__ import annotations

import copy

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.network_model import (
    ROOT,
    assign_assets,
    check_network,
    load_network,
    network_payload,
    ot_security_facts,
    path_of,
    register_network_routes,
    shared_feeds,
    size_fabrics,
)
from backend.ot_security import evaluate_checks


@pytest.fixture(scope="module")
def net():
    return load_network()


def _status(result, cid):
    return next(c for c in result["checks"] if c["id"] == cid)["status"]


# ── assignment ──────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("asset_id", "expected"),
    [
        ("ups_a_03", "a"),
        ("unit_sub_b_01", "b"),
        ("mv_rectifier_d", "a"),
        ("mv_rectifier_d_b", "b"),
        ("utility_feed_d_b", "b"),
        ("bess_d_b_01", "b"),
        ("chiller_1", None),
    ],
)
def test_path_from_the_id(asset_id, expected):
    assert path_of(asset_id) == expected


def test_explicit_path_wins():
    assert path_of("genset_x_01", "b") == "b"


def test_every_component_and_tag_has_a_zone(net):
    a = assign_assets(net)
    assert a["unassigned"] == []
    site = yaml.safe_load((ROOT / "config" / "site_model_v2.yml").read_text("utf-8"))
    tags = yaml.safe_load((ROOT / "config" / "bms_tags.yml").read_text("utf-8"))["tags"]
    assert len(a["assets"]) + len(a["logical"]) == len(site["components"]) + len(tags)


def test_writable_points_are_where_commands_can_reach(net):
    a = assign_assets(net)
    zones = {x["zone"] for x in a["assets"] if x["writable"]}
    assert zones == {"Z-OT-ELEC-A", "Z-OT-ELEC-B", "Z-OT-MECH"}
    assert not [x for x in a["assets"] if x["zone"] == "Z-OT-LIFE" and x["writable"]]


def test_path_b_breakers_land_in_path_b(net):
    a = {x["id"]: x for x in assign_assets(net)["assets"]}
    assert a["PWR.RPP_B1.BREAKER"]["zone"] == "Z-OT-ELEC-B"
    assert a["PWR.UPS_B.Q1_POS"]["zone"] == "Z-OT-ELEC-B"
    assert a["PWR.RPP_A1.BREAKER"]["zone"] == "Z-OT-ELEC-A"


# ── the committed design passes ─────────────────────────────────────
def test_committed_design_passes(net):
    r = check_network(net)
    fails = [c for c in r["checks"] if c["status"] == "FAIL"]
    assert not fails, fails
    assert r["passed"]
    assert r["dmz_bypass"] == []


def test_the_site_model_common_point_is_reported_not_hidden():
    """DC-EPMS-076: Building D generation feeds both paths in the site model."""
    sh = shared_feeds()
    assert sh["common"] == ["gen_farm_d", "mv_bus_d", "stepup_xfmr_d"]
    assert "rpp_d_01" in sh["dual_fed"]
    r = check_network(load_network())
    assert _status(r, "NW-SHARED-FEED") == "WARN"


# ── the validator catches what it claims to ─────────────────────────
def test_detects_a_direct_ot_to_enterprise_conduit(net):
    n = copy.deepcopy(net)
    n["conduits"].append(
        {"id": "C-X", "a": "Z-OT-ELEC-A", "b": "Z-ENT", "direction": "up", "protocols": ["https"]}
    )
    r = check_network(n)
    assert _status(r, "NW-FORBIDDEN") == "FAIL"
    assert r["dmz_bypass"]


def test_detects_a_conduit_between_the_two_paths(net):
    n = copy.deepcopy(net)
    n["conduits"].append(
        {
            "id": "C-X",
            "a": "Z-OT-ELEC-A",
            "b": "Z-OT-ELEC-B",
            "direction": "both",
            "protocols": ["modbus_tcp"],
        }
    )
    assert _status(check_network(n), "NW-FORBIDDEN") == "FAIL"


def test_detects_the_compute_fabric_touching_anything(net):
    n = copy.deepcopy(net)
    n["conduits"].append(
        {
            "id": "C-X",
            "a": "Z-IT-COMPUTE",
            "b": "Z-IT-FE",
            "direction": "both",
            "protocols": ["roce"],
        }
    )
    assert _status(check_network(n), "NW-FORBIDDEN") == "FAIL"


def test_detects_a_writable_zone_without_a_command_path(net):
    n = copy.deepcopy(net)
    for c in n["conduits"]:
        if c["id"] == "C-03":
            c["direction"] = "up"
    assert _status(check_network(n), "NW-WRITE-PATH") == "FAIL"


def test_detects_a_zone_that_cannot_report(net):
    n = copy.deepcopy(net)
    n["conduits"] = [c for c in n["conduits"] if c["id"] != "C-04"]
    assert _status(check_network(n), "NW-TELEMETRY-PATH") == "FAIL"


def test_detects_commands_into_life_safety(net):
    n = copy.deepcopy(net)
    for c in n["conduits"]:
        if c["id"] == "C-04":
            c["direction"] = "both"
    assert _status(check_network(n), "NW-LIFE-RO") == "FAIL"


def test_detects_shared_cable_route(net):
    n = copy.deepcopy(net)
    for x in n["ot_networks"]:
        if x["id"] == "net-ot-elec-b":
            x["route"] = "north cable tray and duct bank A"
    assert _status(check_network(n), "NW-2N-PHYSICAL") == "FAIL"


def test_detects_an_slt_that_breaks_d11(net):
    n = copy.deepcopy(net)
    next(z for z in n["zones"] if z["id"] == "Z-DMZ")["sl_t"] = 2
    assert _status(check_network(n), "NW-SLT-D11") == "FAIL"


def test_detects_an_oversubscribed_fabric(net):
    n = copy.deepcopy(net)
    n["fabrics"]["compute"]["leaf_down_fraction"] = 0.75
    assert _status(check_network(n), "NW-FABRIC-COMPUTE") == "FAIL"


# ── fabric sizing follows the rack counts ───────────────────────────
def test_fabric_sizes_come_from_the_rack_owners(net):
    pue = yaml.safe_load((ROOT / "config" / "pue_targets.yml").read_text("utf-8"))
    bd = yaml.safe_load((ROOT / "config" / "design" / "building_d.yml").read_text("utf-8"))
    f = size_fabrics(net)
    assert f["compute"]["phase_1"]["racks"] == pue["phase_1"]["rack_count"]
    assert f["compute"]["phase_2"]["racks"] == bd["it"]["racks"]


def test_fabric_arithmetic(net):
    f = size_fabrics(net, racks={"pue_targets.phase_1.rack_count": 10, "building_d.it.racks": 20})
    p2 = f["compute"]["phase_2"]
    assert p2["gpus"] == 20 * 72
    assert p2["planes"] == 2  # ConnectX-8 Ethernet mode, 2 x 400G
    assert p2["gbps_per_gpu"] == 800
    assert p2["per_plane"]["leaves"] == -(-1440 // 128)
    assert p2["leaves"] == p2["per_plane"]["leaves"] * 2
    assert f["management"]["phase_2"]["ports_per_rack"] == 18 * 3 + 12


# ── OT Security reads the model ─────────────────────────────────────
def test_ot_security_facts():
    f = ot_security_facts()
    assert f["modelled"] is True
    assert f["valid"] is True
    assert f["dmz_bypass"] == []
    assert f["zones"] == len(load_network()["zones"])


def test_ot_net_02_passes_and_ot_net_03_appears_when_the_model_is_valid():
    facts = {
        "network": ot_security_facts(),
        "monitoring": {"traffic_inspection": False, "zones_and_conduits_modelled": True},
    }
    checks = {c["id"]: c for c in evaluate_checks(facts)}
    assert checks["OT-NET-02"]["status"] == "pass"
    assert checks["OT-NET-03"]["status"] == "pass"
    assert checks["OT-NET-01"]["status"] == "fail"  # no traffic inspection: still honest


def test_ot_net_03_fails_on_a_dmz_bypass():
    facts = {
        "network": {
            "modelled": True,
            "valid": True,
            "dmz_bypass": ["C-X (OT reaches the enterprise only through the DMZ)"],
        },
        "monitoring": {"zones_and_conduits_modelled": True},
    }
    checks = {c["id"]: c for c in evaluate_checks(facts)}
    assert checks["OT-NET-03"]["status"] == "fail"
    assert checks["OT-NET-03"]["severity"] == "high"


def test_invalid_model_keeps_ot_net_02_failing_and_says_why():
    facts = {
        "network": {"modelled": True, "valid": False, "failed_checks": ["NW-ASSETS"]},
        "monitoring": {"zones_and_conduits_modelled": False},
    }
    c = {x["id"]: x for x in evaluate_checks(facts)}["OT-NET-02"]
    assert c["status"] == "fail"
    assert "NW-ASSETS" in c["detail"]


# ── route ───────────────────────────────────────────────────────────
def test_route_is_read_only_and_labelled():
    app = FastAPI()
    register_network_routes(app)
    c = TestClient(app)
    r = c.get("/api/design/network")
    assert r.status_code == 200
    body = r.json()
    assert body["passed"] is True
    assert "DESIGN" in body["provenance"]
    assert sum(z["assets"] for z in body["zones"]) == len(body["assets"])
    assert c.post("/api/design/network").status_code == 405


def test_payload_matches_the_module():
    p = network_payload()
    assert p["decisions"]["D10"].startswith("Scale-out fabric: open multi-vendor Ethernet")
