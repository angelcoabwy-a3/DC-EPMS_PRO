"""Network and IT layer design model for A3-Alpha (polish P5-A1, ADR-027).

Pure module: reads ``config/design/network.yml``, assigns every
site-model component and every BMS tag to an IEC 62443 style zone,
sizes the IT fabrics from the rack counts owned elsewhere, and checks
the design. No I/O besides reading YAML; the FastAPI route is registered
by ``register_network_routes``.

Provenance: zones, conduits and SL-T are DESIGN choices (operator
decisions D10, D11); port and switch figures are assumptions unless the
YAML names a source. Rack counts are read from their owners
(``config/pue_targets.yml``, ``config/design/building_d.yml``).

Check statuses follow the design model: PASS, WARN, FAIL.
"""

from __future__ import annotations

import math
import re
from collections import Counter, deque
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
_DEFAULT = ROOT / "config" / "design" / "network.yml"
_SITE_V2 = ROOT / "config" / "site_model_v2.yml"
_BMS_TAGS = ROOT / "config" / "bms_tags.yml"
_PUE = ROOT / "config" / "pue_targets.yml"
_BLDG_D = ROOT / "config" / "design" / "building_d.yml"

ZONE_BY_CLASS = {
    "mechanical": "Z-OT-MECH",
    "supervisory": "Z-OT-SCADA",
    "life": "Z-OT-LIFE",
    "it_mgmt": "Z-IT-MGMT",
}
ELEC_ZONE = {"a": "Z-OT-ELEC-A", "b": "Z-OT-ELEC-B"}


def _yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_network(path: str | Path | None = None) -> dict[str, Any]:
    p = Path(path) if path else _DEFAULT
    net = _yaml(p)
    if not isinstance(net, dict) or net.get("version") != 1:
        raise ValueError(f"{p}: unsupported network design (version 1 expected)")
    for key in ("zones", "conduits", "forbidden", "assignment", "ot_networks", "fabrics"):
        if key not in net:
            raise ValueError(f"{p}: missing section {key!r}")
    return net


# ── path and zone assignment ─────────────────────────────────────────
_PATH_B = re.compile(r"(^|_)b(_|$)")
_PATH_D_B = re.compile(r"_d_b(_|$)")
_PATH_A = re.compile(r"(^|_)(a|d)(_|$)")


def path_of(asset_id: str, explicit: str | None = None) -> str | None:
    """Electrical path from the explicit field, else from the id:
    *_d_b* and *_b* are path B; *_a* and *_d* (Building D) are path A."""
    if explicit in ("a", "b"):
        return explicit
    if _PATH_D_B.search(asset_id):
        return "b"
    if _PATH_B.search(asset_id):
        return "b"
    if _PATH_A.search(asset_id):
        return "a"
    return None


def _component_class(cid: str, ctype: str, rules: dict[str, Any]) -> str | None:
    for prefix, cls in (rules.get("id_prefix_overrides") or {}).items():
        if cid.startswith(prefix):
            return str(cls)
    for cls, types in (rules.get("component_types") or {}).items():
        if ctype in (types or []):
            return str(cls)
    return None


def _tag_path(tag_id: str, overrides: dict[str, str]) -> str | None:
    if tag_id in overrides:
        return overrides[tag_id]
    parts = tag_id.split(".")
    device = parts[1] if len(parts) > 1 else ""
    # UPS_A, XFMR_A, ATS_B, RPP_A1, RPP_B1
    if re.search(r"(?:^|_)A\d*$", device):
        return "a"
    if re.search(r"(?:^|_)B\d*$", device):
        return "b"
    return None


