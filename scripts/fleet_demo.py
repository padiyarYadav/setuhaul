"""Before/after for the fleet cross-check, on a COPY of the supplied database (never the original). A driver says 'on time' but is about 90 km from the facility.
Run: python scripts/fleet_demo.py  (prints the table; --write saves evidence/fleet-map/01-on-time-but-90-km-away.md). Zero paid API calls."""
from __future__ import annotations

import shutil
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import chat_store  # noqa: E402
import db  # noqa: E402
import eta as etamod  # noqa: E402
import fleet  # noqa: E402

NOW = datetime.fromisoformat("2026-08-04T10:15:00+05:30")


def main() -> int:
    tmp = Path(tempfile.mkdtemp()) / "demo.db"
    db.ensure_db(tmp)
    conn = db.connect(tmp)
    km = 90
    fleet.store(conn, "DRV012", 26.9124 + km / 111.0, 75.7873, NOW, "SIMULATED")
    claim = etamod.EtaEstimate(NOW, "HIGH", "driver said: on time", None, False)
    pc = fleet.position_check(conn, "DRV012", "SHP1012", NOW, NOW)
    after = etamod.apply_position(claim, pc, NOW)
    lines = ["| | Before (claim only) | After (position cross-check) |", "|---|---|---|",
             f"| Declared ETA | {NOW:%H:%M} | {NOW:%H:%M} (kept as the claim) |",
             f"| Distance to facility | unknown | {pc.distance_km} km (straight line) |",
             f"| ETA used | {claim.eta:%H:%M} | {after.eta:%H:%M} |", f"| Confidence | {claim.confidence} | {after.confidence} |",
             f"| Mismatch flag | no | {'YES' if after.mismatch else 'no'} (gap {pc.gap_min} min, threshold 20) |", "", f"Basis: {after.basis}"]
    out = "\n".join(lines)
    print(out)
    if "--write" in sys.argv:
        (ROOT / "evidence/fleet-map/01-on-time-but-90-km-away.md").write_text(
            "# 01 On time, but 90 km away\n\n**Date**: 2026-11-27 | **Zero paid API calls**, seeded position, copy of the DB (`python scripts/fleet_demo.py --write`)\n\n"
            "## What we did\nDRV012 says 'on time' (declared ETA now, 10:15). A SIMULATED position puts the truck 90 km from Jaipur. Speed 40 km/h average, gate 15 min, unload 45 min (config).\n\n"
            f"## What happened\n{out}\n\n## Why it matters\nDecision 3 (revised ETA rule and confidence): a declared ETA is a claim; a position cross-checks it. The position never moves an ETA earlier and never chooses a slot.\n\n"
            "## Guardrail\n`eta.apply_position`: mismatch above 20 min gives LOW confidence, a flag for ops, and the ETA corrected to the position-based arrival. Tested in `tests/test_fleet.py`.\n\n"
            "## Slide use\nOne table: the claim vs the position, and the flag that ops sees on the Fleet map.\n\n"
            "## Screenshot checklist\n- [ ] screenshot: Ops > Fleet map with a red mismatch marker -> evidence/fleet-map/02-fleet-map.png\n- [ ] screenshot: the detail card of one mismatch -> evidence/fleet-map/03-detail.png\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
