"""
backend/ot_security.py
======================
Release R2-A -- OT Security posture (replaces the "Morpheus OT" stub).

Honest scope
------------
This module does NOT inspect network traffic and there is no NVIDIA
Morpheus pipeline behind it. It reports the cyber-physical posture
the platform can actually prove about itself from in-process state:

  access      session gate, JWT secret source, seeded users and
              whether each still uses a repository-default password
  ledger      Forensic Ledger chain verification (ADR-011), key
              source, persistence backend
  bms         control-surface inventory (writable tags by protocol)
              and the BMS write audit buffer (accepted vs denied)
  control     plant control surface (DC-EPMS-063): every route that
              changes the simulated plant or the BMS, whether its
              handler calls the session-role guard, the devices by
              control authority, and the ADR-006 agent fence
  edge        Modbus edge-gateway ingest counters
  monitoring  what is NOT monitored, stated as a finding

Every check is deterministic Python -- no LLM in the path (S-DET-01).
The endpoint is read-only (ADR-006) and never returns a secret, a
password, a hash or a token: only booleans, counts and names.

Standard references
-------------------
Each check names the IEC 62443-3-3 system requirement (SR) it relates
to. This is a design-time mapping made by reading the requirement
titles; it is NOT a conformance assessment and the platform makes no
compliance claim ("designed following IEC 62443 principles").
"""

from __future__ import annotations

import ast
import inspect
import logging
import os
import re
import textwrap
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request

log = logging.getLogger(__name__)

__all__ = [
    "DISCLAIMER",
    "SEVERITY_ORDER",
    "collect_facts",
    "evaluate_checks",
    "register_ot_security_routes",
    "summarise",
]

DISCLAIMER = (
    "Self-reported posture of this platform instance. No network traffic "
    "is inspected and no intrusion detection is deployed. IEC 62443-3-3 "
    "references are a design-time mapping, not a conformance assessment."
)

SEVERITY_ORDER = ("critical", "high", "medium", "low")

STATUS_FAIL = "fail"
STATUS_PASS = "pass"
STATUS_INFO = "info"

_AUDIT_RECENT_LIMIT = 12


# ─────────────────────────────────────────────────────────────────────
#  Facts -- read app state, never raise
# ─────────────────────────────────────────────────────────────────────
def _access_facts(app: FastAPI) -> dict[str, Any]:
    from backend.auth.jwt_handler import ENV_JWT_SECRET, ENV_PASSWORD_PREFIX
    from backend.auth.session_gate import gate_enabled

    store = getattr(app.state, "user_store", None)
    users: list[dict[str, str]] = []
    if store is not None:
        for user in store.all_users():
            override = os.environ.get(ENV_PASSWORD_PREFIX + user.username.upper(), "")
            users.append(
                {
                    "username": user.username,
                    "role": user.role.value,
                    "password_source": "environment" if override else "repo_default",
                }
            )
    users.sort(key=lambda u: u["username"])
    return {
        "gate_enabled": gate_enabled(),
        "jwt_secret_from_env": bool(os.environ.get(ENV_JWT_SECRET)),
        "user_store_ready": store is not None,
        "users": users,
    }


async def _ledger_facts(app: FastAPI) -> dict[str, Any]:
    ledger = getattr(app.state, "forensic_ledger", None)
    if ledger is None:
        return {"available": False}
    from backend.ledger import LedgerChainBrokenError
    from backend.ledger.forensic_ledger import EPHEMERAL_KEY_VERSION

    facts: dict[str, Any] = {
        "available": True,
        "verified": True,
        "divergence_index": None,
        "reason": None,
        "key_version": ledger.current_key_version,
        "hmac_key_from_env": ledger.current_key_version != EPHEMERAL_KEY_VERSION,
    }
    persistence_name = type(ledger.persistence).__name__
    if persistence_name == "PostgresPersistence":
        facts["persistence"] = "postgres"
    elif persistence_name == "InMemoryPersistence":
        facts["persistence"] = "memory"
    else:
        facts["persistence"] = persistence_name
    try:
        await ledger.verify_chain()
    except LedgerChainBrokenError as exc:
        facts["verified"] = False
        facts["divergence_index"] = exc.divergence_index
        facts["reason"] = str(exc.reason)[:200]
    facts["total_entries"] = await ledger.count()
    return facts