def shared_feeds(site_v2: Path = _SITE_V2) -> dict[str, list[str]]:
    """Electrical assets that feed BOTH paths (a common point for 2N) and
    assets fed from both paths (dual-fed), from the power chains."""
    m = _yaml(site_v2) or {}
    comps = m.get("components") or {}
    children: dict[str, set[str]] = {}
    parents: dict[str, set[str]] = {}
    for e in m.get("power_chains") or []:
        a, b = str(e.get("from")), str(e.get("to"))
        children.setdefault(a, set()).add(b)
        parents.setdefault(b, set()).add(a)

    def p(cid: str) -> str | None:
        return path_of(cid, (comps.get(cid) or {}).get("path"))

    # Loads fed from both paths (dual-fed RPPs, busways, racks) are normal
    # in 2N; they must not make their sources look shared.
    loads = {"rpp", "busway", "it_rack"}

    def is_load(cid: str) -> bool:
        return str((comps.get(cid) or {}).get("type")) in loads

    common = {
        c for c, kids in children.items() if {p(k) for k in kids if not is_load(k)} >= {"a", "b"}
    }
    # Everything upstream of a common point is common too.
    stack = list(common)
    while stack:
        for up in parents.get(stack.pop(), ()):
            if up not in common:
                common.add(up)
                stack.append(up)
    dual = {c for c, ps in parents.items() if is_load(c) and {p(x) for x in ps} >= {"a", "b"}}
    return {"common": sorted(common), "dual_fed": sorted(dual)}


def assign_assets(
    net: dict[str, Any], site_v2: Path = _SITE_V2, tags_path: Path = _BMS_TAGS
) -> dict[str, Any]:
    """Zone for every site-model component and every BMS tag."""
    rules = net["assignment"]
    comps = (_yaml(site_v2) or {}).get("components") or {}
    tags = (_yaml(tags_path) or {}).get("tags") or []
    assets: list[dict[str, Any]] = []
    unassigned: list[str] = []
    logical: list[str] = []

    for cid, c in comps.items():
        ctype = str(c.get("type") or "")
        cls = _component_class(cid, ctype, rules)
        if cls == "logical":
            logical.append(cid)
            continue
        zone = None
        path = None
        if cls == "electrical":
            path = path_of(cid, c.get("path"))
            zone = ELEC_ZONE.get(path or "")
        elif cls in ZONE_BY_CLASS:
            zone = ZONE_BY_CLASS[cls]
        if zone is None:
            unassigned.append(f"component {cid} ({ctype})")
            continue
        assets.append(
            {
                "id": cid,
                "source": "site_model",
                "kind": ctype,
                "class": cls,
                "path": path,
                "zone": zone,
                "writable": False,
            }
        )

    overrides = {str(k): str(v) for k, v in (rules.get("tag_path_overrides") or {}).items()}
    for t in tags:
        tid = str(t["id"])
        cls = next(
            (c for p, c in (rules.get("tag_prefixes") or {}).items() if tid.startswith(p)), None
        )
        zone = None
        path = None
        if cls == "electrical":
            path = _tag_path(tid, overrides)
            zone = ELEC_ZONE.get(path or "")
        elif cls in ZONE_BY_CLASS:
            zone = ZONE_BY_CLASS[cls]
        if zone is None:
            unassigned.append(f"tag {tid}")
            continue
        assets.append(
            {
                "id": tid,
                "source": "bms_tag",
                "kind": str(t.get("protocol")),
                "class": cls,
                "path": path,
                "zone": zone,
                "writable": bool(t.get("writable")),
            }
        )
    return {"assets": assets, "unassigned": unassigned, "logical": logical}


# ── IT fabric sizing ─────────────────────────────────────────────────
def _rack_counts() -> dict[str, int]:
    pue = _yaml(_PUE)
    bd = _yaml(_BLDG_D)
    return {
        "pue_targets.phase_1.rack_count": int(pue["phase_1"]["rack_count"]),
        "building_d.it.racks": int(bd["it"]["racks"]),
    }


def _leaf_spine(endpoints: int, ports: int, down_fraction: float) -> dict[str, Any]:
    """Two-tier leaf-spine sized for `endpoints` access ports."""
    down = int(ports * down_fraction)
    up = ports - down
    leaves = math.ceil(endpoints / down) if endpoints else 0
    spines = math.ceil(leaves * up / ports) if leaves else 0
    return {
        "endpoints": endpoints,
        "leaves": leaves,
        "spines": spines,
        "leaf_down_ports": down,
        "leaf_up_ports": up,
        "oversubscription": round(down / up, 2) if up else None,
        # A 2-tier fabric of `ports`-port spines connects at most ports x down endpoints.
        "two_tier_capacity": ports * down,
    }


