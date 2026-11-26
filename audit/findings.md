# Data audit: SetuHaul snapshot (4 Aug 2026, Asia/Kolkata +05:30)

Database: `data/setuhaul_work.db` (copy of the supplied DB, audited read-only). Every issue below has a `.sql` and a raw `.txt` result in `evidence/01-data-audit/` (file number in brackets).
Classification: F = fact, E = estimate, A = assumption, U = unknown. Snapshot time is NOT stored in the DB (see issue 7).
Audit run by the `data-auditor` subagent; issues 1 and 2 re-verified by the main session and by the reviewer, supporting queries in [13].
Reproduce: `data/setuhaul_work.db` is gitignored. Copy `SetuHaul_Data_Package/setuhaul_freight_operations.db` there, then `sqlite3 -readonly data/setuhaul_work.db < evidence/01-data-audit/NN-*.sql`.
Note: issue numbers differ from evidence file numbers (for example issue 7 is file [08] and issue 8 is file [07]); always use the bracketed file number.
Data in the repo (contact name, phone, email domain `.example`) is synthetic classroom data, not real PII.

## Top issues (severity-ranked)

| # | Sev | Issue | Class | Evidence |
|---|---|---|---|---|
| 1 | CRITICAL | APT1005 (SHP1005, CONFIRMED) sits on SLOT-JAI-030 (D3, status OPEN) but breakdown DEVT001 (D3, 09:15-13:00) overlaps it. Only slots 031-033 were blocked and `docks.dock_status` is still ACTIVE. DEVT003 (D2 capacity reduction, 08:00-09:20) overlaps APT1002 and APT1004 (SLOT-JAI-015/016) and no slot or dock field represents it. | F | [02] |
| 2 | CRITICAL | APT1015A (SHP1015, reefer, CONFIRMED) holds SLOT-JAI-066 (D5, 17:00-18:00) but ETA is 18:30. D5 is in maintenance from 18:00 (DEVT002), slots 067-070 BLOCKED, so no valid reefer slot exists. Escalation email OM004 has status FAILED and contact CON005 is "Vacant Position" with no email. | F | [04], [11] |
| 3 | HIGH | ETA after slot end: APT1006 (ETA 11:20, slot ends 11:00) and APT1015A. Unload minutes exceed slot length (60 min) for APT1002 (70), APT1005 (75), APT1009 (75), APT1014A (75). ETA + unload overruns the slot for 7 appointments (E). | F + E | [04] |
| 4 | HIGH | APT1002 is IN_PROGRESS on D2 from 08:08 and projects to 09:18 (70 min expected, E). APT1004 holds the next D2 slot (SLOT-JAI-016, 09:00), ETA 09:20. Different slot_ids, so `ux_active_appointment_per_slot` cannot see the clash. | F + E | [12] |
| 5 | HIGH | Weight: APT1005 load 20500 kg on D3 (max 20000), APT1014A 21000 kg on D1 (max 20000). Assumes the dock max is compared with load weight, not gross weight. No `required_dock_type` mismatch and no refrigeration/RULE004 violation (0 rows). | A | [03] |
| 6 | MED-HIGH | Driver double assignments. DRV004: SHP1004 and SHP1020 on VEH004 (slots 09:00 and 18:00, no overlap). THR010/EXC010 have `shipment_id` NULL ("late by 45 min", unattributable) and the delay is in no ETA. DRV003 has SHP1003 (WAITING) and SHP1018 (ASSIGNED), both Jaipur, on VEH003. DRV006 has SHP1006 (Jaipur, IN_TRANSIT) and SHP1021 (Gurugram, ASSIGNED) on VEH015, travel time unknown. DRV007 has SHP1007 (VEH008) and SHP1016 (VEH007), both Jaipur and IN_TRANSIT (unresolvable). No unique index on driver or vehicle (shipments has two autoindexes and `ix_shipments_destination_status` only). | F + U | [05], [13] |
| 7 | MEDIUM | Pending confirmations: `appointments` has no expiry/TTL column. APT1013A (booked 09:32) and APT1014A (09:52) both target 11:00-12:00 slots. OM002 for APT1013A is still QUEUED. ETA008 (SHP1013 "late by one hour", LOW) is an inference and its clarifying question is unanswered. The snapshot time is unknown: the latest timestamp in the DB is 16:30 (APT1015A/SHP1015; OM004 sent 16:25, see [12]), while the Jaipur morning chat rows stop at 10:12. Age is 43 and 23 min if the snapshot is 10:15 (an assumption used by the [08] query) or 418 and 398 min if it is 16:30. | F + U | [08] |
| 8 | MEDIUM | ETA provenance: SHP1002, 1009, 1010, 1011 have `latest_eta_ts` moved 3-5 min with no `eta_updates` row, and `v_latest_eta` labels them ORIGINAL_PLAN with confidence defaulted to HIGH. ETA012 (SHP1017) collapses a 12:30-13:00 range to 12:45. SHP1019 is cancelled but keeps an effective ETA of 16:00. No chat ETA disagrees with `v_latest_eta`. | F | [07] |
| 9 | MEDIUM | Duplicates: MSG015 (is_duplicate=1) and EXC009 (DUPLICATE) share `dedupe_key` DRV006-SHP1006-20260804-0934 with EXC001. External ids differ (wa-9001 vs wa-9009) and THR009 is a second thread for the same driver and shipment. No unique index on `dedupe_key` or `external_message_id`, so only the flags prevent double counting. | F | [06] |
| 10 | LOW-MED | RULE005 (21:00): SLOT-JAI-014, 028, 042, 056 (D1-D4) start exactly at 21:00 and are OPEN (boundary case, A). SLOT-JAI-079 (D6) runs 20:00-21:30, so unload could start before the cutoff and finish after it. No active appointment is at or after 21:00. | F + A | [10] |

