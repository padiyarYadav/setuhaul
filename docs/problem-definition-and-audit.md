# SetuHaul: Problem Definition Sheet and data audit

Generated 0ce806b. Every result below was produced by running the stored query against the supplied snapshot (4 Aug 2026, Asia/Kolkata +05:30) opened read-only. Re-run: `python scripts/build_audit_doc.py SetuHaul_Data_Package/setuhaul_freight_operations.db`.
The data is synthetic classroom data, not real people.

## 1. Problem definition

**Client.** SetuHaul Logistics, an Indian third-party logistics company moving full-truckload freight: 280-360 loads a day, 6 destination facilities, 32 dock doors, 190-240 receiving appointments a day, 5 ops coordinators per shift. There is no live GPS: an ETA comes from the plan or from what the driver says. The test snapshot is smaller (2 facilities, 9 docks, 21 shipments); we design for the full scale.

**Problem.** When a truck breaks down or runs late, the driver messages. 15-25 such messages a day is normal, 20-35 inside 30 minutes in a disruption spike (rain, a road closure), but replacement dock slots stay few. The driver needs an answer fast; the warehouse can only keep promises it can honour. Two drivers who both say yes to the same open slot must not both be told yes.

**What we built to solve it.** A conversational exception service for late drivers, a capacity layer that never double-books a slot, and a hand-off to a person when no safe answer exists. The model only talks; feasibility, ranking and the booking itself are code and one atomic database transaction.

**Who uses it.** Driver (chat), warehouse planner (confirms or rejects requests), ops coordinator (takes over escalations), admin, head of ops (readout).

**Success measures.** Time to a usable outcome; share resolved without a person; conflicting or duplicate bookings (target 0); options later found infeasible; correct no-slot escalations; driver wait after rescheduling; slot use; priority-policy violations; clarifying questions per case.

**Out of scope for now.** Real SMS/WhatsApp/calls, live GPS, other languages, solver for whole-day replanning beyond a read-only replan.

## 2. What the supplied database already guarantees, and what it does not

The database has two partial unique indexes: one active appointment per slot, one current active appointment per shipment. They do NOT see: overlapping time windows on a dock, a dock breakdown that leaves its slot marked OPEN, dock type or weight limits, an ETA after the slot ends, an unload longer than the slot, a pending request that never expires, or a duplicate message with a new external id. The issues below are those gaps, found by query. We did not clean the data: the planted problems are the test.

## 3. Facts, estimates, assumptions, unknowns

| Input | Class | Note |
|---|---|---|
| ETA | F only from gate-in/check-in; E if driver-declared | Some updates have no provenance row (U) |
| Gate-to-dock minutes | E (n=2) | 20 and 7 minutes seen; varies by facility (A) |
| `expected_unload_min` | A | One actual: 42 vs 50 expected |
| `slot_status` | F for BLOCKED | Stale or partial next to dock events |
| Dock events | F as records | Their effect on slots is U |
| `priority_code` | F as a value | How it weights ordering is a policy (A) |
| Snapshot time | U | Not stored; we assume 10:15 on 4 Aug (A) |
| Pending confirmation lifetime | A | About 30 minutes; the database has no expiry column |

## 4. The audit: 10 issues

## Data issues, worst first

| # | Severity | Class (F fact, E estimate, A assumption, U unknown) | Headline |
|---|---|---|---|
| 1 | CRITICAL | F | APT1005 (SHP1005, CONFIRMED) sits on SLOT-JAI-030 (D3, status OPEN) but breakdown DEVT001 (D3, 09:15-13:00) overlaps it |
| 2 | CRITICAL | F | APT1015A (SHP1015, reefer, CONFIRMED) holds SLOT-JAI-066 (D5, 17:00-18:00) but ETA is 18:30 |
| 3 | HIGH | F + E | ETA after slot end: APT1006 (ETA 11:20, slot ends 11:00) and APT1015A |
| 4 | HIGH | F + E | APT1002 is IN_PROGRESS on D2 from 08:08 and projects to 09:18 (70 min expected, E) |
| 5 | HIGH | A | Weight: APT1005 load 20500 kg on D3 (max 20000), APT1014A 21000 kg on D1 (max 20000) |
| 6 | MED-HIGH | F + U | Driver double assignments |
| 7 | MEDIUM | F + U | Pending confirmations: `appointments` has no expiry/TTL column |
| 8 | MEDIUM | F | ETA provenance: SHP1002, 1009, 1010, 1011 have `latest_eta_ts` moved 3-5 min with no `eta_updates` row, and `v_latest_eta` labels them ORIGI |
| 9 | MEDIUM | F | Duplicates: MSG015 (is_duplicate=1) and EXC009 (DUPLICATE) share `dedupe_key` DRV006-SHP1006-20260804-0934 with EXC001 |
| 10 | LOW-MED | F + A | RULE005 (21:00): SLOT-JAI-014, 028, 042, 056 (D1-D4) start exactly at 21:00 and are OPEN (boundary case, A) |

### Issue 1 (CRITICAL, F) : the top issue

APT1005 (SHP1005, CONFIRMED) sits on SLOT-JAI-030 (D3, status OPEN) but breakdown DEVT001 (D3, 09:15-13:00) overlaps it. Only slots 031-033 were blocked and `docks.dock_status` is still ACTIVE. DEVT003 (D2 capacity reduction, 08:00-09:20) overlaps APT1002 and APT1004 (SLOT-JAI-015/016) and no slot or dock field represents it.

**Query and result [02]** (`evidence/01-data-audit/02-booking-on-blocked-or-down-dock.sql`)

```sql
-- (a) active appointments on BLOCKED/CLOSED slots
SELECT ap.appointment_id, ap.shipment_id, ap.appointment_status, s.slot_id, s.dock_id, s.slot_start_ts, s.slot_end_ts, s.slot_status, s.block_reason
FROM appointments ap JOIN appointment_slots s USING(slot_id)
WHERE ap.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS') AND s.slot_status<>'OPEN';
```
```
(0 rows)
```

```sql
-- (b) active appointments overlapping a dock_status_event (slot still OPEN or not)
SELECT ap.appointment_id, ap.shipment_id, ap.appointment_status, s.slot_id, s.slot_status, s.slot_start_ts, s.slot_end_ts, e.dock_event_id, e.event_type, e.event_start_ts, e.event_end_ts
FROM appointments ap JOIN appointment_slots s USING(slot_id)
JOIN dock_status_events e ON e.dock_id=s.dock_id AND e.event_type<>'REOPENED'
 AND s.slot_start_ts<COALESCE(e.event_end_ts,'9999') AND e.event_start_ts<s.slot_end_ts
WHERE ap.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS');
```
```
appointment_id  shipment_id  appointment_status  slot_id       slot_status  slot_start_ts              slot_end_ts                dock_event_id  event_type          event_start_ts             event_end_ts
--------------  -----------  ------------------  ------------  -----------  -------------------------  -------------------------  -------------  ------------------  -------------------------  -------------------------
APT1005         SHP1005      CONFIRMED           SLOT-JAI-030  OPEN         2026-08-04T09:00:00+05:30  2026-08-04T10:00:00+05:30  DEVT001        BREAKDOWN           2026-08-04T09:15:00+05:30  2026-08-04T13:00:00+05:30
APT1002         SHP1002      IN_PROGRESS         SLOT-JAI-015  OPEN         2026-08-04T08:00:00+05:30  2026-08-04T09:00:00+05:30  DEVT003        CAPACITY_REDUCTION  2026-08-04T08:00:00+05:30  2026-08-04T09:20:00+05:30
APT1004         SHP1004      CONFIRMED           SLOT-JAI-016  OPEN         2026-08-04T09:00:00+05:30  2026-08-04T10:00:00+05:30  DEVT003        CAPACITY_REDUCTION  2026-08-04T08:00:00+05:30  2026-08-04T09:20:00+05:30
```

