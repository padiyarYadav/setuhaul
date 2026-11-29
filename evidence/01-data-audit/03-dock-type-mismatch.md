# Dock type and weight vs shipment
- **Date/time:** 2026-11-20 (snapshot data 2026-08-04 +05:30)
- **What we did:** ran `03-dock-type-mismatch.sql` read-only against `data/setuhaul_work.db`.
- **What happened:** No dock-type mismatch; two weight rows over dock max (APT1005, APT1014A), an assumption.

```
appointment_id  shipment_id  appointment_status    required_dock_type  tc  load_weight_kg  dock_id      dock_type  supports_refrigerated  max_vehicle_weight_kg  violation
--------------  -----------  --------------------  ------------------  --  --------------  -----------  ---------  ---------------------  ---------------------  ---------
APT1005         SHP1005      CONFIRMED             STANDARD            0   20500           DOCK-JAI-D3  STANDARD   0                      20000                  WEIGHT   
APT1014A        SHP1014      PENDING_CONFIRMATION  STANDARD            0   21000           DOCK-JAI-D1  STANDARD   0                      20000                  WEIGHT   
```

- **Why it matters:** not covered by the two partial unique indexes; see `audit/findings.md`.
- **Fix or guardrail:** Add weight rule to feasibility; state the assumption.
- **Re-test result:** n/a (audit only, data is not cleaned).
- **Slide use:** data audit slide, one proof query per issue.
- **Evidence format:** the result is kept as text, not an image: query `evidence/01-data-audit/03-dock-type-mismatch.sql`, raw output `evidence/01-data-audit/03-dock-type-mismatch.txt`.