def _bms_facts(bms: Any | None) -> dict[str, Any]:
    if bms is None:
        return {"available": False}
    by_protocol: dict[str, int] = {}
    writable_by_protocol: dict[str, int] = {}
    writable = 0
    for tag in bms.tags.values():
        by_protocol[tag.protocol] = by_protocol.get(tag.protocol, 0) + 1
        if tag.writable:
            writable += 1
            writable_by_protocol[tag.protocol] = writable_by_protocol.get(tag.protocol, 0) + 1
    audit = list(bms.write_audit_log)
    denied = sum(1 for e in audit if not e.success)
    recent = [
        {
            "ts": e.ts,
            "tag_id": e.tag_id,
            "user": e.user,
            "success": bool(e.success),
            "error": str(e.error)[:160],
        }
        for e in reversed(audit[-_AUDIT_RECENT_LIMIT:])
    ]
    return {
        "available": True,
        "total_tags": len(bms.tags),
        "writable_tags": writable,
        "by_protocol": dict(sorted(by_protocol.items())),
        "writable_by_protocol": dict(sorted(writable_by_protocol.items())),
        "audit_total": len(audit),
        "audit_denied": denied,
        "audit_accepted": len(audit) - denied,
        "audit_recent": recent,
    }


def _edge_facts(app: FastAPI) -> dict[str, Any]:
    store = getattr(app.state, "edge_channel_store", None)
    if store is None:
        return {"available": False}
    return {
        "available": True,
        "channel_count": len(getattr(store, "_channels", {})),
        "batches_accepted": int(store.batches_accepted),
        "envelopes_accepted": int(store.envelopes_accepted),
        "envelopes_rejected": int(store.envelopes_rejected),
        "last_ingest_ts": store.last_ingest_ts,
        # The gateway presents no device credential today: a batch is
        # accepted on a valid wire format alone (or on a human session
        # when the gate is on). Stated as a fact so the check is honest.
        "device_authenticated": False,
    }


# Routes that change the state of the (simulated) plant or the BMS.
# Matched against the POST route paths mounted on the app.
CONTROL_ROUTE_PATTERNS: tuple[str, ...] = (
    r"^/api/bms/(write|revert/)",
    r"^/api/devices/\{device_id\}/",
    r"^/api/ups-systems/",
    r"^/api/battery-rooms/",
    r"^/api/mv/",
    r"^/api/bldg-d/",
    r"^/api/oscillography/\{path\}/",
    r"^/api/training/(start|abort|reset)$",
    r"^/api/alarms/",
)
# The session-role guard (backend/device_control.authorise); main.py
# imports it as _authorise.
GUARD_NAMES = frozenset({"authorise", "_authorise"})

# ADR-006 fence: agent-side modules must not reference control modules.
# Same lists as tests/test_device_control.py::TestAgentIsolation.
AGENT_MODULE_GLOBS: tuple[str, ...] = (
    "agent*.py",
    "agents/*.py",
    "optimizer*.py",
    "mcp_server.py",
    "multi_agent.py",
    "shift_copilot.py",
)
CONTROL_MODULE_NAMES: tuple[str, ...] = (
    "device_control",
    "mv_switching",
    "power_scenarios",
    "alarm_routes",
    "training_routes",
    "mv_cubicle",
    "mv_xfmr",
    "gen_fuel",
    "ups_bypass",
    "battery_room",
    "mv_wiring",
    "oscillography",
)

_BACKEND_DIR = Path(__file__).resolve().parent
_fence_cache: dict[str, Any] | None = None


def _handler_calls_guard(fn: Any) -> bool | None:
    """True when the route handler calls the session-role guard.

    Reads the handler source with inspect + ast (no execution). None when
    the source cannot be read, reported as unverified, never as a pass.
    """
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    except (OSError, TypeError, SyntaxError):
        return None
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = (
                f.id
                if isinstance(f, ast.Name)
                else f.attr
                if isinstance(f, ast.Attribute)
                else None
            )
            if name in GUARD_NAMES:
                return True
    return False