```sql
-- (c) OPEN slots that overlap a dock event (bookable by the unique indexes)
SELECT e.dock_event_id, e.event_type, s.slot_id, s.slot_status, s.slot_start_ts, s.slot_end_ts
FROM dock_status_events e JOIN appointment_slots s ON s.dock_id=e.dock_id
 AND s.slot_start_ts<COALESCE(e.event_end_ts,'9999') AND e.event_start_ts<s.slot_end_ts
WHERE s.slot_status='OPEN' ORDER BY 1,3;
```
```
dock_event_id  event_type          slot_id       slot_status  slot_start_ts              slot_end_ts
-------------  ------------------  ------------  -----------  -------------------------  -------------------------
DEVT001        BREAKDOWN           SLOT-JAI-030  OPEN         2026-08-04T09:00:00+05:30  2026-08-04T10:00:00+05:30
DEVT003        CAPACITY_REDUCTION  SLOT-JAI-015  OPEN         2026-08-04T08:00:00+05:30  2026-08-04T09:00:00+05:30
DEVT003        CAPACITY_REDUCTION  SLOT-JAI-016  OPEN         2026-08-04T09:00:00+05:30  2026-08-04T10:00:00+05:30
```

```sql
-- (d) actual_dock_id on a checkin vs dock event
SELECT c.checkin_id,c.shipment_id,c.actual_dock_id,c.queue_state,c.notes FROM facility_checkins c WHERE c.notes LIKE '%dock D3%';
```
```
checkin_id  shipment_id  actual_dock_id  queue_state               notes
----------  -----------  --------------  ------------------------  --------------------------------------------------------
CHK1005     SHP1005                      WAITING_DOCK_UNAVAILABLE  Assigned dock D3 failed before truck could be called in.
```

### Issue 2 (CRITICAL, F)

APT1015A (SHP1015, reefer, CONFIRMED) holds SLOT-JAI-066 (D5, 17:00-18:00) but ETA is 18:30. D5 is in maintenance from 18:00 (DEVT002), slots 067-070 BLOCKED, so no valid reefer slot exists. Escalation email OM004 has status FAILED and contact CON005 is "Vacant Position" with no email.

**Query and result [04]** (`evidence/01-data-audit/04-eta-after-slot-end.sql`)

```sql
-- effective ETA (v_latest_eta) later than slot end / later than slot start+grace for the current active appointment
SELECT ap.appointment_id, ap.shipment_id, ap.appointment_status, s.slot_id, s.dock_id, s.slot_start_ts, s.slot_end_ts, v.effective_eta_ts, v.eta_source, v.eta_confidence,
 CAST(ROUND((julianday(v.effective_eta_ts)-julianday(s.slot_end_ts))*1440) AS INT) AS min_after_slot_end,
 CAST(ROUND((julianday(s.slot_end_ts)-julianday(s.slot_start_ts))*1440) AS INT) AS slot_len_min, sh.expected_unload_min
FROM appointments ap JOIN appointment_slots s USING(slot_id) JOIN v_latest_eta v USING(shipment_id) JOIN shipments sh USING(shipment_id)
WHERE ap.is_current=1 AND ap.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')
 AND v.effective_eta_ts>s.slot_end_ts ORDER BY ap.appointment_id;
```
```
appointment_id  shipment_id  appointment_status  slot_id       dock_id      slot_start_ts              slot_end_ts                effective_eta_ts           eta_source       eta_confidence  min_after_slot_end  slot_len_min  expected_unload_min
--------------  -----------  ------------------  ------------  -----------  -------------------------  -------------------------  -------------------------  ---------------  --------------  ------------------  ------------  -------------------
APT1006         SHP1006      CONFIRMED           SLOT-JAI-045  DOCK-JAI-D4  2026-08-04T10:00:00+05:30  2026-08-04T11:00:00+05:30  2026-08-04T11:20:00+05:30  DRIVER_DECLARED  HIGH            20                  60            45
APT1015A        SHP1015      CONFIRMED           SLOT-JAI-066  DOCK-JAI-D5  2026-08-04T17:00:00+05:30  2026-08-04T18:00:00+05:30  2026-08-04T18:30:00+05:30  DRIVER_DECLARED  HIGH            30                  60            60
```

```sql
-- unload minutes vs slot length (all current active)
SELECT ap.appointment_id, sh.shipment_id, sh.expected_unload_min, CAST(ROUND((julianday(s.slot_end_ts)-julianday(s.slot_start_ts))*1440) AS INT) slot_len_min
FROM appointments ap JOIN shipments sh USING(shipment_id) JOIN appointment_slots s USING(slot_id)
WHERE ap.is_current=1 AND ap.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')
 AND sh.expected_unload_min>(julianday(s.slot_end_ts)-julianday(s.slot_start_ts))*1440;
```
```
appointment_id  shipment_id  expected_unload_min  slot_len_min
--------------  -----------  -------------------  ------------
APT1002         SHP1002      70                   60
APT1004         SHP1004      60                   60
APT1005         SHP1005      75                   60
APT1007         SHP1007      60                   60
APT1009         SHP1009      75                   60
APT1014A        SHP1014      75                   60
APT1020         SHP1020      60                   60
```

**Query and result [11]** (`evidence/01-data-audit/11-null-contact-data.sql`)

```sql
SELECT 'facility_contacts' t, contact_id id, contact_role, contact_name, email, phone, active_flag FROM facility_contacts WHERE email IS NULL OR email='' OR phone IS NULL OR phone='' OR contact_name LIKE '%Vacant%';
```
```
t                  id      contact_role             contact_name     email  phone            active_flag
-----------------  ------  -----------------------  ---------------  -----  ---------------  -----------
facility_contacts  CON005  NIGHT_SHIFT_COORDINATOR  Vacant Position         +91-124-5001209  1
```

```sql
SELECT 'carriers', carrier_id, carrier_name, contact_email, contact_phone FROM carriers WHERE contact_email IS NULL OR contact_phone IS NULL;
```
```
(0 rows)
```

```sql
SELECT 'drivers' t, driver_id, driver_name, phone, home_base_city FROM drivers WHERE phone IS NULL OR phone='' OR home_base_city IS NULL;
```
```
(0 rows)
```

```sql
SELECT 'checkins nulls', COUNT(*) FROM facility_checkins WHERE queue_position IS NULL;
```
```
'checkins nulls'  COUNT(*)
----------------  --------
checkins nulls    2
```

```sql
-- active contact in GGN for night shift
SELECT facility_id, contact_role, active_flag, contact_name, email IS NULL no_email FROM facility_contacts WHERE facility_id='FAC-GGN-01';
```
```
facility_id  contact_role             active_flag  contact_name     no_email
-----------  -----------------------  -----------  ---------------  --------
FAC-GGN-01   WAREHOUSE_COORDINATOR    1            Rohit Arora      0
FAC-GGN-01   NIGHT_SHIFT_COORDINATOR  1            Vacant Position  1
```

```sql
-- operational_messages recipients that are empty
SELECT operational_message_id, recipient_address, delivery_status FROM operational_messages WHERE recipient_address IS NULL OR recipient_address='' OR delivery_status='FAILED';
```
```
operational_message_id  recipient_address             delivery_status
----------------------  ----------------------------  ---------------
OM004                   night.shift@setuhaul.example  FAILED
```

