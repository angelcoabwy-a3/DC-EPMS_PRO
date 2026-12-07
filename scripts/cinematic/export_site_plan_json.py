"""Export the campus site plan for the Blender cinematic (polish P4-C).

Writes the same payload the API serves (backend/site_plan.py, ADR-026)
to a JSON file, so the Blender script needs neither the project venv
nor a running server. Refuses to export a plan that fails its checks.

Usage:
    python scripts/cinematic/export_site_plan_json.py [--out build/cinematic/site_plan.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.site_plan import site_plan_payload  # noqa: E402

DEFAULT_OUT = ROOT / "build" / "cinematic" / "site_plan.json"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    p = site_plan_payload()
    if not p["passed"]:
        for c in p["checks"]:
            if c["status"] == "FAIL":
                print(f"[FAIL] {c['id']}: {c['detail']}")
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(p, indent=1), encoding="utf-8")
    print(f"[OK] wrote {args.out} ({len(p['units'])} units, lot {p['lot_ha']} ha)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