def _agent_fence() -> dict[str, Any]:
    """Scan agent-side modules for references to control modules.

    Source files do not change while the process runs, so the scan is
    done once and cached.
    """
    global _fence_cache
    if _fence_cache is not None:
        return _fence_cache
    files: list[Path] = []
    for pattern in AGENT_MODULE_GLOBS:
        files.extend(sorted(_BACKEND_DIR.glob(pattern)))
    offenders: list[str] = []
    scanned = 0
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        scanned += 1
        # Whole words: "mv_xfmr_a" is a site-model id, not the module.
        if any(re.search(rf"\b{name}\b", text) for name in CONTROL_MODULE_NAMES):
            offenders.append(path.name)
    _fence_cache = {"modules_scanned": scanned, "offenders": sorted(set(offenders))}
    return _fence_cache


def _control_facts(app: FastAPI) -> dict[str, Any]:
    routes: list[dict[str, Any]] = []
    for route in app.routes:
        methods = getattr(route, "methods", None) or set()
        path = getattr(route, "path", "")
        if "POST" not in methods:
            continue
        if not any(re.search(p, path) for p in CONTROL_ROUTE_PATTERNS):
            continue
        routes.append(
            {"path": path, "guarded": _handler_calls_guard(getattr(route, "endpoint", None))}
        )
    routes.sort(key=lambda r: r["path"])

    devices: dict[str, Any] = {"available": False}
    getter = getattr(app.state, "device_controller_getter", None)
    ctl = None
    if callable(getter):
        try:
            ctl = getter()
        except Exception as e:
            log.warning("[ot-security] device controller unavailable: %s", e)
    if ctl is not None:
        by_kind: dict[str, int] = {}
        by_authority: dict[str, int] = {}
        for dev in ctl.devices.values():
            by_kind[dev.kind] = by_kind.get(dev.kind, 0) + 1
            by_authority[dev.authority] = by_authority.get(dev.authority, 0) + 1
        snapshot_ttl = None
        try:
            from backend.device_control import SELECT_TTL_S

            snapshot_ttl = float(SELECT_TTL_S)
        except Exception:
            snapshot_ttl = None
        devices = {
            "available": True,
            "total": len(ctl.devices),
            "by_kind": dict(sorted(by_kind.items())),
            "by_authority": dict(sorted(by_authority.items())),
            "select_ttl_s": snapshot_ttl,
        }

    return {
        "routes": routes,
        "route_count": len(routes),
        "unguarded": [r["path"] for r in routes if r["guarded"] is False],
        "unverified": [r["path"] for r in routes if r["guarded"] is None],
        "devices": devices,
        "agent_fence": _agent_fence(),
    }


async def collect_facts(app: FastAPI, bms: Any | None) -> dict[str, Any]:
    """Assemble the fact sheet. Each section degrades independently."""
    facts: dict[str, Any] = {}
    try:
        facts["access"] = _access_facts(app)
    except Exception as e:
        log.warning("[ot-security] access facts failed: %s", e)
        facts["access"] = {"error": str(e)[:200]}
    try:
        facts["ledger"] = await _ledger_facts(app)
    except Exception as e:
        log.warning("[ot-security] ledger facts failed: %s", e)
        facts["ledger"] = {"available": False, "error": str(e)[:200]}
    try:
        facts["bms"] = _bms_facts(bms)
    except Exception as e:
        log.warning("[ot-security] bms facts failed: %s", e)
        facts["bms"] = {"available": False, "error": str(e)[:200]}
    try:
        facts["control"] = _control_facts(app)
    except Exception as e:
        log.warning("[ot-security] control facts failed: %s", e)
        facts["control"] = {"error": str(e)[:200]}
    try:
        facts["edge"] = _edge_facts(app)
    except Exception as e:
        log.warning("[ot-security] edge facts failed: %s", e)
        facts["edge"] = {"available": False, "error": str(e)[:200]}
    # P5-A1 (ADR-027): zones and conduits come from the network design
    # model; "modelled" means the model loads AND passes its checks.
    try:
        from backend.network_model import ot_security_facts

        facts["network"] = ot_security_facts()
    except Exception as e:
        log.warning("[ot-security] network facts failed: %s", e)
        facts["network"] = {"modelled": False, "valid": False, "error": str(e)[:200]}
    facts["monitoring"] = {
        "traffic_inspection": False,
        "zones_and_conduits_modelled": bool(
            facts["network"].get("modelled") and facts["network"].get("valid")
        ),
    }
    return facts