### Issue 3 (HIGH, F + E)

ETA after slot end: APT1006 (ETA 11:20, slot ends 11:00) and APT1015A. Unload minutes exceed slot length (60 min) for APT1002 (70), APT1005 (75), APT1009 (75), APT1014A (75). ETA + unload overruns the slot for 7 appointments (E).

**Query and result [04]** (`evidence/01-data-audit/04-eta-after-slot-end.sql`)

```sql
-- effective ETA (v_latest_eta) later than slot end / later than slot start+grace for the current active appointment
SELECT ap.appointment_id, ap.shipment_id, ap.appointment_status, s.slot_id, s.dock_id, s.slot_start_ts, s.slot_end_ts, v.effective_eta_ts, v.eta_source, v.eta_confidence,
 CAST(ROUND((julianday(v.effective_eta_ts)-julianday(s.slot_end_ts))*1440) AS INT) AS min_after_slot_end,
 CAST(ROUND((julianday(s.slot_end_ts)-julianday(s.slot_start_ts))*1440) AS INT) AS slot_len_min, sh.expected_unload_min
FROM appointments ap JOIN appointment_slots s USING(slot_id) JOIN v_latest_eta v USING(shipment_id) JOIN shipments sh USING(shipment_id)
WHERE ap.is_current=1 AND ap.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')
 AND v.effective_eta_ts>s.slot_end_ts ORDER BY ap.appointment_id;
```
```
appointment_id  shipment_id  appointment_status  slot_id       dock_id      slot_start_ts              slot_end_ts                effective_eta_ts           eta_source       eta_confidence  min_after_slot_end  slot_len_min  expected_unload_min
--------------  -----------  ------------------  ------------  -----------  -------------------------  -------------------------  -------------------------  ---------------  --------------  ------------------  ------------  -------------------
APT1006         SHP1006      CONFIRMED           SLOT-JAI-045  DOCK-JAI-D4  2026-08-04T10:00:00+05:30  2026-08-04T11:00:00+05:30  2026-08-04T11:20:00+05:30  DRIVER_DECLARED  HIGH            20                  60            45
APT1015A        SHP1015      CONFIRMED           SLOT-JAI-066  DOCK-JAI-D5  2026-08-04T17:00:00+05:30  2026-08-04T18:00:00+05:30  2026-08-04T18:30:00+05:30  DRIVER_DECLARED  HIGH            30                  60            60
```

```sql
-- unload minutes vs slot length (all current active)
SELECT ap.appointment_id, sh.shipment_id, sh.expected_unload_min, CAST(ROUND((julianday(s.slot_end_ts)-julianday(s.slot_start_ts))*1440) AS INT) slot_len_min
FROM appointments ap JOIN shipments sh USING(shipment_id) JOIN appointment_slots s USING(slot_id)
WHERE ap.is_current=1 AND ap.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')
 AND sh.expected_unload_min>(julianday(s.slot_end_ts)-julianday(s.slot_start_ts))*1440;
```
```
appointment_id  shipment_id  expected_unload_min  slot_len_min
--------------  -----------  -------------------  ------------
APT1002         SHP1002      70                   60
APT1004         SHP1004      60                   60
APT1005         SHP1005      75                   60
APT1007         SHP1007      60                   60
APT1009         SHP1009      75                   60
APT1014A        SHP1014      75                   60
APT1020         SHP1020      60                   60
```

### Issue 4 (HIGH, F + E)

APT1002 is IN_PROGRESS on D2 from 08:08 and projects to 09:18 (70 min expected, E). APT1004 holds the next D2 slot (SLOT-JAI-016, 09:00), ETA 09:20. Different slot_ids, so `ux_active_appointment_per_slot` cannot see the clash.

**Query and result [12]** (`evidence/01-data-audit/12-dock-overrun-and-gate-to-dock.sql`)

```sql
-- (a) in-progress unload projected end vs next slot on same dock, vs the appointment holding that next slot
SELECT c.checkin_id, c.shipment_id, c.actual_dock_id, c.unload_start_ts, sh.expected_unload_min,
 strftime('%Y-%m-%dT%H:%M', julianday(c.unload_start_ts)+sh.expected_unload_min/1440.0+0.2291667) projected_unload_end_ist,
 ns.slot_id next_slot, ns.slot_start_ts, nap.appointment_id next_appt, nap.shipment_id, v.effective_eta_ts next_eta
FROM facility_checkins c JOIN shipments sh USING(shipment_id)
JOIN appointment_slots ns ON ns.dock_id=c.actual_dock_id AND ns.slot_start_ts>c.unload_start_ts
JOIN appointments nap ON nap.slot_id=ns.slot_id AND nap.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')
JOIN v_latest_eta v ON v.shipment_id=nap.shipment_id
WHERE c.unload_start_ts IS NOT NULL AND c.unload_end_ts IS NULL
 AND strftime('%Y-%m-%dT%H:%M', julianday(c.unload_start_ts)+sh.expected_unload_min/1440.0+0.2291667) > substr(ns.slot_start_ts,1,16)
 AND ns.slot_start_ts=(SELECT MIN(slot_start_ts) FROM appointment_slots z WHERE z.dock_id=c.actual_dock_id AND z.slot_start_ts>c.unload_start_ts);
```
```
checkin_id  shipment_id  actual_dock_id  unload_start_ts            expected_unload_min  projected_unload_end_ist  next_slot     slot_start_ts              next_appt  shipment_id  next_eta
----------  -----------  --------------  -------------------------  -------------------  ------------------------  ------------  -------------------------  ---------  -----------  -------------------------
CHK1002     SHP1002      DOCK-JAI-D2     2026-08-04T08:08:00+05:30  70                   2026-08-04T09:18          SLOT-JAI-016  2026-08-04T09:00:00+05:30  APT1004    SHP1004      2026-08-04T09:20:00+05:30
```

```sql
-- (b) observed gate->dock, dock->unload, unload duration vs expected (only rows with data)
SELECT c.checkin_id, c.shipment_id, CAST(ROUND((julianday(dock_in_ts)-julianday(gate_in_ts))*1440) AS INT) gate_to_dock_min,
 CAST(ROUND((julianday(unload_start_ts)-julianday(dock_in_ts))*1440) AS INT) dock_to_unload_min,
 CAST(ROUND((julianday(unload_end_ts)-julianday(unload_start_ts))*1440) AS INT) actual_unload_min, sh.expected_unload_min
FROM facility_checkins c JOIN shipments sh USING(shipment_id);
```
```
checkin_id  shipment_id  gate_to_dock_min  dock_to_unload_min  actual_unload_min  expected_unload_min
----------  -----------  ----------------  ------------------  -----------------  -------------------
CHK1001     SHP1001      20                5                   42                 50
CHK1002     SHP1002      7                 3                                      70
CHK1003     SHP1003                                                               45
CHK1004     SHP1004                                                               60
CHK1005     SHP1005                                                               75
```

```sql
-- (c) latest timestamp present per table (snapshot time is not recorded anywhere)
SELECT 'appointments' t, MAX(updated_at) FROM appointments UNION ALL SELECT 'shipments', MAX(updated_at) FROM shipments UNION ALL SELECT 'chat', MAX(message_ts) FROM chat_messages
UNION ALL SELECT 'eta', MAX(created_at) FROM eta_updates UNION ALL SELECT 'opmsg', MAX(sent_at) FROM operational_messages;
```
```
t             MAX(updated_at)
------------  -------------------------
appointments  2026-08-04T16:30:00+05:30
shipments     2026-08-04T16:30:00+05:30
chat          2026-08-04T16:24:08+05:30
eta           2026-08-04T16:25:00+05:30
opmsg         2026-08-04T16:25:00+05:30
```