## Checked and clean (0 rows)
Overlapping slots on one dock [01]. NO_SHOW/CANCELLED rows still `is_current=1` [09]. Appointments on BLOCKED slots [02]. Slots outside facility hours. Timestamps without +05:30. Dock-type mismatch. Also from [09]: `replaced_appointment_id` is NULL on all 20 rows, and SHP1012, 1016, 1018 have no current active appointment while SHP1021 (Gurugram) has none at all.

## What the two partial unique indexes do NOT cover
Overlapping time windows on a dock (the `UNIQUE (dock_id, slot_start_ts, slot_end_ts)` helps only for identical windows). `dock_status_events` vs `docks.dock_status` vs `slot_status`. Dock type, weight, refrigeration. ETA vs slot end. Unload vs slot length. Driver and vehicle uniqueness. Pending expiry. Duplicate chat messages and `dedupe_key`. Two appointments on different slots that share a dock and time.

## Facts vs estimates vs assumptions vs unknowns (scheduler inputs)
| Column | Class | Note |
|---|---|---|
| ETA | F only from gate-in/check-in; E if driver-declared | ETA008 and ETA012 are inferences. Updates for SHP1002/1009/1010/1011 are U. |
| Gate-to-dock minutes | E (n=2) | CHK1001 20 min, CHK1002 7 min. Dock-to-unload-start 5 and 3 min. Three check-ins have no data. Varies by facility (A). |
| `expected_unload_min` | A | One actual: 42 vs 50 expected. SHP1002 is running over. |
| `slot_status` | F for BLOCKED | Stale or partial for DEVT001, absent for DEVT003. |
| Dock events | F as records | Their effect on slots is U. |
| `priority_code` | F as a value | How it weights ordering is a policy A. |

## Consequences for the build (feeds the decision register)
- Feasibility must check `dock_status_events` directly, not only `slot_status` (issues 1-2).
- Compare ETA + gate-to-dock + unload against slot end, not ETA alone (3-4).
- Add expiry for pending confirmations (new `slot_holds` table with `hold_expires_ts`, approved) and an `idempotency_key` (7, 9).
- Escalation paths must not depend on OM004 or CON005 (2).
- Ambiguous driver shipments must be clarified, never guessed (6).
- Do not clean the data: the planted problems are the test.

## Screenshots pending (Yadi)
- [ ] `[02]` APT1005 + DEVT001 rows -> `evidence/01-data-audit/02-*.png`
- [ ] `[04]` APT1006 + APT1015A rows
- [ ] `[12]` APT1002 + APT1004 rows
- [ ] `[03]` weight rows
- [ ] `[05]` DRV004 rows and THR010 NULL shipment_id
- [ ] `[08]` pragma result and pending ages
- [ ] `[06]` shared dedupe_key
- [ ] `[11]` CON005 and OM004 rows
- [ ] `[07]` ORIGINAL_PLAN rows from `v_latest_eta`
- [ ] `[01]` and `[09]` clean results

## Class guidance item 6: bad data (2026-11-26). Findings BEFORE any fix
SQL: `scripts/audit_bad_data.py` (pre-written, read-only, run on a copy of the seed). Raw output: evidence/01-data-audit/14-bad-data-class-guidance.txt.
1. **Two shipments sharing one confirmed slot: 0 rows** (Q1 and Q1b, with and without `is_current`). The supplied unique index `one active appointment per slot` makes it impossible in this snapshot, so the premise only happens if another system writes around the index. We do not invent it.
2. **Two PENDING_CONFIRMATION rows** (Q2): APT1013A (SHP1013, D2 11:00, booked 09:32) and APT1014A (SHP1014, D1 11:00, booked 09:52). At the snapshot time 10:15 with the 30-minute rule: APT1013A LAPSED at 10:02 (13 minutes ago), APT1014A still live until 10:22.
   - APT1014A also cannot work as booked: the load is 21,000 kg and D1 limits 20,000 kg (DOCK_WEIGHT_LIMIT), the shipment is CRITICAL priority, ETA 11:25 is after the slot start 11:00.
   - APT1013A: the truck can reach the dock at 11:15, the slot starts 11:00 (arrives after the start).
3. **Confirmed appointments on a dock with an event overlapping the slot** (Q3): APT1005 (SHP1005, HIGH, D3 09:00-10:00) vs DEVT001 BREAKDOWN 09:15-13:00: the slot is dead, and the 20,500 kg load exceeds D3's 20,000 kg limit anyway (two independent reasons). APT1004 (SHP1004, D2 09:00-10:00) overlaps DEVT003 CAPACITY_REDUCTION 08:00-09:20: not a blocking event, but the slot is also taken by spillover (item 4).
4. **Spillover collisions** (feasibility with the appointment ignored, at 10:15): APT1004 on D2 09:00 is taken because APT1002 (SHP1002, IN_PROGRESS since 08:00, 70 minutes to unload) runs into SLOT-JAI-016; APT1017 on D1 12:00 is taken because the pending APT1014A (75 minutes) on the previous slot runs into SLOT-JAI-005. Two promises that cannot both be kept in full, although the unique index sees nothing wrong.
5. **Clean**: no overlapping slots with two active appointments (Q4), no shipment with two current appointments (Q5), no appointment on a blocked slot, no appointment at the wrong facility (Q8), none for cancelled or completed shipments (Q9).
Candidate selling-point edge cases (to choose together): (a) the lapsed pending request that still occupies a slot (APT1013A); (b) a pending request on a dock the load can never use (APT1014A, CRITICAL); (c) a confirmed appointment on a broken, overweight dock (APT1005); (d) the spillover collision pair (APT1002/APT1004, APT1014A/APT1017).
