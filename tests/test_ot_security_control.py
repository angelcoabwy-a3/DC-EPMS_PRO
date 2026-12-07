"""DC-EPMS-063: OT Security inventories the plant control surface.

- OT-CTL-03 inventory (routes, devices by kind and authority)
- OT-CTL-04 every control route's handler calls the session-role guard
  (verified from the handler source), and the role source depends on
  the session gate
- OT-CTL-05 ADR-006 agent fence, evaluated at request time
"""

from __future__ import annotations

import os
import pathlib
import sys

import pytest

PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import ot_security as ots  # noqa: E402


def _by_id(checks, cid):
    return next(c for c in checks if c["id"] == cid)


def _facts(**over):
    base = {
        "access": {
            "gate_enabled": True,
            "jwt_secret_from_env": True,
            "user_store_ready": True,
            "users": [],
        },
        "ledger": {"available": False},
        "bms": {"available": False},
        "control": {
            "routes": [{"path": "/api/devices/{device_id}/operate", "guarded": True}],
            "route_count": 1,
            "unguarded": [],
            "unverified": [],
            "devices": {
                "available": True,
                "total": 2,
                "by_kind": {"ups": 2},
                "by_authority": {"AUTO": 1, "LOCAL": 1},
                "select_ttl_s": 30.0,
            },
            "agent_fence": {"modules_scanned": 9, "offenders": []},
        },
        "edge": {"available": False},
        "monitoring": {"traffic_inspection": False, "zones_and_conduits_modelled": False},
    }
    for k, v in over.items():
        base[k] = v
    return base


# ── guard detection ─────────────────────────────────────────────────────
def authorise(request, body, minimum="X"):  # stand-in with the guard's name
    return "x"


def _guarded_handler(request: Request):
    who = authorise(request, {}, minimum="FACILITY_MANAGER")
    return {"who": who}


def _unguarded_handler(request: Request):
    return {"ok": True}


class TestGuardDetection:
    def test_detects_guard_call(self):
        assert ots._handler_calls_guard(_guarded_handler) is True

    def test_detects_missing_guard(self):
        assert ots._handler_calls_guard(_unguarded_handler) is False

    def test_unreadable_source_is_unverified_not_pass(self):
        assert ots._handler_calls_guard(len) is None

    def test_mentioning_the_name_is_not_calling_it(self):
        def handler():
            note = "authorise"  # a string, not a call
            return note

        assert ots._handler_calls_guard(handler) is False


# ── pure check evaluation ───────────────────────────────────────────────
class TestControlChecks:
    def test_inventory_is_info_and_names_authority_modes(self):
        c = _by_id(ots.evaluate_checks(_facts()), "OT-CTL-03")
        assert c["status"] == ots.STATUS_INFO
        assert "1 AUTO" in c["detail"]
        assert "1 LOCAL" in c["detail"]
        assert "30 s" in c["detail"]

    def test_all_guarded_and_gate_on_passes(self):
        c = _by_id(ots.evaluate_checks(_facts()), "OT-CTL-04")
        assert c["status"] == ots.STATUS_PASS

    def test_gate_off_is_a_medium_finding(self):
        f = _facts(access={"gate_enabled": False, "users": []})
        c = _by_id(ots.evaluate_checks(f), "OT-CTL-04")
        assert c["status"] == ots.STATUS_FAIL
        assert c["severity"] == "medium"
        assert "SME_L6" in c["detail"]

    def test_unguarded_route_is_high_even_with_gate_on(self):
        f = _facts()
        f["control"]["unguarded"] = ["/api/devices/{device_id}/explode"]
        c = _by_id(ots.evaluate_checks(f), "OT-CTL-04")
        assert c["status"] == ots.STATUS_FAIL
        assert c["severity"] == "high"
        assert "/explode" in c["detail"]

    def test_unverified_route_is_not_a_pass(self):
        f = _facts()
        f["control"]["unverified"] = ["/api/mv/x"]
        c = _by_id(ots.evaluate_checks(f), "OT-CTL-04")
        assert c["status"] == ots.STATUS_FAIL

    def test_agent_offender_is_critical(self):
        f = _facts()
        f["control"]["agent_fence"] = {"modules_scanned": 9, "offenders": ["agent_copilot.py"]}
        c = _by_id(ots.evaluate_checks(f), "OT-CTL-05")
        assert c["status"] == ots.STATUS_FAIL
        assert c["severity"] == "critical"

    def test_unreadable_control_section_fails_closed(self):
        c = _by_id(ots.evaluate_checks(_facts(control={"error": "boom"})), "OT-CTL-00")
        assert c["status"] == ots.STATUS_FAIL


# ── facts on a synthetic app ────────────────────────────────────────────
def test_control_facts_flag_an_unguarded_route():
    app = FastAPI()

    @app.post("/api/devices/{device_id}/operate")
    async def ok(device_id: str, request: Request):
        authorise(request, {})
        return {}

    @app.post("/api/devices/{device_id}/explode")
    async def bad(device_id: str):
        return {}

    @app.post("/api/rag/query")  # not a control route
    async def other():
        return {}

    f = ots._control_facts(app)
    assert f["route_count"] == 2
    assert f["unguarded"] == ["/api/devices/{device_id}/explode"]
    assert f["devices"] == {"available": False}


def test_agent_fence_scans_real_modules():
    fence = ots._agent_fence()
    assert fence["modules_scanned"] > 5
    assert fence["offenders"] == []


def test_fence_lists_cover_the_device_control_test_fence():
    """The posture check must not be weaker than the test fence."""
    text = (PROJECT_ROOT / "tests" / "test_device_control.py").read_text(encoding="utf-8")
    for name in ots.CONTROL_MODULE_NAMES:
        assert f'"{name}"' in text
    for glob in ('"agent*.py"', '"agents/*.py"', '"optimizer*.py"'):
        assert glob in text


# ── the real application ────────────────────────────────────────────────
@pytest.fixture(scope="module")
def posture():
    import main

    saved = os.environ.pop("DC_EPMS_REQUIRE_AUTH", None)
    try:
        client = TestClient(main.app)
        data = client.get("/api/ot-security/posture").json()
        client.close()
    finally:
        if saved is not None:
            os.environ["DC_EPMS_REQUIRE_AUTH"] = saved
    return data


def test_real_app_has_no_unguarded_control_route(posture):
    """Regression fence: a new control route without the guard fails here."""
    ctl = posture["facts"]["control"]
    assert ctl["route_count"] >= 20
    assert ctl["unguarded"] == []
    assert ctl["unverified"] == []


def test_real_app_inventories_bms_write_and_device_commands(posture):
    paths = {r["path"] for r in posture["facts"]["control"]["routes"]}
    assert "/api/bms/write" in paths
    assert "/api/bms/revert/{entry_id}" in paths
    assert "/api/devices/{device_id}/operate" in paths
    assert "/api/mv/procedures/{procedure_id}/step" in paths


def test_real_app_device_inventory(posture):
    dev = posture["facts"]["control"]["devices"]
    assert dev["available"] is True
    assert dev["total"] > 0
    assert sum(dev["by_authority"].values()) == dev["total"]


def test_real_app_never_exposes_secrets(posture):
    import json

    blob = json.dumps(posture["facts"]["control"]).lower()
    for word in ("password", "token", "secret", "hmac"):
        assert word not in blob