### Issue 5 (HIGH, A)

Weight: APT1005 load 20500 kg on D3 (max 20000), APT1014A 21000 kg on D1 (max 20000). Assumes the dock max is compared with load weight, not gross weight. No `required_dock_type` mismatch and no refrigeration/RULE004 violation (0 rows).

**Query and result [03]** (`evidence/01-data-audit/03-dock-type-mismatch.sql`)

```sql
-- (a) required_dock_type / refrigeration / weight vs dock of the current active appointment
SELECT ap.appointment_id, ap.shipment_id, ap.appointment_status, sh.required_dock_type, sh.temperature_control_required tc, sh.load_weight_kg,
 d.dock_id, d.dock_type, d.supports_refrigerated, d.max_vehicle_weight_kg,
 CASE WHEN sh.required_dock_type NOT IN ('ANY',d.dock_type) THEN 'TYPE ' ELSE '' END ||
 CASE WHEN sh.temperature_control_required=1 AND d.supports_refrigerated=0 THEN 'REEFER ' ELSE '' END ||
 CASE WHEN sh.load_weight_kg>d.max_vehicle_weight_kg THEN 'WEIGHT ' ELSE '' END ||
 CASE WHEN sh.load_weight_kg>25000 AND d.dock_type<>'HEAVY' THEN 'RULE004' ELSE '' END AS violation
FROM appointments ap JOIN shipments sh USING(shipment_id) JOIN appointment_slots s USING(slot_id) JOIN docks d USING(dock_id)
WHERE ap.is_current=1 AND ap.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS') AND violation<>'';
```
```
appointment_id  shipment_id  appointment_status    required_dock_type  tc  load_weight_kg  dock_id      dock_type  supports_refrigerated  max_vehicle_weight_kg  violation
--------------  -----------  --------------------  ------------------  --  --------------  -----------  ---------  ---------------------  ---------------------  ---------
APT1005         SHP1005      CONFIRMED             STANDARD            0   20500           DOCK-JAI-D3  STANDARD   0                      20000                  WEIGHT
APT1014A        SHP1014      PENDING_CONFIRMATION  STANDARD            0   21000           DOCK-JAI-D1  STANDARD   0                      20000                  WEIGHT
```

```sql
-- (b) actual dock used at check-in vs requirement
SELECT c.checkin_id, c.shipment_id, c.actual_dock_id, d.dock_type, sh.required_dock_type, sh.load_weight_kg, d.max_vehicle_weight_kg
FROM facility_checkins c JOIN shipments sh USING(shipment_id) JOIN docks d ON d.dock_id=c.actual_dock_id
WHERE sh.required_dock_type NOT IN ('ANY',d.dock_type) OR sh.load_weight_kg>d.max_vehicle_weight_kg;
```
```
(0 rows)
```

```sql
-- (c) required_dock_type implicit info: temperature_control=1 but required_dock_type<>REEFER, weight>25000 but type<>HEAVY
SELECT shipment_id, required_dock_type, temperature_control_required, load_weight_kg FROM shipments
WHERE (temperature_control_required=1 AND required_dock_type<>'REEFER') OR (load_weight_kg>25000 AND required_dock_type<>'HEAVY');
```
```
(0 rows)
```

### Issue 6 (MED-HIGH, F + U)

Driver double assignments. DRV004: SHP1004 and SHP1020 on VEH004 (slots 09:00 and 18:00, no overlap). THR010/EXC010 have `shipment_id` NULL ("late by 45 min", unattributable) and the delay is in no ETA. DRV003 has SHP1003 (WAITING) and SHP1018 (ASSIGNED), both Jaipur, on VEH003. DRV006 has SHP1006 (Jaipur, IN_TRANSIT) and SHP1021 (Gurugram, ASSIGNED) on VEH015, travel time unknown. DRV007 has SHP1007 (VEH008) and SHP1016 (VEH007), both Jaipur and IN_TRANSIT (unresolvable). No unique index on driver or vehicle (shipments has two autoindexes and `ix_shipments_destination_status` only).

**Query and result [05]** (`evidence/01-data-audit/05-driver-two-active-shipments.sql`)

```sql
-- drivers with >1 non-terminal shipment
SELECT driver_id, COUNT(*) n, GROUP_CONCAT(shipment_id||':'||current_status||'@'||original_eta_ts,' | ') shipments
FROM shipments WHERE current_status NOT IN ('COMPLETED','CANCELLED') GROUP BY driver_id HAVING n>1;
```
```
driver_id  n  shipments
---------  -  -------------------------------------------------------------------------------------------
DRV003     2  SHP1003:WAITING@2026-08-04T08:50:00+05:30 | SHP1018:ASSIGNED@2026-08-04T11:50:00+05:30
DRV004     2  SHP1004:WAITING@2026-08-04T08:45:00+05:30 | SHP1020:ASSIGNED@2026-08-04T18:00:00+05:30
DRV006     2  SHP1006:IN_TRANSIT@2026-08-04T10:20:00+05:30 | SHP1021:ASSIGNED@2026-08-04T14:00:00+05:30
DRV007     2  SHP1007:IN_TRANSIT@2026-08-04T09:50:00+05:30 | SHP1016:IN_TRANSIT@2026-08-04T10:30:00+05:30
```

```sql
-- same drivers: do the active appointment windows overlap in time? (windows widened to ETA)
SELECT a.shipment_id, b.shipment_id, a.driver_id, sa.slot_start_ts, sa.slot_end_ts, sb.slot_start_ts, sb.slot_end_ts, va.effective_eta_ts, vb.effective_eta_ts
FROM shipments a JOIN shipments b ON a.driver_id=b.driver_id AND a.shipment_id<b.shipment_id
JOIN appointments aa ON aa.shipment_id=a.shipment_id AND aa.is_current=1 JOIN appointment_slots sa ON sa.slot_id=aa.slot_id
JOIN appointments ab ON ab.shipment_id=b.shipment_id AND ab.is_current=1 JOIN appointment_slots sb ON sb.slot_id=ab.slot_id
JOIN v_latest_eta va ON va.shipment_id=a.shipment_id JOIN v_latest_eta vb ON vb.shipment_id=b.shipment_id
WHERE a.current_status NOT IN ('COMPLETED','CANCELLED') AND b.current_status NOT IN ('COMPLETED','CANCELLED');
```
```
shipment_id  shipment_id  driver_id  slot_start_ts              slot_end_ts                slot_start_ts              slot_end_ts                effective_eta_ts           effective_eta_ts
-----------  -----------  ---------  -------------------------  -------------------------  -------------------------  -------------------------  -------------------------  -------------------------
SHP1004      SHP1020      DRV004     2026-08-04T09:00:00+05:30  2026-08-04T10:00:00+05:30  2026-08-04T18:00:00+05:30  2026-08-04T19:00:00+05:30  2026-08-04T09:20:00+05:30  2026-08-04T18:00:00+05:30
```

```sql
-- chat threads with no shipment_id for those drivers
SELECT t.thread_id, t.driver_id, t.shipment_id, m.message_text FROM chat_threads t JOIN chat_messages m USING(thread_id) WHERE t.shipment_id IS NULL;
```
```
thread_id  driver_id  shipment_id  message_text
---------  ---------  -----------  -------------------------------------------------------------------------------------------------------
THR010     DRV004                  I will be late by 45 minutes.
THR010     DRV004                  You have two shipments assigned today. Are you referring to ORD-260804-004 or the later ORD-260804-020?
```