# ─────────────────────────────────────────────────────────────────────
#  Checks -- pure, deterministic
# ─────────────────────────────────────────────────────────────────────
def _check(
    check_id: str,
    status: str,
    severity: str | None,
    title: str,
    detail: str,
    reference: str,
    remediation: str = "",
) -> dict[str, Any]:
    return {
        "id": check_id,
        "status": status,
        "severity": severity if status == STATUS_FAIL else None,
        "title": title,
        "detail": detail,
        "reference": reference,
        "remediation": remediation if status == STATUS_FAIL else "",
    }


def evaluate_checks(facts: dict[str, Any]) -> list[dict[str, Any]]:
    """Turn the fact sheet into an ordered list of checks.

    Pure function: same facts, same checks. A section that could not
    be read produces a failing check rather than a silent pass.
    """
    checks: list[dict[str, Any]] = []
    access = facts.get("access") or {}
    ledger = facts.get("ledger") or {}
    bms = facts.get("bms") or {}
    edge = facts.get("edge") or {}
    control = facts.get("control") or {}
    monitoring = facts.get("monitoring") or {}

    # ── Identification and authentication ──────────────────────────
    ref_sr11 = "IEC 62443-3-3 SR 1.1 (human user identification and authentication)"
    if "error" in access:
        checks.append(
            _check(
                "OT-AUTH-00",
                STATUS_FAIL,
                "high",
                "Access posture could not be read",
                f"Reading the IAM state failed: {access['error']}",
                ref_sr11,
                "Check the backend log for the IAM initialisation error.",
            )
        )
    else:
        if access.get("gate_enabled"):
            checks.append(
                _check(
                    "OT-AUTH-01",
                    STATUS_PASS,
                    None,
                    "Session required on every API route",
                    "The session gate is ON: http and websocket routes outside the "
                    "public allow-list reject requests without a valid session.",
                    ref_sr11,
                )
            )
        else:
            checks.append(
                _check(
                    "OT-AUTH-01",
                    STATUS_FAIL,
                    "high",
                    "API reachable without a session",
                    "The session gate is OFF. The login view gates the HMI only; "
                    "every API route, the telemetry stream and the Hermes websocket "
                    "answer unauthenticated callers.",
                    ref_sr11,
                    "Set DC_EPMS_REQUIRE_AUTH=1 (see docs/DEPLOY_PUBLIC.md). "
                    "Acceptable only on a loopback development machine.",
                )
            )

        ref_sr15 = "IEC 62443-3-3 SR 1.5 (authenticator management)"
        if access.get("jwt_secret_from_env"):
            checks.append(
                _check(
                    "OT-AUTH-02",
                    STATUS_PASS,
                    None,
                    "Session signing secret is configured",
                    "DC_EPMS_JWT_SECRET is set; sessions survive a restart and the "
                    "secret is not generated per process.",
                    ref_sr15,
                )
            )
        else:
            checks.append(
                _check(
                    "OT-AUTH-02",
                    STATUS_FAIL,
                    "medium",
                    "Session signing secret is ephemeral",
                    "DC_EPMS_JWT_SECRET is not set. A random secret is generated at "
                    "each boot, so every restart invalidates all sessions.",
                    ref_sr15,
                    "Set DC_EPMS_JWT_SECRET to a private value of 32 or more characters.",
                )
            )

        users = access.get("users") or []
        defaults = [u["username"] for u in users if u.get("password_source") == "repo_default"]
        if not access.get("user_store_ready"):
            checks.append(
                _check(
                    "OT-AUTH-03",
                    STATUS_FAIL,
                    "high",
                    "User store is not initialised",
                    "No user can sign in: the IAM store failed to seed at boot.",
                    ref_sr15,
                    "Check the backend log for the IAM seeding error.",
                )
            )
        elif defaults:
            checks.append(
                _check(
                    "OT-AUTH-03",
                    STATUS_FAIL,
                    "high",
                    "Accounts still use repository-default passwords",
                    f"{len(defaults)} of {len(users)} account(s) use the password "
                    f"published in the source repository: {', '.join(defaults)}.",
                    ref_sr15,
                    "Set DC_EPMS_PWD_<USERNAME> for each account. On a gated "
                    "deployment accounts without one are not created at all.",
                )
            )
        else:
            checks.append(
                _check(
                    "OT-AUTH-03",
                    STATUS_PASS,
                    None,
                    "No repository-default passwords in use",
                    f"All {len(users)} seeded account(s) take their password from "
                    "the environment.",
                    ref_sr15,
                )
            )

    # ── Audit trail integrity ──────────────────────────────────────
    ref_sr39 = "IEC 62443-3-3 SR 3.9 (protection of audit information)"
    ref_sr28 = "IEC 62443-3-3 SR 2.8 (auditable events)"
    if not ledger.get("available"):
        checks.append(
            _check(
                "OT-AUD-01",
                STATUS_FAIL,
                "high",
                "Forensic ledger is not running",
                "Control-surface writes cannot be chained into the tamper-evident "
                "ledger (ADR-011)." + (f" Error: {ledger['error']}" if ledger.get("error") else ""),
                ref_sr28,
                "Check the backend log for the ledger initialisation error.",
            )
        )
    else:
        total = ledger.get("total_entries", 0)
        if ledger.get("verified"):
            checks.append(
                _check(
                    "OT-AUD-01",
                    STATUS_PASS,
                    None,
                    "Ledger hash chain verifies",
                    f"All {total} entr{'y' if total == 1 else 'ies'} replay cleanly "
                    "under the HMAC chain (ADR-011).",
                    ref_sr39,
                )
            )
        else:
            checks.append(
                _check(
                    "OT-AUD-01",
                    STATUS_FAIL,
                    "critical",
                    "Ledger hash chain is BROKEN",
                    f"Verification diverges at entry index {ledger.get('divergence_index')}: "
                    f"{ledger.get('reason') or 'no reason reported'}. Entries from that "
                    "point on cannot be trusted.",
                    ref_sr39,
                    "Treat as a security incident: preserve the ledger store, do not "
                    "append further writes, investigate the divergent entry.",
                )
            )
        if ledger.get("hmac_key_from_env"):
            checks.append(
                _check(
                    "OT-AUD-02",
                    STATUS_PASS,
                    None,
                    "Ledger HMAC key is configured",
                    f"Key version {ledger.get('key_version')} comes from "
                    "DC_EPMS_LEDGER_HMAC_KEY.",
                    ref_sr39,
                )
            )
        else:
            checks.append(
                _check(
                    "OT-AUD-02",
                    STATUS_FAIL,
                    "medium",
                    "Ledger HMAC key is ephemeral",
                    "DC_EPMS_LEDGER_HMAC_KEY is not set. Entries are signed with a "
                    "key generated at boot and cannot be verified after a restart.",
                    ref_sr39,
                    "Set DC_EPMS_LEDGER_HMAC_KEY to a hex string of at least 64 hex "
                    "digits (32 bytes).",
                )
            )
        if ledger.get("persistence") == "postgres":
            checks.append(
                _check(
                    "OT-AUD-03",
                    STATUS_PASS,
                    None,
                    "Ledger entries are persisted",
                    "The ledger writes to PostgreSQL (append-only table).",
                    ref_sr28,
                )
            )
        else:
            checks.append(
                _check(
                    "OT-AUD-03",
                    STATUS_FAIL,
                    "medium",
                    "Ledger entries are held in memory",
                    "Audit records are generated but not retained: a restart "
                    "discards the whole chain.",
                    ref_sr28,
                    "Run with PostgreSQL and apply the forensic-ledger migration.",
                )
            )

    # ── Control surface ────────────────────────────────────────────
    ref_sr21 = "IEC 62443-3-3 SR 2.1 (authorization enforcement)"
    if not bms.get("available"):
        checks.append(
            _check(
                "OT-CTL-01",
                STATUS_INFO,
                None,
                "BMS connector is not loaded",
                "No control-surface inventory is available on this instance.",
                ref_sr21,
            )
        )
    else:
        checks.append(
            _check(
                "OT-CTL-01",
                STATUS_INFO,
                None,
                "Control-surface inventory",
                f"{bms.get('writable_tags', 0)} of {bms.get('total_tags', 0)} BMS tags "
                "accept a write command. Every write requires a FACILITY_MANAGER "
                "session (role and identity from the token, DC-EPMS-065) and "
                "traverses the forensic ledger (S-SEC-02, S-LEDGER-01).",
                ref_sr21,
            )
        )
        denied = bms.get("audit_denied", 0)
        total_audit = bms.get("audit_total", 0)
        checks.append(
            _check(
                "OT-CTL-02",
                STATUS_INFO,
                None,
                "BMS write attempts in the audit buffer",
                f"{total_audit} attempt(s) recorded since boot: "
                f"{bms.get('audit_accepted', 0)} accepted, {denied} denied by the "
                "connector. The buffer keeps the last 200 attempts. Requests "
                "refused by the role check never reach the connector and are "
                "not counted here.",
                ref_sr21,
            )
        )

    # ── Plant control surface (DC-EPMS-063) ───────────────────────
    if control.get("error") or "routes" not in control:
        checks.append(
            _check(
                "OT-CTL-00",
                STATUS_FAIL,
                "high",
                "Plant control surface could not be read",
                f"Reading the control routes failed: {control.get('error', 'no data')}.",
                ref_sr21,
                "Check the server log for [ot-security].",
            )
        )
    else:
        dev = control.get("devices") or {}
        if dev.get("available"):
            kinds = ", ".join(f"{n} {k}" for k, n in dev.get("by_kind", {}).items())
            auth = ", ".join(f"{n} {a}" for a, n in dev.get("by_authority", {}).items())
            ttl = dev.get("select_ttl_s")
            dev_text = (
                f" {dev.get('total', 0)} simulated devices ({kinds}); control "
                f"authority: {auth}. Operation is select-before-operate"
                + (f" (selection valid {ttl:g} s)" if ttl else "")
                + "; LOCAL authority refuses remote commands."
            )
        else:
            dev_text = " The device controller is not loaded on this instance."
        checks.append(
            _check(
                "OT-CTL-03",
                STATUS_INFO,
                None,
                "Plant control surface inventory",
                f"{control.get('route_count', 0)} routes change the plant or the BMS "
                "(device commands, MV switching procedures, UPS and battery-room "
                "actions, Building D injections, training, alarm acknowledgement, "
                f"BMS write / revert).{dev_text}",
                ref_sr21,
            )
        )

        unguarded = control.get("unguarded") or []
        unverified = control.get("unverified") or []
        if unguarded:
            checks.append(
                _check(
                    "OT-CTL-04",
                    STATUS_FAIL,
                    "high",
                    "Control routes without the session-role guard",
                    f"{len(unguarded)} control route(s) never call the session-role "
                    f"guard: {', '.join(unguarded)}.",
                    ref_sr21,
                    "Call backend.device_control.authorise at the top of the handler.",
                )
            )
        elif unverified:
            checks.append(
                _check(
                    "OT-CTL-04",
                    STATUS_FAIL,
                    "medium",
                    "Control-route guard could not be verified",
                    f"The handler source of {len(unverified)} route(s) could not be "
                    f"read: {', '.join(unverified)}.",
                    ref_sr21,
                    "Run from source files, not from a bytecode-only build.",
                )
            )
        elif not access.get("gate_enabled"):
            checks.append(
                _check(
                    "OT-CTL-04",
                    STATUS_FAIL,
                    "medium",
                    "Control routes accept a declared role without a session",
                    f"All {control.get('route_count', 0)} control routes call the "
                    "session-role guard, but the session gate is OFF: a request "
                    "without a token may still declare actor_role SME_L6 in the "
                    "body (local development rule).",
                    ref_sr21,
                    "Set DC_EPMS_REQUIRE_AUTH=1 so the role always comes from a "
                    "verified session token.",
                )
            )
        else:
            checks.append(
                _check(
                    "OT-CTL-04",
                    STATUS_PASS,
                    None,
                    "Every control route takes the role from the session",
                    f"All {control.get('route_count', 0)} control routes call the "
                    "session-role guard (verified in the handler source at request "
                    "time). Role and identity come from the signed token; a role "
                    "declared in the request body is ignored.",
                    ref_sr21,
                )
            )

        fence = control.get("agent_fence") or {}
        offenders = fence.get("offenders") or []
        if offenders:
            checks.append(
                _check(
                    "OT-CTL-05",
                    STATUS_FAIL,
                    "critical",
                    "Agent code references control modules",
                    f"Agent-side module(s) {', '.join(offenders)} reference a plant "
                    "control module. ADR-006 gives the AI zero write authority.",
                    "IEC 62443-3-3 SR 2.1 (authorization enforcement); ADR-006",
                    "Remove the reference; agents may only draft documents in "
                    "pending_approval state.",
                )
            )
        else:
            checks.append(
                _check(
                    "OT-CTL-05",
                    STATUS_PASS,
                    None,
                    "Agent code cannot reach the control modules",
                    f"{fence.get('modules_scanned', 0)} agent, copilot, optimizer and "
                    "MCP modules scanned: none references a plant control module "
                    "(ADR-006, AI has no write authority).",
                    "IEC 62443-3-3 SR 2.1 (authorization enforcement); ADR-006",
                )
            )

    # ── Edge devices ───────────────────────────────────────────────
    ref_sr12 = (
        "IEC 62443-3-3 SR 1.2 (software process and device identification and authentication)"
    )
    if not edge.get("available"):
        checks.append(
            _check(
                "OT-DEV-01",
                STATUS_INFO,
                None,
                "Edge ingest is not mounted",
                "The Modbus edge-gateway ingest endpoint is not available on this "
                "instance, so no field device can deliver telemetry.",
                ref_sr12,
            )
        )
    else:
        if edge.get("device_authenticated"):
            checks.append(
                _check(
                    "OT-DEV-01",
                    STATUS_PASS,
                    None,
                    "Edge gateway is authenticated as a device",
                    "Batches are accepted only from an identified gateway.",
                    ref_sr12,
                )
            )
        else:
            checks.append(
                _check(
                    "OT-DEV-01",
                    STATUS_FAIL,
                    "medium",
                    "Edge gateway is not authenticated as a device",
                    "The ingest endpoint accepts a batch on a valid wire format. "
                    "The gateway presents no device credential, so a batch cannot "
                    "be attributed to a specific gateway.",
                    ref_sr12,
                    "Add a per-gateway credential (mutual TLS or a signed batch "
                    "header) before connecting a real PLC.",
                )
            )
        rejected = edge.get("envelopes_rejected", 0)
        if rejected:
            checks.append(
                _check(
                    "OT-DEV-02",
                    STATUS_FAIL,
                    "low",
                    "Edge envelopes were rejected",
                    f"{rejected} envelope(s) failed wire-schema validation since boot "
                    f"({edge.get('envelopes_accepted', 0)} accepted).",
                    "IEC 62443-3-3 SR 3.5 (input validation)",
                    "Inspect the gateway register map and the backend log for the "
                    "rejected batches.",
                )
            )
        else:
            checks.append(
                _check(
                    "OT-DEV-02",
                    STATUS_PASS,
                    None,
                    "No rejected edge envelopes",
                    f"{edge.get('envelopes_accepted', 0)} envelope(s) accepted in "
                    f"{edge.get('batches_accepted', 0)} batch(es) since boot; none rejected.",
                    "IEC 62443-3-3 SR 3.5 (input validation)",
                )
            )

    # ── What is NOT monitored ──────────────────────────────────────
    if not monitoring.get("traffic_inspection"):
        checks.append(
            _check(
                "OT-NET-01",
                STATUS_FAIL,
                "medium",
                "No OT network traffic inspection",
                "Nothing on this platform observes Modbus, BACnet or DNP3 traffic. "
                "There is no intrusion or anomaly detection on the OT network; "
                "no NVIDIA Morpheus pipeline is deployed.",
                "IEC 62443-3-3 SR 6.2 (continuous monitoring)",
                "Out of scope for this release. Requires a traffic capture point "
                "and a detection pipeline.",
            )
        )
    network = facts.get("network") or {}
    if monitoring.get("zones_and_conduits_modelled"):
        checks.append(
            _check(
                "OT-NET-02",
                STATUS_PASS,
                None,
                "Zones and conduits are modelled",
                f"config/design/network.yml places {network.get('assets', 0)} assets "
                f"(site-model components and BMS tags) in {network.get('zones', 0)} zones "
                f"joined by {network.get('conduits', 0)} declared conduits; the model "
                "passes its checks (ADR-027). Design, not a risk assessment.",
                "IEC 62443-3-3 SR 5.1 (network segmentation)",
            )
        )
        bypass = network.get("dmz_bypass") or []
        checks.append(
            _check(
                "OT-NET-03",
                STATUS_PASS if not bypass else STATUS_FAIL,
                None if not bypass else "high",
                "OT reaches the enterprise only through the DMZ",
                "No conduit joins an OT zone to the enterprise or to an IT zone directly."
                if not bypass
                else "Conduits bypass the DMZ: " + "; ".join(bypass[:3]),
                "IEC 62443-3-3 SR 5.1 (network segmentation); SR 5.2 (zone boundary protection)",
                "Route the flow through the DMZ conduit and remove the direct conduit.",
            )
        )
    else:
        detail = (
            "config/site_model.yml describes the electrical and cooling "
            "topology but assigns no security zone or conduit to any asset."
        )
        if network.get("modelled") and not network.get("valid"):
            detail = (
                "config/design/network.yml exists but fails its checks: "
                + ", ".join(network.get("failed_checks") or ["load error"])
                + "."
            )
        checks.append(
            _check(
                "OT-NET-02",
                STATUS_FAIL,
                "low",
                "Zones and conduits are not modelled",
                detail,
                "IEC 62443-3-3 SR 5.1 (network segmentation)",
                "Add a zone attribute per component and declare the conduits "
                "between zones in the site model.",
            )
        )
    return checks


