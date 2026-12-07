"""DC-EPMS-065: /api/bms/write and /api/bms/revert take the role AND the
identity from the session token, not from the request body.

Exercises the real endpoints of backend/main.py (TestClient without the
lifespan, as tests/test_smoke.py does). Before the fix, any authenticated
user who sent ``{"actor_role": "SME_L6"}`` could actuate a breaker tag,
and the ``user`` field written to the audit trail was whatever the body
said.
"""

from __future__ import annotations

import os
import pathlib
import sys

import pytest

PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from backend.auth.jwt_handler import issue_token, seed_demo_users  # noqa: E402

GATE = "DC_EPMS_REQUIRE_AUTH"


@pytest.fixture(scope="module")
def app_and_bms():
    import main

    if not main.BMS_AVAILABLE:
        pytest.skip("BMS connector not available in this environment")
    bms = main.get_bms(main.PROJECT_ROOT)
    tag = next((t for t in bms.tags.values() if t.writable), None)
    if tag is None:
        pytest.skip("no writable BMS tag in this site model")
    return main.app, bms, tag


@pytest.fixture
def client(app_and_bms, monkeypatch):
    monkeypatch.delenv(GATE, raising=False)
    app, _, _ = app_and_bms
    c = TestClient(app)
    yield c
    c.close()


_TOKENS: dict[str, str] = {}


def _bearer(username: str) -> dict[str, str]:
    """Token for a demo user. Seeded with the gate OFF: on a gated
    deployment the seeder refuses repository-default passwords."""
    if username not in _TOKENS:
        saved = os.environ.pop(GATE, None)
        try:
            user = seed_demo_users().find_by_username(username)
            _TOKENS[username] = issue_token(user)
        finally:
            if saved is not None:
                os.environ[GATE] = saved
    return {"Authorization": f"Bearer {_TOKENS[username]}"}


def _value_for(tag):
    """A value the connector accepts for this tag."""
    if tag.enum_values:
        return tag.enum_values[0]
    return tag.current_value if tag.current_value is not None else 0


# ── the exploit, closed ─────────────────────────────────────────────────
def test_low_role_token_cannot_claim_sme_l6_in_body(client, app_and_bms, monkeypatch):
    monkeypatch.setenv(GATE, "1")
    _, bms, tag = app_and_bms
    before = len(bms.write_audit_log)
    r = client.post(
        "/api/bms/write",
        headers=_bearer("operator"),
        json={
            "tag_id": tag.id,
            "value": _value_for(tag),
            "actor_role": "SME_L6",
            "user": "manager",
        },
    )
    assert r.status_code == 403
    assert "FACILITY_MANAGER" in r.json()["detail"]
    assert len(bms.write_audit_log) == before  # never reached the connector


@pytest.mark.parametrize("username", ["operator", "technician", "safety_a"])
def test_every_role_below_facility_manager_is_refused(client, app_and_bms, monkeypatch, username):
    monkeypatch.setenv(GATE, "1")
    _, _, tag = app_and_bms
    r = client.post(
        "/api/bms/write",
        headers=_bearer(username),
        json={"tag_id": tag.id, "value": _value_for(tag), "actor_role": "SME_L6"},
    )
    assert r.status_code == 403


def test_facility_manager_token_writes_without_a_body_role(client, app_and_bms, monkeypatch):
    monkeypatch.setenv(GATE, "1")
    _, bms, tag = app_and_bms
    r = client.post(
        "/api/bms/write",
        headers=_bearer("manager"),
        json={"tag_id": tag.id, "value": _value_for(tag)},
    )
    assert r.status_code not in (401, 403), r.text


def test_audit_identity_comes_from_the_token_not_the_body(client, app_and_bms, monkeypatch):
    monkeypatch.setenv(GATE, "1")
    _, bms, tag = app_and_bms
    before = len(bms.write_audit_log)
    client.post(
        "/api/bms/write",
        headers=_bearer("manager"),
        json={"tag_id": tag.id, "value": _value_for(tag), "user": "someone-else"},
    )
    if len(bms.write_audit_log) == before:
        pytest.skip("write routed through the ledger seam; connector audit not reached")
    assert bms.write_audit_log[-1].user == "manager"


def test_gate_on_without_token_is_401(client, app_and_bms, monkeypatch):
    monkeypatch.setenv(GATE, "1")
    _, _, tag = app_and_bms
    r = client.post("/api/bms/write", json={"tag_id": tag.id, "value": 1, "actor_role": "SME_L6"})
    assert r.status_code == 401


# ── local development (gate off, no token): legacy rule kept ────────────
def test_dev_mode_body_role_sme_l6_still_accepted(client, app_and_bms):
    _, _, tag = app_and_bms
    r = client.post(
        "/api/bms/write",
        json={"tag_id": tag.id, "value": _value_for(tag), "actor_role": "SME_L6"},
    )
    assert r.status_code not in (401, 403), r.text


def test_dev_mode_without_role_is_refused(client, app_and_bms):
    _, _, tag = app_and_bms
    r = client.post("/api/bms/write", json={"tag_id": tag.id, "value": 1})
    assert r.status_code == 403


def test_dev_mode_token_still_wins_over_body(client, app_and_bms):
    """Gate off but a token is sent: the token role decides."""
    _, _, tag = app_and_bms
    r = client.post(
        "/api/bms/write",
        headers=_bearer("operator"),
        json={"tag_id": tag.id, "value": 1, "actor_role": "SME_L6"},
    )
    assert r.status_code == 403


# ── revert: same guard ──────────────────────────────────────────────────
def test_revert_refuses_low_role_token_with_body_sme_l6(client, monkeypatch):
    monkeypatch.setenv(GATE, "1")
    r = client.post(
        "/api/bms/revert/any-entry",
        headers=_bearer("technician"),
        json={"actor_role": "SME_L6", "user": "manager"},
    )
    assert r.status_code == 403


def test_revert_passes_auth_for_facility_manager(client, monkeypatch):
    monkeypatch.setenv(GATE, "1")
    r = client.post("/api/bms/revert/any-entry", headers=_bearer("manager"), json={})
    # Auth passes; the request then fails on the missing ledger / entry.
    assert r.status_code not in (401, 403), r.text


# ── DC-EPMS-083: boolean enum tags no longer crash the connector ────────
def test_binary_tag_write_is_validated_not_crashed(app_and_bms):
    _, bms, _ = app_and_bms
    tag = next(
        (
            t
            for t in bms.tags.values()
            if t.writable and t.enum_values and any(isinstance(v, bool) for v in t.enum_values)
        ),
        None,
    )
    if tag is None:
        pytest.skip("no boolean-enum writable tag")
    ok, msg = bms.write(tag.id, "not-a-state", user="test")
    assert ok is False
    assert "Must be one of" in msg
    ok, _ = bms.write(tag.id, tag.enum_values[0], user="test")
    assert ok is True