**Query and result [13]** (`evidence/01-data-audit/13-supporting-claims.sql`)

```sql
-- (a) dock status for D3/D5 and the events
SELECT dock_id, dock_code, dock_type, dock_status FROM docks WHERE dock_code IN ('D3','D5') AND facility_id='FAC-JAI-01';
```
```
dock_id      dock_code  dock_type  dock_status
-----------  ---------  ---------  -----------
DOCK-JAI-D3  D3         STANDARD   ACTIVE
DOCK-JAI-D5  D5         REEFER     ACTIVE
```

```sql
SELECT * FROM dock_status_events;
```
```
dock_event_id  dock_id      event_type          event_start_ts             event_end_ts               reason                                                  created_at
-------------  -----------  ------------------  -------------------------  -------------------------  ------------------------------------------------------  -------------------------
DEVT001        DOCK-JAI-D3  BREAKDOWN           2026-08-04T09:15:00+05:30  2026-08-04T13:00:00+05:30  Hydraulic dock leveller failure                         2026-08-04T09:16:00+05:30
DEVT002        DOCK-JAI-D5  MAINTENANCE         2026-08-04T18:00:00+05:30  2026-08-04T22:00:00+05:30  Planned refrigeration power maintenance                 2026-08-01T14:00:00+05:30
DEVT003        DOCK-JAI-D2  CAPACITY_REDUCTION  2026-08-04T08:00:00+05:30  2026-08-04T09:20:00+05:30  Unload overrun from prior shift reduced turnover speed  2026-08-04T08:05:00+05:30
```

```sql
-- (b) slots 030-033 (D3) and 066-070 (D5)
SELECT slot_id, dock_id, slot_start_ts, slot_end_ts, slot_status, block_reason FROM appointment_slots WHERE slot_id IN ('SLOT-JAI-030','SLOT-JAI-031','SLOT-JAI-032','SLOT-JAI-033','SLOT-JAI-066','SLOT-JAI-067','SLOT-JAI-068','SLOT-JAI-069','SLOT-JAI-070') ORDER BY slot_id;
```
```
slot_id       dock_id      slot_start_ts              slot_end_ts                slot_status  block_reason
------------  -----------  -------------------------  -------------------------  -----------  -------------------------------
SLOT-JAI-030  DOCK-JAI-D3  2026-08-04T09:00:00+05:30  2026-08-04T10:00:00+05:30  OPEN
SLOT-JAI-031  DOCK-JAI-D3  2026-08-04T10:00:00+05:30  2026-08-04T11:00:00+05:30  BLOCKED      Hydraulic leveller breakdown
SLOT-JAI-032  DOCK-JAI-D3  2026-08-04T11:00:00+05:30  2026-08-04T12:00:00+05:30  BLOCKED      Hydraulic leveller breakdown
SLOT-JAI-033  DOCK-JAI-D3  2026-08-04T12:00:00+05:30  2026-08-04T13:00:00+05:30  BLOCKED      Hydraulic leveller breakdown
SLOT-JAI-066  DOCK-JAI-D5  2026-08-04T17:00:00+05:30  2026-08-04T18:00:00+05:30  OPEN
SLOT-JAI-067  DOCK-JAI-D5  2026-08-04T18:00:00+05:30  2026-08-04T19:00:00+05:30  BLOCKED      Refrigeration power maintenance
SLOT-JAI-068  DOCK-JAI-D5  2026-08-04T19:00:00+05:30  2026-08-04T20:00:00+05:30  BLOCKED      Refrigeration power maintenance
SLOT-JAI-069  DOCK-JAI-D5  2026-08-04T20:00:00+05:30  2026-08-04T21:00:00+05:30  BLOCKED      Refrigeration power maintenance
SLOT-JAI-070  DOCK-JAI-D5  2026-08-04T21:00:00+05:30  2026-08-04T22:00:00+05:30  BLOCKED      Refrigeration power maintenance
```

```sql
-- (c) drivers with 2+ active shipments, with vehicle and facility
SELECT s.driver_id, s.shipment_id, s.vehicle_id, s.destination_facility_id, s.current_status FROM shipments s WHERE s.current_status NOT IN ('CANCELLED','DELIVERED','COMPLETED') AND s.driver_id IN (SELECT driver_id FROM shipments WHERE current_status NOT IN ('CANCELLED','DELIVERED','COMPLETED') GROUP BY driver_id HAVING count(*)>1) ORDER BY s.driver_id, s.shipment_id;
```
```
driver_id  shipment_id  vehicle_id  destination_facility_id  current_status
---------  -----------  ----------  -----------------------  --------------
DRV003     SHP1003      VEH003      FAC-JAI-01               WAITING
DRV003     SHP1018      VEH003      FAC-JAI-01               ASSIGNED
DRV004     SHP1004      VEH004      FAC-JAI-01               WAITING
DRV004     SHP1020      VEH004      FAC-JAI-01               ASSIGNED
DRV006     SHP1006      VEH015      FAC-JAI-01               IN_TRANSIT
DRV006     SHP1021      VEH015      FAC-GGN-01               ASSIGNED
DRV007     SHP1007      VEH008      FAC-JAI-01               IN_TRANSIT
DRV007     SHP1016      VEH007      FAC-JAI-01               IN_TRANSIT
```

```sql
-- (d) indexes on shipments (driver/vehicle uniqueness)
SELECT name, sql FROM sqlite_master WHERE type='index' AND tbl_name='shipments';
```
```
name                             sql
-------------------------------  --------------------------------------------------------------------------------------------------
sqlite_autoindex_shipments_1
sqlite_autoindex_shipments_2
ix_shipments_destination_status  CREATE INDEX ix_shipments_destination_status
ON shipments(destination_facility_id, current_status)
```

### Issue 7 (MEDIUM, F + U)

Pending confirmations: `appointments` has no expiry/TTL column. APT1013A (booked 09:32) and APT1014A (09:52) both target 11:00-12:00 slots. OM002 for APT1013A is still QUEUED. ETA008 (SHP1013 "late by one hour", LOW) is an inference and its clarifying question is unanswered. The snapshot time is unknown: the latest timestamp in the DB is 16:30 (APT1015A/SHP1015; OM004 sent 16:25, see [12]), while the Jaipur morning chat rows stop at 10:12. Age is 43 and 23 min if the snapshot is 10:15 (an assumption used by the [08] query) or 418 and 398 min if it is 16:30.

**Query and result [08]** (`evidence/01-data-audit/08-pending-confirmation-no-expiry.sql`)

```sql
-- schema has no expires_at column on appointments
SELECT name FROM pragma_table_info('appointments') WHERE name LIKE '%expir%' OR name LIKE '%ttl%' OR name LIKE '%deadline%';
```
```
(0 rows)
```

```sql
-- age at snapshot 2026-08-04T10:30:00+05:30 (assumed snapshot time = last timestamp in data ~10:15; see query 2)
SELECT MAX(ts) latest_ts_in_data FROM (SELECT MAX(updated_at) ts FROM appointments WHERE updated_at<'2026-08-04T12' UNION SELECT MAX(message_ts) FROM chat_messages WHERE message_ts<'2026-08-04T12' UNION SELECT MAX(created_at) FROM eta_updates WHERE created_at<'2026-08-04T12');
```
```
latest_ts_in_data
-------------------------
2026-08-04T10:12:05+05:30
```