def size_fabrics(net: dict[str, Any], racks: dict[str, int] | None = None) -> dict[str, Any]:
    f = net["fabrics"]
    racks = racks if racks is not None else _rack_counts()
    gpr = int(f["rack"]["gpus_per_rack"])
    tpr = int(f["rack"]["trays_per_rack"])
    comp = f["compute"]
    out: dict[str, Any] = {"compute": {}, "front_end": {}, "management": {}}
    for phase, p in comp["phases"].items():
        n_racks = racks[p["rack_count_from"]]
        gpus = n_racks * gpr
        planes = int(p["ports_per_gpu"])
        per_plane = _leaf_spine(
            gpus, int(comp["switch_ports_400g"]), float(comp["leaf_down_fraction"])
        )
        out["compute"][phase] = {
            "racks": n_racks,
            "gpus": gpus,
            "planes": planes,
            "gbps_per_gpu": planes * int(p["port_gbps"]),
            "per_plane": per_plane,
            "leaves": per_plane["leaves"] * planes,
            "spines": per_plane["spines"] * planes,
        }
        fe = f["front_end"]
        out["front_end"][phase] = {
            "racks": n_racks,
            **_leaf_spine(
                n_racks * tpr * int(fe["ports_per_tray"]),
                int(fe["switch_ports"]),
                float(fe["leaf_down_fraction"]),
            ),
        }
        mg = f["management"]
        per_rack = tpr * int(mg["ports_per_tray"]) + int(mg["other_ports_per_rack"])
        sw_per_rack = math.ceil(per_rack / int(mg["switch_ports"]))
        out["management"][phase] = {
            "racks": n_racks,
            "ports_per_rack": per_rack,
            "switches_per_rack": sw_per_rack,
            "switches": sw_per_rack * n_racks,
        }
    return out


# ── checks ───────────────────────────────────────────────────────────
def _conduit_graph(net: dict[str, Any]) -> dict[str, list[tuple[str, str]]]:
    """Directed edges zone -> zone with the flow they allow ('up' or 'down').
    'up' follows the conduit from its lower end (a) to its higher end (b)."""
    g: dict[str, list[tuple[str, str]]] = {}
    for c in net["conduits"]:
        a, b, d = c["a"], c["b"], c["direction"]
        if d in ("up", "both"):
            g.setdefault(a, []).append((b, "up"))
        if d in ("down", "both"):
            g.setdefault(b, []).append((a, "down"))
    return g


def _reach(g: dict[str, list[tuple[str, str]]], start: str, flow: str) -> set[str]:
    seen = {start}
    q = deque([start])
    while q:
        z = q.popleft()
        for nxt, f in g.get(z, []):
            if f == flow and nxt not in seen:
                seen.add(nxt)
                q.append(nxt)
    return seen


