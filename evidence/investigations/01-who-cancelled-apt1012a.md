# Who cancelled DRV012's earlier appointment (Dock D1, 10:00-11:00)?

**Question (step 0a):** in a manual test the status answer said "Your earlier one (Dock D1, 10:00 to 11:00) is cancelled". If the system cancelled a confirmed booking on its own when no slot was found, that would break the rule that the agent never changes a committed booking alone.

**Method:** read-only queries on COPIES of the databases (a fresh build of the supplied seed, and a copy of the work database used for the manual tests), plus a read of every code path that writes `CANCELLED`.

**Result:** the appointment is APT1012A (shipment SHP1012, slot SLOT-JAI-003 = Dock D1, 2026-08-04 10:00). It was booked and confirmed on 2026-08-01 (booked 11:50, confirmed 11:55), and CANCELLED on 2026-08-04 at 09:40 with the reason "Driver ETA moved beyond slot". **The row is byte-identical in the untouched seed and in the work database**, so it comes from the SUPPLIED data (the snapshot's own history, written before this assistant existed), not from our code:
```
seed:  APT1012A | CANCELLED | is_current 0 | SLOT-JAI-003 | booked 2026-08-01T11:50 | confirmed 2026-08-01T11:55 | cancelled_at 2026-08-04T09:40 | Driver ETA moved beyond slot
work:  APT1012A | CANCELLED | is_current 0 | SLOT-JAI-003 | booked 2026-08-01T11:50 | confirmed 2026-08-01T11:55 | cancelled_at 2026-08-04T09:40 | Driver ETA moved beyond slot
```
The four confirmed-then-cancelled appointments in the work database (APT1008 customer cancelled, APT1012A, APT1016A heavy vehicle ETA moved, APT1019 shipment cancelled) are the same four in the seed.

**Code paths that can write CANCELLED** (`capacity.py`): (1) a stale PENDING replacement superseded by a newer choice; (2) the OWN-facility swap, when the DRIVER confirms a new choice (their own reschedule); (3) and (5) a PENDING request that lapses; (4) the warehouse's own confirm of a replacement (RESCHEDULED). None cancels a CONFIRMED booking on its own: when no slot exists the assistant writes a hand-off and leaves every booking as it is. `reconcile.py` never writes CANCELLED on a confirmed row (it proposes a replacement for approval). A test pins this (`tests/test_closing_reply.py::test_no_code_path_cancels_a_confirmed_appointment...`).

**Conclusion:** no violation. The wording "is cancelled" was accurate: it reported the supplied data. One thing the reply could do better: say who/why (reason "Driver ETA moved beyond slot", on 4 Aug 09:40, in the supplied history). Left as is.