```sql
SELECT appointment_id, shipment_id, slot_id, booking_source, booked_at, confirmed_at, warehouse_confirmation_ref,
 CAST(ROUND((julianday('2026-08-04T10:15:00+05:30')-julianday(booked_at))*1440) AS INT) age_min_at_1015,
 CAST(ROUND((julianday('2026-08-04T10:15:00+05:30')-julianday(s.slot_start_ts))*1440) AS INT) min_since_slot_start
FROM appointments JOIN appointment_slots s USING(slot_id) WHERE appointment_status='PENDING_CONFIRMATION';
```
```
appointment_id  shipment_id  slot_id       booking_source  booked_at                  confirmed_at  warehouse_confirmation_ref  age_min_at_1015  min_since_slot_start
--------------  -----------  ------------  --------------  -------------------------  ------------  --------------------------  ---------------  --------------------
APT1013A        SHP1013      SLOT-JAI-018  DRIVER_CHAT     2026-08-04T09:32:00+05:30                                            43               -45
APT1014A        SHP1014      SLOT-JAI-004  DRIVER_CHAT     2026-08-04T09:52:00+05:30                                            23               -45
```

```sql
-- pending slot start/end and ETA (APT1013A, APT1014A)
SELECT ap.appointment_id, s.slot_start_ts, s.slot_end_ts, v.effective_eta_ts, s.slot_status, s.dock_id FROM appointments ap JOIN appointment_slots s USING(slot_id) JOIN v_latest_eta v USING(shipment_id) WHERE ap.appointment_status='PENDING_CONFIRMATION';
```
```
appointment_id  slot_start_ts              slot_end_ts                effective_eta_ts           slot_status  dock_id
--------------  -------------------------  -------------------------  -------------------------  -----------  -----------
APT1013A        2026-08-04T11:00:00+05:30  2026-08-04T12:00:00+05:30  2026-08-04T11:00:00+05:30  OPEN         DOCK-JAI-D2
APT1014A        2026-08-04T11:00:00+05:30  2026-08-04T12:00:00+05:30  2026-08-04T11:25:00+05:30  OPEN         DOCK-JAI-D1
```

```sql
-- other times of day: operational_messages for pending
SELECT operational_message_id, appointment_id, channel, sent_at, delivery_status, subject FROM operational_messages;
```
```
operational_message_id  appointment_id  channel  sent_at                    delivery_status  subject
----------------------  --------------  -------  -------------------------  ---------------  -------------------------------------
OM001                   APT1014A        EMAIL    2026-08-04T09:52:00+05:30  SENT             Urgent slot request for SHP1014
OM002                   APT1013A        EMAIL    2026-08-04T09:32:00+05:30  QUEUED           Slot confirmation request for SHP1013
OM003                   APT1005         EMAIL    2026-08-04T09:21:00+05:30  DELIVERED        Dock D3 unavailable for waiting truck
OM004                   APT1015A        EMAIL    2026-08-04T16:25:00+05:30  FAILED           Reefer slot exception for SHP1015
OM005                   APT1019         SMS      2026-08-04T10:11:00+05:30  DELIVERED
```

### Issue 8 (MEDIUM, F)

ETA provenance: SHP1002, 1009, 1010, 1011 have `latest_eta_ts` moved 3-5 min with no `eta_updates` row, and `v_latest_eta` labels them ORIGINAL_PLAN with confidence defaulted to HIGH. ETA012 (SHP1017) collapses a 12:30-13:00 range to 12:45. SHP1019 is cancelled but keeps an effective ETA of 16:00. No chat ETA disagrees with `v_latest_eta`.

**Query and result [07]** (`evidence/01-data-audit/07-stale-eta-vs-chat.sql`)

```sql
-- (a) latest chat extracted ETA vs v_latest_eta effective ETA, per shipment
WITH c AS (SELECT t.shipment_id, m.chat_message_id, m.message_ts, m.extracted_eta_ts, m.is_duplicate,
  ROW_NUMBER() OVER (PARTITION BY t.shipment_id ORDER BY m.message_ts DESC) rn
  FROM chat_messages m JOIN chat_threads t USING(thread_id) WHERE m.extracted_eta_ts IS NOT NULL AND m.is_duplicate=0)
SELECT c.shipment_id, c.chat_message_id, c.message_ts, c.extracted_eta_ts chat_eta, v.effective_eta_ts, v.eta_source, v.eta_updated_at,
 CAST(ROUND((julianday(c.extracted_eta_ts)-julianday(v.effective_eta_ts))*1440) AS INT) diff_min
FROM c JOIN v_latest_eta v USING(shipment_id) WHERE rn=1 AND c.extracted_eta_ts<>v.effective_eta_ts;
```
```
(0 rows)
```

```sql
-- (b) chat message AFTER the latest eta_update with no ETA extracted (ETA unknown/ambiguous) 
SELECT t.shipment_id, m.chat_message_id, m.message_ts, m.parsed_intent, m.requires_human_review, v.effective_eta_ts, v.eta_updated_at, v.eta_confidence
FROM chat_messages m JOIN chat_threads t USING(thread_id) JOIN v_latest_eta v ON v.shipment_id=t.shipment_id
WHERE m.sender_type='DRIVER' AND m.extracted_eta_ts IS NULL AND (v.eta_updated_at IS NULL OR m.message_ts>v.eta_updated_at) ORDER BY 1,3;
```
```
shipment_id  chat_message_id  message_ts                 parsed_intent  requires_human_review  effective_eta_ts           eta_updated_at             eta_confidence
-----------  ---------------  -------------------------  -------------  ---------------------  -------------------------  -------------------------  --------------
SHP1003      MSG012           2026-08-04T08:22:00+05:30  EARLY_ARRIVAL  0                      2026-08-04T08:20:00+05:30  2026-08-04T07:55:00+05:30  HIGH
SHP1004      MSG014           2026-08-04T09:27:00+05:30  CHECK_STATUS   0                      2026-08-04T09:20:00+05:30  2026-08-04T08:30:00+05:30  HIGH
SHP1019      MSG019           2026-08-04T10:12:00+05:30  CHECK_STATUS   0                      2026-08-04T16:00:00+05:30                             HIGH
```

```sql
-- (c) shipments.latest_eta_ts differs from v_latest_eta effective ETA / eta_updates missing although latest_eta_ts moved
SELECT s.shipment_id, s.original_eta_ts, s.latest_eta_ts, v.effective_eta_ts, v.eta_source FROM shipments s JOIN v_latest_eta v USING(shipment_id)
WHERE s.latest_eta_ts IS NOT s.original_eta_ts AND v.eta_source='ORIGINAL_PLAN';
```
```
shipment_id  original_eta_ts            latest_eta_ts              effective_eta_ts           eta_source
-----------  -------------------------  -------------------------  -------------------------  -------------
SHP1002      2026-08-04T07:55:00+05:30  2026-08-04T07:58:00+05:30  2026-08-04T07:58:00+05:30  ORIGINAL_PLAN
SHP1009      2026-08-04T10:45:00+05:30  2026-08-04T10:50:00+05:30  2026-08-04T10:50:00+05:30  ORIGINAL_PLAN
SHP1010      2026-08-04T10:50:00+05:30  2026-08-04T10:55:00+05:30  2026-08-04T10:55:00+05:30  ORIGINAL_PLAN
SHP1011      2026-08-04T10:40:00+05:30  2026-08-04T10:45:00+05:30  2026-08-04T10:45:00+05:30  ORIGINAL_PLAN
```