def summarise(checks: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts by status and by severity of the failing checks."""
    by_severity = dict.fromkeys(SEVERITY_ORDER, 0)
    failed = passed = info = 0
    for c in checks:
        if c["status"] == STATUS_FAIL:
            failed += 1
            if c["severity"] in by_severity:
                by_severity[c["severity"]] += 1
        elif c["status"] == STATUS_PASS:
            passed += 1
        else:
            info += 1
    worst = next((s for s in SEVERITY_ORDER if by_severity[s]), None)
    return {
        "failed": failed,
        "passed": passed,
        "info": info,
        "by_severity": by_severity,
        "worst_severity": worst,
    }


# ─────────────────────────────────────────────────────────────────────
#  Route
# ─────────────────────────────────────────────────────────────────────
def register_ot_security_routes(app: FastAPI, bms_getter: Any) -> None:
    """Mount GET /api/ot-security/posture (read-only, ADR-006).

    ``bms_getter`` is a zero-argument callable returning the BMS
    connector or ``None`` -- injected so this module does not import
    backend.main.
    """

    @app.get("/api/ot-security/posture")
    async def get_ot_security_posture(request: Request) -> dict[str, Any]:
        try:
            bms = bms_getter()
        except Exception as e:
            log.warning("[ot-security] BMS connector unavailable: %s", e)
            bms = None
        facts = await collect_facts(request.app, bms)
        checks = evaluate_checks(facts)
        return {
            "schema": "ot_security_posture_v1",
            "generated_at": time.time(),
            "disclaimer": DISCLAIMER,
            "summary": summarise(checks),
            "checks": checks,
            "facts": facts,
        }
