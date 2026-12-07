"""DC-EPMS-084 / ADR-025: human approval steps take role and identity
from the verified session, not from the request body.

Covers the session context middleware, the IAM -> CMMS role mapping, the
central rbac gate, and the real routes of backend/main.py: CMMS work-order
approve / reject, copilot draft approve, procedure activate (a sync route:
the ContextVar must reach the thread pool), procedure architect sign via
the httpOnly cookie, and witness identity.
"""

from __future__ import annotations

import os
import pathlib
import sys

import pytest

PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.auth import session_context as sc  # noqa: E402
from backend.auth.jwt_handler import issue_token, seed_demo_users  # noqa: E402
from backend.auth.models import Role  # noqa: E402
from backend.auth.session_gate import COOKIE_NAME  # noqa: E402
from backend.rbac import require_actor_role  # noqa: E402

GATE = "DC_EPMS_REQUIRE_AUTH"
_TOKENS: dict[str, str] = {}


def _token(username: str) -> str:
    if username not in _TOKENS:
        saved = os.environ.pop(GATE, None)
        try:
            _TOKENS[username] = issue_token(seed_demo_users().find_by_username(username))
        finally:
            if saved is not None:
                os.environ[GATE] = saved
    return _TOKENS[username]


def _bearer(username: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {_token(username)}"}


# ── mapping ─────────────────────────────────────────────────────────────
def test_iam_to_cmms_mapping_is_the_adr_025_table():
    assert sc.IAM_TO_CMMS == {
        Role.L1_OPERATOR: None,
        Role.L2_TECHNICIAN: "TECH_L4",
        Role.SAFETY_OFFICER: "SENIOR_TECH_L5",
        Role.FACILITY_MANAGER: "SME_L6",
    }


def test_role_without_cmms_equivalent_is_denied_not_unclaimed():
    from backend.cmms_models import role_rank

    r = sc.cmms_role_for(Role.L1_OPERATOR)
    assert r  # never None / "": None would mean "gate not enforced"
    assert role_rank(r) == 0


# ── middleware + gate on a bare app ─────────────────────────────────────
@pytest.fixture
def bare_app(monkeypatch):
    monkeypatch.delenv(GATE, raising=False)
    app = FastAPI()
    app.add_middleware(sc.SessionContextMiddleware)

    @app.post("/gate/{rank}")
    async def gate(rank: int, body: dict):
        require_actor_role(body.get("actor_role"), rank, "test action")
        return {"who": sc.effective_identity(body.get("user"))}

    @app.post("/sync")
    def sync_route(body: dict):  # runs in the thread pool
        c = sc.current_claims()
        return {
            "user": c.username if c else None,
            "role": sc.effective_role(body.get("actor_role")),
        }

    return app


def test_session_role_beats_body_claim(bare_app):
    c = TestClient(bare_app)
    r = c.post("/gate/6", headers=_bearer("operator"), json={"actor_role": "SME_L6"})
    assert r.status_code == 403


def test_omitting_the_claim_no_longer_skips_the_gate_with_a_session(bare_app):
    c = TestClient(bare_app)
    r = c.post("/gate/5", headers=_bearer("technician"), json={})
    assert r.status_code == 403


def test_sufficient_session_passes_and_identity_is_the_session_user(bare_app):
    c = TestClient(bare_app)
    r = c.post("/gate/6", headers=_bearer("manager"), json={"user": "someone-else"})
    assert r.status_code == 200
    assert r.json()["who"] == "manager"


def test_cookie_session_is_honoured(bare_app):
    c = TestClient(bare_app)
    c.cookies.set(COOKIE_NAME, _token("operator"))
    r = c.post("/gate/4", json={"actor_role": "SME_L6"})
    assert r.status_code == 403


def test_invalid_token_is_401_never_body_fallback(bare_app):
    c = TestClient(bare_app)
    r = c.post(
        "/gate/4", headers={"Authorization": "Bearer not-a-jwt"}, json={"actor_role": "SME_L6"}
    )
    assert r.status_code == 401


def test_gate_on_without_session_is_401(bare_app, monkeypatch):
    monkeypatch.setenv(GATE, "1")
    r = TestClient(bare_app).post("/gate/4", json={"actor_role": "SME_L6"})
    assert r.status_code == 401


def test_dev_mode_keeps_the_legacy_body_rule(bare_app):
    c = TestClient(bare_app)
    assert c.post("/gate/5", json={"actor_role": "SME_L6"}).status_code == 200
    assert c.post("/gate/5", json={"actor_role": "TECH_L4"}).status_code == 403


def test_context_reaches_sync_routes_in_the_thread_pool(bare_app):
    r = TestClient(bare_app).post(
        "/sync", headers=_bearer("safety_a"), json={"actor_role": "SME_L6"}
    )
    assert r.json() == {"user": "safety_a", "role": "SENIOR_TECH_L5"}


def test_context_does_not_leak_between_requests(bare_app):
    c = TestClient(bare_app)
    c.post("/sync", headers=_bearer("manager"), json={})
    r = c.post("/sync", json={"actor_role": "TECH_L4"})
    assert r.json() == {"user": None, "role": "TECH_L4"}


def test_resolve_claims_verifies_an_explicit_header_without_middleware(monkeypatch):
    monkeypatch.delenv(GATE, raising=False)
    claims = sc.resolve_claims(f"Bearer {_token('safety_a')}")
    assert claims.username == "safety_a"
    with pytest.raises(HTTPException) as ei:
        sc.resolve_claims("Bearer nope")
    assert ei.value.status_code == 401


# ── the real application ────────────────────────────────────────────────
@pytest.fixture(scope="module")
def main_mod():
    import main

    return main


@pytest.fixture
def client(main_mod, monkeypatch):
    monkeypatch.delenv(GATE, raising=False)
    c = TestClient(main_mod.app)
    yield c
    c.close()


class _StubRepo:
    """Records the identity the route signs with."""

    def __init__(self):
        self.calls: list[tuple[str, str, str]] = []

    async def transition_status_async(self, wo_id, status, cet_id, **kw):
        self.calls.append((wo_id, status, cet_id))

        class _WO:
            def model_dump(self, mode="json"):
                return {"work_order_id": wo_id, "status": status, "approved_by_cet": cet_id}

        return _WO()


@pytest.fixture
def stub_repo():
    return _StubRepo()


@pytest.fixture
def cmms_client(stub_repo, monkeypatch):
    """The real CMMS router (mounted by main.py at lifespan) on a bare app
    with the session context middleware, as in production."""
    from backend.cmms_routes import router

    monkeypatch.delenv(GATE, raising=False)
    app = FastAPI()
    app.add_middleware(sc.SessionContextMiddleware)
    app.include_router(router)
    app.state.cmms_repo = stub_repo
    return TestClient(app)


class TestWorkOrderApproval:
    def test_technician_cannot_approve_by_claiming_sme_l6(self, cmms_client, stub_repo):
        client = cmms_client
        r = client.post(
            "/api/cmms/work-orders/WO-1/approve",
            headers=_bearer("technician"),
            json={"cet_id": "manager", "actor_role": "SME_L6"},
        )
        assert r.status_code == 403
        assert stub_repo.calls == []

    def test_safety_officer_approves_and_signs_as_self(self, cmms_client, stub_repo):
        r = cmms_client.post(
            "/api/cmms/work-orders/WO-2/approve",
            headers=_bearer("safety_a"),
            json={"cet_id": "manager", "actor_role": "TECH_L4"},
        )
        assert r.status_code == 200, r.text
        assert stub_repo.calls == [("WO-2", "approved", "safety_a")]

    def test_reject_uses_session_identity(self, cmms_client, stub_repo):
        r = cmms_client.post(
            "/api/cmms/work-orders/WO-3/reject",
            headers=_bearer("manager"),
            json={"cet_id": "intern", "rejection_reason": "scope unclear"},
        )
        assert r.status_code == 200, r.text
        assert stub_repo.calls == [("WO-3", "rejected", "manager")]


class TestCopilotDraftApproval:
    def test_no_role_with_low_session_is_refused(self, client):
        r = client.post(
            "/api/agent/draft/none/approve", headers=_bearer("operator"), json={"operator": "x"}
        )
        assert r.status_code == 403

    def test_safety_officer_passes_the_gate(self, client):
        r = client.post(
            "/api/agent/draft/none/approve", headers=_bearer("safety_a"), json={"operator": "x"}
        )
        assert r.status_code == 409  # gate passed; the draft does not exist

    def test_gate_on_without_session_is_401(self, client, monkeypatch):
        monkeypatch.setenv(GATE, "1")
        r = client.post(
            "/api/agent/draft/none/approve", json={"operator": "x", "actor_role": "SME_L6"}
        )
        assert r.status_code == 401


class TestProcedureActivate:
    def _draft(self, client):
        from backend.site_model import get_site_model
        from backend.site_roles import primary_ups

        ups = primary_ups(get_site_model(PROJECT_ROOT), "a") or "ups_a"
        return client.post(
            "/api/procedures/generate", json={"asset_id": ups, "procedure_class": "SOP"}
        ).json()

    def test_technician_session_cannot_promote_by_claiming_sme_l6(self, client):
        d = self._draft(client)
        r = client.post(
            f"/api/procedures/{d['procedure_id']}/activate",
            headers=_bearer("technician"),
            json={"actor_role": "SME_L6", "procedure": d},
        )
        assert r.status_code == 403

    def test_safety_officer_session_promotes_and_is_recorded(self, client):
        d = self._draft(client)
        r = client.post(
            f"/api/procedures/{d['procedure_id']}/activate",
            headers=_bearer("safety_a"),
            json={"actor_role": "TECH_L4", "procedure": d},
        )
        assert r.status_code == 200, r.text
        assert r.json()["activated_by_role"] == "SENIOR_TECH_L5"


def test_architect_sign_reads_the_cookie_session(client):
    """Before: no Authorization header -> body claims trusted even with a
    cookie session. Now the cookie's L2 role is refused for signing."""
    client.cookies.set(COOKIE_NAME, _token("technician"))
    r = client.post(
        "/api/procedures/architect/sign",
        json={
            "draft_id": "d1",
            "doc_type": "SOP",
            "content": "x" * 40,
            "operator_id": "someone",
            "actor_role": "SAFETY_OFFICER",
        },
    )
    assert r.status_code == 403
    assert "SAFETY_OFFICER" in r.json()["detail"]


def test_witness_identity_is_the_session_user(main_mod):
    """Two-person rule: the witness id is the session user, so one account
    cannot satisfy it by typing a second name."""
    app = FastAPI()
    app.add_middleware(sc.SessionContextMiddleware)
    seen = {}

    @app.post("/w")
    async def w(request: Request, body: dict):
        seen["witness"] = sc.effective_identity(body.get("witness"), default="")
        return {}

    TestClient(app).post("/w", headers=_bearer("safety_a"), json={"witness": "safety_b"})
    assert seen["witness"] == "safety_a"