```sql
-- (d) SHP1006 has two eta_updates; shipments.latest_eta_ts matches newest?
SELECT eta_update_id, declared_eta_ts, confidence_code, created_at FROM eta_updates WHERE shipment_id='SHP1006' ORDER BY created_at;
```
```
eta_update_id  declared_eta_ts            confidence_code  created_at
-------------  -------------------------  ---------------  -------------------------
ETA005         2026-08-04T10:50:00+05:30  MEDIUM           2026-08-04T08:50:00+05:30
ETA006         2026-08-04T11:20:00+05:30  HIGH             2026-08-04T09:35:00+05:30
```

```sql
-- (e) ETA/slot data with checkin evidence: gate_in without eta_update (ETA stale vs gate event)
SELECT c.shipment_id, c.gate_in_ts, v.effective_eta_ts, v.eta_source FROM facility_checkins c JOIN v_latest_eta v USING(shipment_id) WHERE c.gate_in_ts<>v.effective_eta_ts;
```
```
shipment_id  gate_in_ts                 effective_eta_ts           eta_source
-----------  -------------------------  -------------------------  ---------------
SHP1004      2026-08-04T09:25:00+05:30  2026-08-04T09:20:00+05:30  DRIVER_DECLARED
```

```sql
-- (f) SHP1017 range ETA collapsed to a point (note says 12:30-13:00)
SELECT eta_update_id, declared_eta_ts, confidence_code, note FROM eta_updates WHERE shipment_id='SHP1017';
```
```
eta_update_id  declared_eta_ts            confidence_code  note
-------------  -------------------------  ---------------  -----------------------------------------------
ETA012         2026-08-04T12:45:00+05:30  LOW              Driver expects arrival between 12:30 and 13:00.
```

### Issue 9 (MEDIUM, F)

Duplicates: MSG015 (is_duplicate=1) and EXC009 (DUPLICATE) share `dedupe_key` DRV006-SHP1006-20260804-0934 with EXC001. External ids differ (wa-9001 vs wa-9009) and THR009 is a second thread for the same driver and shipment. No unique index on `dedupe_key` or `external_message_id`, so only the flags prevent double counting.

**Query and result [06]** (`evidence/01-data-audit/06-duplicate-chat-and-exceptions.sql`)

```sql
-- (a) chat messages flagged duplicate, and same-text driver messages across threads
SELECT chat_message_id, thread_id, sender_reference, message_ts, external_message_id, is_duplicate FROM chat_messages WHERE is_duplicate=1;
```
```
chat_message_id  thread_id  sender_reference  message_ts                 external_message_id  is_duplicate
---------------  ---------  ----------------  -------------------------  -------------------  ------------
MSG015           THR009     DRV006            2026-08-04T09:35:02+05:30  wa-9009              1
```

```sql
SELECT a.chat_message_id, b.chat_message_id, a.thread_id, b.thread_id, a.external_message_id, b.external_message_id, a.is_duplicate, b.is_duplicate
FROM chat_messages a JOIN chat_messages b ON a.chat_message_id<b.chat_message_id AND a.sender_reference=b.sender_reference AND a.message_text=b.message_text;
```
```
chat_message_id  chat_message_id  thread_id  thread_id  external_message_id  external_message_id  is_duplicate  is_duplicate
---------------  ---------------  ---------  ---------  -------------------  -------------------  ------------  ------------
MSG001           MSG015           THR001     THR009     wa-9001              wa-9009              0             1
```

```sql
-- (b) duplicate chat rows that are NOT flagged (same driver, same text, any thread)
SELECT chat_message_id FROM chat_messages a WHERE is_duplicate=0 AND EXISTS (SELECT 1 FROM chat_messages b WHERE b.chat_message_id<>a.chat_message_id AND b.sender_reference=a.sender_reference AND b.message_text=a.message_text AND b.message_ts>a.message_ts);
```
```
chat_message_id
---------------
MSG001
```

```sql
-- (c) driver_exceptions: dedupe_key not UNIQUE; near-duplicate keys (same driver-shipment-day-hour/min prefix)
SELECT exception_id, shipment_id, thread_id, exception_status, severity_code, dedupe_key FROM driver_exceptions WHERE shipment_id='SHP1006' OR dedupe_key LIKE 'DRV006%';
```
```
exception_id  shipment_id  thread_id  exception_status   severity_code  dedupe_key
------------  -----------  ---------  -----------------  -------------  ----------------------------
EXC001        SHP1006      THR001     NEEDS_INFORMATION  HIGH           DRV006-SHP1006-20260804-0934
EXC009        SHP1006      THR009     DUPLICATE          LOW            DRV006-SHP1006-20260804-0934
```

```sql
SELECT dedupe_key, COUNT(*) FROM driver_exceptions GROUP BY 1 HAVING COUNT(*)>1;
```
```
dedupe_key                    COUNT(*)
----------------------------  --------
DRV006-SHP1006-20260804-0934  2
```

```sql
-- (d) duplicate's key differs from its original (replay not caught by exact-key match)
SELECT x.exception_id dup, y.exception_id orig, x.dedupe_key, y.dedupe_key, x.dedupe_key=y.dedupe_key exact_match
FROM driver_exceptions x JOIN driver_exceptions y ON y.shipment_id=x.shipment_id AND y.exception_id<>x.exception_id AND y.exception_status<>'DUPLICATE' WHERE x.exception_status='DUPLICATE';
```
```
dup     orig    dedupe_key                    dedupe_key                    exact_match
------  ------  ----------------------------  ----------------------------  -----------
EXC009  EXC001  DRV006-SHP1006-20260804-0934  DRV006-SHP1006-20260804-0934  1
```

```sql
-- (e) separate threads for same driver+shipment
SELECT driver_id, shipment_id, COUNT(*) n_threads, GROUP_CONCAT(thread_id) FROM chat_threads WHERE shipment_id IS NOT NULL GROUP BY 1,2 HAVING n_threads>1;
```
```
driver_id  shipment_id  n_threads  GROUP_CONCAT(thread_id)
---------  -----------  ---------  -----------------------
DRV006     SHP1006      2          THR001,THR009
```

```sql
-- (f) open exceptions counted by shipment (a dup still inflates SHP1006 open count)
SELECT shipment_id, COUNT(*) FROM driver_exceptions WHERE exception_status NOT IN ('DUPLICATE','CANCELLED','RESOLVED') GROUP BY 1 HAVING COUNT(*)>1;
```
```
(0 rows)
```

### Issue 10 (LOW-MED, F + A)

RULE005 (21:00): SLOT-JAI-014, 028, 042, 056 (D1-D4) start exactly at 21:00 and are OPEN (boundary case, A). SLOT-JAI-079 (D6) runs 20:00-21:30, so unload could start before the cutoff and finish after it. No active appointment is at or after 21:00.

**Query and result [10]** (`evidence/01-data-audit/10-slots-outside-hours-rule005.sql`)

```sql
-- (a) slots outside facility open/close
SELECT s.slot_id, s.facility_id, s.dock_id, s.slot_start_ts, s.slot_end_ts, s.slot_status, f.open_time, f.close_time
FROM appointment_slots s JOIN facilities f USING(facility_id)
WHERE substr(s.slot_start_ts,12,5)<f.open_time OR substr(s.slot_end_ts,12,5)>f.close_time ORDER BY 1;
```
```
(0 rows)
```