def check_network(
    net: dict[str, Any],
    assigned: dict[str, Any] | None = None,
    fabrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    assigned = assigned if assigned is not None else assign_assets(net)
    fabrics = fabrics if fabrics is not None else size_fabrics(net)
    zones = {z["id"]: z for z in net["zones"]}
    out: list[dict[str, Any]] = []

    def add(cid: str, ok: bool, text: str, warn: bool = False) -> None:
        out.append(
            {"id": cid, "status": "PASS" if ok else ("WARN" if warn else "FAIL"), "detail": text}
        )

    # Zones and conduits are well formed.
    bad_refs = [c["id"] for c in net["conduits"] if c["a"] not in zones or c["b"] not in zones]
    bad_dir = [c["id"] for c in net["conduits"] if c["direction"] not in ("up", "down", "both")]
    add(
        "NW-CONDUITS",
        not bad_refs and not bad_dir,
        f"{len(net['conduits'])} conduits between declared zones"
        if not bad_refs and not bad_dir
        else f"unknown zones {bad_refs}, bad directions {bad_dir}",
    )

    d11 = all(
        (z["sl_t"] == 2 if z["kind"] == "ot" else True)
        and (z["sl_t"] == 3 if z["kind"] == "dmz" else True)
        for z in net["zones"]
    )
    add("NW-SLT-D11", d11, "SL-T follows D11: OT zones SL-2, DMZ SL-3")

    # Every asset has a zone; electrical assets sit in the zone of their path.
    un = assigned["unassigned"]
    add(
        "NW-ASSETS",
        not un,
        f"{len(assigned['assets'])} assets in zones ({len(assigned['logical'])} logical groupings skipped)"
        if not un
        else f"{len(un)} without a zone: {', '.join(un[:6])}",
    )
    wrong = [
        a["id"]
        for a in assigned["assets"]
        if a["class"] == "electrical" and a["zone"] != ELEC_ZONE.get(a["path"] or "")
    ]
    add(
        "NW-ELEC-PATH",
        not wrong,
        "every electrical asset sits in the zone of its path"
        if not wrong
        else f"path and zone disagree: {', '.join(wrong[:6])}",
    )

    # Site-model fidelity: a single asset feeding both paths is a common
    # point. WARN, not FAIL: it is the open DC-EPMS-076 model gap
    # (Building D still drawn with one generator bus), closed in P6.
    sh = shared_feeds()
    add(
        "NW-SHARED-FEED",
        not sh["common"],
        "no electrical asset feeds both paths"
        + (f"; dual-fed loads: {', '.join(sh['dual_fed'])}" if sh["dual_fed"] else "")
        if not sh["common"]
        else f"site model feeds both paths from {', '.join(sh['common'])} (DC-EPMS-076, closed in P6); "
        f"zoned with path A until then",
        warn=True,
    )

    # Forbidden conduits (2N, DMZ, IT isolation).
    violations = []
    for c in net["conduits"]:
        za, zb = zones.get(c["a"], {}), zones.get(c["b"], {})
        for rule in net["forbidden"]:
            pair = {c["a"], c["b"]}
            kinds = {za.get("kind"), zb.get("kind")}
            hit = (
                ("a" in rule and "b" in rule and pair == {rule["a"], rule["b"]})
                or (
                    "a_kind" in rule
                    and {rule["a_kind"], rule["b_kind"]} == kinds
                    and rule["a_kind"] != rule["b_kind"]
                )
                or (rule.get("b_any") and rule.get("a") in pair)
            )
            if hit:
                violations.append(f"{c['id']} ({rule['why']})")
    dmz_bypass = [v for v in violations if "DMZ" in v]
    add(
        "NW-FORBIDDEN",
        not violations,
        "no forbidden conduit (2N, DMZ, IT isolation)"
        if not violations
        else "; ".join(violations[:4]),
    )

    # Data reaches the DMZ from every OT zone; commands reach every zone with writable points.
    g = _conduit_graph(net)
    ot_zones = [z for z, v in zones.items() if v["kind"] == "ot"]
    no_up = [z for z in ot_zones if "Z-DMZ" not in _reach(g, z, "up")]
    add(
        "NW-TELEMETRY-PATH",
        not no_up,
        "every OT zone reaches the DMZ upward"
        if not no_up
        else f"no upward path to the DMZ from {', '.join(no_up)}",
    )
    write_zones = sorted({a["zone"] for a in assigned["assets"] if a["writable"]})
    down = _reach(g, "Z-DMZ", "down")
    no_down = [z for z in write_zones if z not in down]
    add(
        "NW-WRITE-PATH",
        not no_down,
        f"zones with writable points reachable downward from the DMZ: {', '.join(write_zones)}"
        if not no_down
        else f"writable points with no command path: {', '.join(no_down)}",
    )

    # Life safety stays read-only.
    life_w = [a["id"] for a in assigned["assets"] if a["zone"] == "Z-OT-LIFE" and a["writable"]]
    life_down = "Z-OT-LIFE" in down
    add(
        "NW-LIFE-RO",
        not life_w and not life_down,
        "life safety and security integration is read-only"
        if not life_w and not life_down
        else f"writable life points {life_w}, command path {life_down}",
    )

    # Physical 2N: one path per electrical network, separate routes.
    elec = [n for n in net["ot_networks"] if zones.get(n["zone"], {}).get("path")]
    mismatch = [n["id"] for n in elec if n.get("path") != zones[n["zone"]]["path"]]
    routes = Counter(n.get("route") for n in elec)
    shared = [r for r, k in routes.items() if k > 1]
    paths_seen = {n.get("path") for n in elec}
    add(
        "NW-2N-PHYSICAL",
        not mismatch and not shared and paths_seen == {"a", "b"},
        "path A and path B OT networks are separate, each on its own cable route"
        if not mismatch and not shared and paths_seen == {"a", "b"}
        else f"mismatch {mismatch}, shared routes {shared}, paths {sorted(p for p in paths_seen if p)}",
    )

    # Fabrics: non-blocking and within two tiers.
    over = []
    for phase, c in fabrics["compute"].items():
        pp = c["per_plane"]
        if pp["oversubscription"] != 1.0:
            over.append(f"{phase} oversubscribed {pp['oversubscription']}:1")
        if pp["endpoints"] > pp["two_tier_capacity"]:
            over.append(
                f"{phase} {pp['endpoints']} ports per plane exceed a 2-tier fabric ({pp['two_tier_capacity']})"
            )
    add(
        "NW-FABRIC-COMPUTE",
        not over,
        "scale-out fabric non-blocking and within two tiers per plane: "
        + ", ".join(
            f"{p} {c['gpus']} GPUs, {c['planes']} plane(s), {c['leaves']} leaf / {c['spines']} spine"
            for p, c in fabrics["compute"].items()
        )
        if not over
        else "; ".join(over),
    )
    fe_over = [
        p for p, c in fabrics["front_end"].items() if c["endpoints"] > c["two_tier_capacity"]
    ]
    add(
        "NW-FABRIC-FE",
        not fe_over,
        "front-end fits a two-tier leaf-spine"
        if not fe_over
        else f"front-end exceeds two tiers: {fe_over}",
    )

    passed = all(c["status"] != "FAIL" for c in out)
    return {"checks": out, "passed": passed, "dmz_bypass": dmz_bypass, "violations": violations}


# ── payload, OT Security facts, route ────────────────────────────────
@lru_cache(maxsize=1)
def _cached(path: str) -> dict[str, Any]:
    net = load_network(path)
    assigned = assign_assets(net)
    fabrics = size_fabrics(net)
    return {
        "net": net,
        "assigned": assigned,
        "fabrics": fabrics,
        **check_network(net, assigned, fabrics),
    }


def network_payload(path: str | Path | None = None) -> dict[str, Any]:
    d = _cached(str(Path(path) if path else _DEFAULT))
    net = d["net"]
    by_zone = Counter(a["zone"] for a in d["assigned"]["assets"])
    return {
        "status": net.get("status", "DESIGN CONCEPT"),
        "provenance": "DESIGN: zones, conduits, SL-T (D10, D11); ASSUMPTION unless a source is named; "
        "rack counts from pue_targets.yml and building_d.yml",
        "decisions": net.get("decisions", {}),
        "levels": net.get("levels", []),
        "zones": [{**z, "assets": by_zone.get(z["id"], 0)} for z in net["zones"]],
        "conduits": net["conduits"],
        "ot_networks": net["ot_networks"],
        "fabrics": d["fabrics"],
        "assets": d["assigned"]["assets"],
        "checks": d["checks"],
        "passed": d["passed"],
        "notes": net.get("notes", []),
    }


def ot_security_facts() -> dict[str, Any]:
    """What OT Security reads: modelled, valid, and any DMZ bypass."""
    try:
        d = _cached(str(_DEFAULT))
    except Exception as e:
        return {"modelled": False, "valid": False, "error": str(e)[:200]}
    return {
        "modelled": True,
        "valid": bool(d["passed"]),
        "zones": len(d["net"]["zones"]),
        "conduits": len(d["net"]["conduits"]),
        "assets": len(d["assigned"]["assets"]),
        "failed_checks": [c["id"] for c in d["checks"] if c["status"] == "FAIL"],
        "dmz_bypass": list(d["dmz_bypass"]),
    }


def register_network_routes(app: Any) -> None:
    """Read-only route (ADR-006)."""

    @app.get("/api/design/network")
    async def get_network() -> dict[str, Any]:
        return network_payload()
