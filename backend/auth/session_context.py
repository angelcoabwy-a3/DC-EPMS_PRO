"""
backend/auth/session_context.py
===============================
DC-EPMS-084, ADR-025 -- one verified session per request, visible to
every authorization gate.

Problem
-------
The human approval steps (CMMS work-order approve / reject, copilot
draft approve / reject, procedure activate / start / witness, LOTO
audit, ...) authorised on a role CLAIMED in the request body, and two
of the gates were "enforce-when-present": a request with no role at all
was not gated. Identity fields (``cet_id``, ``operator``, ``witness``)
also came from the body, so the two-person rule could be met by typing a
second name.

Fix
---
``SessionContextMiddleware`` extracts the session token on every request
(``Authorization: Bearer`` header or the gate's httpOnly cookie, the same
extraction as ``session_gate``), verifies it and stores the claims in a
ContextVar. Gates read it through:

- :func:`effective_role` -- the role to enforce for this request: the
  session's role mapped to the CMMS ladder when a session exists; the
  body claim only in local development (no token AND gate off);
- :func:`effective_identity` -- the session username when a session
  exists; the body field otherwise (local development only);
- :func:`current_claims` / :func:`token_invalid`.

A token that is present but invalid never falls back to the body: the
gates answer 401.

Role ladders
------------
Sessions use the IAM ladder (``backend.auth.models.Role``); the CMMS and
procedure gates use the technician ladder (``backend.cmms_models.UserRole``,
rank 4-6). ``IAM_TO_CMMS`` maps one onto the other (ADR-025):

    L1_OPERATOR       -> no CMMS role (rank 0): views, alarm acknowledgement
    L2_TECHNICIAN     -> TECH_L4         executes SOPs, drafts WOs and MOPs
    SAFETY_OFFICER    -> SENIOR_TECH_L5  approves standard WOs / MOPs, witnesses
    FACILITY_MANAGER  -> SME_L6          high-risk approvals, raw control writes
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

from fastapi import HTTPException

from backend.auth.models import Role, TokenClaims

__all__ = [
    "IAM_TO_CMMS",
    "SessionContextMiddleware",
    "cmms_role_for",
    "current_claims",
    "effective_identity",
    "effective_role",
    "require_session_or_dev",
    "resolve_claims",
    "token_invalid",
]

IAM_TO_CMMS: dict[Role, str | None] = {
    Role.L1_OPERATOR: None,
    Role.L2_TECHNICIAN: "TECH_L4",
    Role.SAFETY_OFFICER: "SENIOR_TECH_L5",
    Role.FACILITY_MANAGER: "SME_L6",
}

_claims: ContextVar[TokenClaims | None] = ContextVar("dc_epms_session_claims", default=None)
_invalid: ContextVar[bool] = ContextVar("dc_epms_session_invalid", default=False)


def cmms_role_for(role: Role) -> str:
    """CMMS role string for an IAM role. A role with no CMMS equivalent
    returns its IAM value, which ranks 0 on the CMMS ladder: it is
    DENIED by every gate, never treated as 'no claim'."""
    mapped = IAM_TO_CMMS.get(role)
    return mapped if mapped is not None else role.value


def current_claims() -> TokenClaims | None:
    return _claims.get()


def token_invalid() -> bool:
    return _invalid.get()


def require_session_or_dev() -> TokenClaims | None:
    """Claims of the verified session, or None in local development.

    Raises 401 when a token was sent but is invalid, or when the session
    gate is on and there is no session. Returns None only with no token
    AND the gate off: the caller may then use its legacy body claim.
    """
    claims = _claims.get()
    if claims is not None:
        return claims
    if _invalid.get():
        raise HTTPException(401, "invalid session token")
    from backend.auth.session_gate import gate_enabled

    if gate_enabled():
        raise HTTPException(401, "authentication required")
    return None


def resolve_claims(authorization: str | None = None) -> TokenClaims | None:
    """Like require_session_or_dev, but also verifies an explicit
    ``Authorization`` header value when the middleware is not mounted
    (routers tested on a bare FastAPI app). Never falls back from an
    invalid token to the body."""
    claims = _claims.get()
    if claims is not None:
        return claims
    if authorization and not _invalid.get():
        if not authorization.startswith("Bearer "):
            raise HTTPException(401, "Authorization must use Bearer scheme")
        token = authorization[len("Bearer ") :].strip()
        if not token:
            raise HTTPException(401, "empty bearer token")
        from backend.auth.jwt_handler import TokenError, verify_token

        try:
            return verify_token(token)
        except TokenError as exc:
            raise HTTPException(401, f"invalid token: {exc}") from exc
    return require_session_or_dev()


def effective_role(body_role: str | None) -> str | None:
    """The role to enforce on the CMMS ladder for this request."""
    claims = require_session_or_dev()
    if claims is not None:
        return cmms_role_for(claims.role)
    return body_role


def effective_identity(body_identity: Any, default: str = "anonymous") -> str:
    """Who is acting: the session username, or the body field in dev."""
    claims = require_session_or_dev()
    if claims is not None:
        return claims.username
    text = str(body_identity).strip() if body_identity is not None else ""
    return text or default


class SessionContextMiddleware:
    """Pure ASGI middleware: verify the session token once per request
    and publish the claims to the gates. Never rejects on its own (the
    session gate does that); it only records what it found."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        from backend.auth.jwt_handler import TokenError, verify_token
        from backend.auth.session_gate import _extract_token

        claims: TokenClaims | None = None
        invalid = False
        token = _extract_token(scope)
        if token:
            try:
                claims = verify_token(token)
            except TokenError:
                invalid = True
        t1 = _claims.set(claims)
        t2 = _invalid.set(invalid)
        try:
            await self.app(scope, receive, send)
        finally:
            _claims.reset(t1)
            _invalid.reset(t2)