```sql
-- (b) slots starting at/after RULE005 21:00 (JAI only), by status
SELECT slot_status, COUNT(*) n, MIN(slot_id), MAX(slot_id) FROM appointment_slots WHERE facility_id='FAC-JAI-01' AND substr(slot_start_ts,12,5)>='21:00' GROUP BY 1;
```
```
slot_status  n  MIN(slot_id)  MAX(slot_id)
-----------  -  ------------  ------------
BLOCKED      1  SLOT-JAI-070  SLOT-JAI-070
OPEN         4  SLOT-JAI-014  SLOT-JAI-056
```

```sql
SELECT slot_id, dock_id, slot_start_ts, slot_end_ts, slot_status FROM appointment_slots WHERE facility_id='FAC-JAI-01' AND substr(slot_start_ts,12,5)>='21:00' ORDER BY dock_id, slot_start_ts;
```
```
slot_id       dock_id      slot_start_ts              slot_end_ts                slot_status
------------  -----------  -------------------------  -------------------------  -----------
SLOT-JAI-014  DOCK-JAI-D1  2026-08-04T21:00:00+05:30  2026-08-04T22:00:00+05:30  OPEN
SLOT-JAI-028  DOCK-JAI-D2  2026-08-04T21:00:00+05:30  2026-08-04T22:00:00+05:30  OPEN
SLOT-JAI-042  DOCK-JAI-D3  2026-08-04T21:00:00+05:30  2026-08-04T22:00:00+05:30  OPEN
SLOT-JAI-056  DOCK-JAI-D4  2026-08-04T21:00:00+05:30  2026-08-04T22:00:00+05:30  OPEN
SLOT-JAI-070  DOCK-JAI-D5  2026-08-04T21:00:00+05:30  2026-08-04T22:00:00+05:30  BLOCKED
```

```sql
-- (c) active appts whose slot starts >=21:00 or whose unload would start after 21:00 (ETA-based)
SELECT ap.appointment_id, ap.shipment_id, s.slot_start_ts, v.effective_eta_ts FROM appointments ap JOIN appointment_slots s USING(slot_id) JOIN v_latest_eta v USING(shipment_id)
WHERE ap.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS') AND s.facility_id='FAC-JAI-01' AND (substr(s.slot_start_ts,12,5)>='21:00' OR substr(v.effective_eta_ts,12,5)>='21:00');
```
```
(0 rows)
```

```sql
-- (d) slot window crosses 21:00 (start before, end after) - unload could start after cutoff
SELECT slot_id, dock_id, slot_start_ts, slot_end_ts, slot_status FROM appointment_slots WHERE facility_id='FAC-JAI-01' AND substr(slot_start_ts,12,5)<'21:00' AND substr(slot_end_ts,12,5)>'21:00';
```
```
slot_id       dock_id      slot_start_ts              slot_end_ts                slot_status
------------  -----------  -------------------------  -------------------------  -----------
SLOT-JAI-079  DOCK-JAI-D6  2026-08-04T20:00:00+05:30  2026-08-04T21:30:00+05:30  OPEN
```

```sql
-- (e) timestamp format check: any ts without +05:30
SELECT 'slots' t, COUNT(*) FROM appointment_slots WHERE slot_start_ts NOT LIKE '%+05:30' OR slot_end_ts NOT LIKE '%+05:30'
UNION ALL SELECT 'eta',COUNT(*) FROM eta_updates WHERE declared_eta_ts NOT LIKE '%+05:30'
UNION ALL SELECT 'chat',COUNT(*) FROM chat_messages WHERE message_ts NOT LIKE '%+05:30' OR extracted_eta_ts NOT LIKE '%+05:30';
```
```
t      COUNT(*)
-----  --------
slots  0
eta    0
chat   0
```

```sql
-- (f) GGN slots: unbookable window 07:00-09:00 and 18:00-21:00 never created (info)
SELECT facility_id, MIN(substr(slot_start_ts,12,5)), MAX(substr(slot_end_ts,12,5)), COUNT(*) FROM appointment_slots GROUP BY 1;
```
```
facility_id  MIN(substr(slot_start_ts,12,5))  MAX(substr(slot_end_ts,12,5))  COUNT(*)
-----------  -------------------------------  -----------------------------  --------
FAC-GGN-01   09:00                            18:00                          27
FAC-JAI-01   08:00                            22:00                          79
```

## Bad data named in the class guidance: pending requests APT1013A and APT1014A, and shared slots

Query script: `scripts/audit_bad_data.py` (pre-written SQL, read-only). Real output now:

```
## Q1 slots with >1 ACTIVE appointment (is_current=1, CONFIRMED/PENDING/IN_PROGRESS)  -> 0 row(s)

## Q1b slots with >1 appointment of ANY non-cancelled status, ignoring is_current  -> 0 row(s)

## Q2 PENDING_CONFIRMATION rows  -> 2 row(s)
   ('APT1013A', 'SHP1013', 'SLOT-JAI-018', 1, '2026-08-04T09:32', None, '2026-08-04T11:00', 'DOCK-JAI-D2')
   ('APT1014A', 'SHP1014', 'SLOT-JAI-004', 1, '2026-08-04T09:52', None, '2026-08-04T11:00', 'DOCK-JAI-D1')

## Q3 active appointments on a dock with a blocking event overlapping the slot  -> 2 row(s)
   ('APT1004', 'SHP1004', 'CONFIRMED', 'DOCK-JAI-D2', '2026-08-04T09:00', '2026-08-04T10:00', 'DEVT003', 'CAPACITY_REDUCTION', '2026-08-04T08:00', '2026-08-04T09:20')
   ('APT1005', 'SHP1005', 'CONFIRMED', 'DOCK-JAI-D3', '2026-08-04T09:00', '2026-08-04T10:00', 'DEVT001', 'BREAKDOWN', '2026-08-04T09:15', '2026-08-04T13:00')

## Q4 two active appointments on OVERLAPPING slots of the same dock  -> 0 row(s)

## Q5 shipments with >1 current active appointment  -> 0 row(s)

## Q6 dock events  -> 3 row(s)
   ('DEVT001', 'DOCK-JAI-D3', 'BREAKDOWN', '2026-08-04T09:15', '2026-08-04T13:00', 'Hydraulic dock leveller failure')
   ('DEVT002', 'DOCK-JAI-D5', 'MAINTENANCE', '2026-08-04T18:00', '2026-08-04T22:00', 'Planned refrigeration power maintenance')
   ('DEVT003', 'DOCK-JAI-D2', 'CAPACITY_REDUCTION', '2026-08-04T08:00', '2026-08-04T09:20', 'Unload overrun from prior shift reduced turnover speed')

## Q7 appointment_slots columns  -> 1 row(s)
   ('slot_id,facility_id,dock_id,slot_start_ts,slot_end_ts,slot_status,block_reason,created_at',)

## Q8 appointments whose slot belongs to a different facility than the shipment's destination  -> 0 row(s)

## Q9 active appointments for shipments that are CANCELLED/COMPLETED  -> 0 row(s)
```

## Checked and clean (0 rows)

Overlapping slots on one dock; NO_SHOW/CANCELLED rows still marked current; appointments on BLOCKED slots; slots outside facility hours; timestamps without +05:30; dock-type mismatch; two shipments sharing one confirmed slot (the supplied unique index makes it impossible in this snapshot).

## What this changed in the build

- Feasibility reads `dock_status_events`, not only `slot_status` (issues 1, 2).
- Arrival plus gate-to-dock plus unload is compared with slot end, not the ETA alone (3, 4).
- Pending requests get an expiry and a hold table with an idempotency key (7, 9).
- Escalation never depends on the failed email path (2).
- An unclear shipment is asked about, never guessed (6).
- Full list with reasons: `docs/decision-register.md`.

