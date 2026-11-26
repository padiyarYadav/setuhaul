"""Class guidance item 6, step 1: FIND the bad data before fixing anything. Read-only SQL on a copy of the seed (never the supplied file):
   shipments sharing one slot, pending requests, appointments on a dock with a breakdown, overlapping appointments. Pre-written SQL only.
   python scripts/audit_bad_data.py path/to/copy_of_seed.db"""
import sqlite3, sys
import argparse
ap = argparse.ArgumentParser(); ap.add_argument("db"); a = ap.parse_args()
c = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
Q = {
"Q1 slots with >1 ACTIVE appointment (is_current=1, CONFIRMED/PENDING/IN_PROGRESS)":
 "select slot_id, count(*) n, group_concat(appointment_id||':'||shipment_id||':'||appointment_status) from appointments where is_current=1 and appointment_status in ('CONFIRMED','PENDING_CONFIRMATION','IN_PROGRESS') group by slot_id having n>1",
"Q1b slots with >1 appointment of ANY non-cancelled status, ignoring is_current":
 "select slot_id, count(*) n, group_concat(appointment_id||':'||shipment_id||':'||appointment_status||':cur='||is_current) from appointments where appointment_status<>'CANCELLED' group by slot_id having n>1",
"Q2 PENDING_CONFIRMATION rows":
 "select a.appointment_id, a.shipment_id, a.slot_id, a.is_current, substr(a.booked_at,1,16), a.replaced_appointment_id, substr(s.slot_start_ts,1,16), s.dock_id from appointments a join appointment_slots s on s.slot_id=a.slot_id where a.appointment_status='PENDING_CONFIRMATION'",
"Q3 active appointments on a dock with a blocking event overlapping the slot":
 "select a.appointment_id, a.shipment_id, a.appointment_status, s.dock_id, substr(s.slot_start_ts,1,16), substr(s.slot_end_ts,1,16), e.dock_event_id, e.event_type, substr(e.event_start_ts,1,16), substr(coalesce(e.event_end_ts,'open'),1,16) from appointments a join appointment_slots s on s.slot_id=a.slot_id join dock_status_events e on e.dock_id=s.dock_id where a.appointment_status in ('CONFIRMED','PENDING_CONFIRMATION') and a.is_current=1 and e.event_type<>'REOPENED' and e.event_start_ts<s.slot_end_ts and (e.event_end_ts is null or e.event_end_ts>s.slot_start_ts)",
"Q4 two active appointments on OVERLAPPING slots of the same dock":
 "select a1.appointment_id, a1.shipment_id, substr(s1.slot_start_ts,1,16), substr(s1.slot_end_ts,1,16), a2.appointment_id, a2.shipment_id, substr(s2.slot_start_ts,1,16), substr(s2.slot_end_ts,1,16), s1.dock_id from appointments a1 join appointment_slots s1 on s1.slot_id=a1.slot_id join appointments a2 on a2.appointment_id>a1.appointment_id join appointment_slots s2 on s2.slot_id=a2.slot_id and s2.dock_id=s1.dock_id and s2.slot_start_ts<s1.slot_end_ts and s2.slot_end_ts>s1.slot_start_ts where a1.is_current=1 and a2.is_current=1 and a1.appointment_status in ('CONFIRMED','PENDING_CONFIRMATION','IN_PROGRESS') and a2.appointment_status in ('CONFIRMED','PENDING_CONFIRMATION','IN_PROGRESS')",
"Q5 shipments with >1 current active appointment":
 "select shipment_id, count(*) from appointments where is_current=1 and appointment_status in ('CONFIRMED','PENDING_CONFIRMATION','IN_PROGRESS') group by shipment_id having count(*)>1",
"Q6 dock events":
 "select dock_event_id, dock_id, event_type, substr(event_start_ts,1,16), substr(coalesce(event_end_ts,'open'),1,16), reason from dock_status_events",
"Q7 appointment_slots columns": "select group_concat(name) from pragma_table_info('appointment_slots')",
"Q8 appointments whose slot belongs to a different facility than the shipment's destination":
 "select a.appointment_id, a.shipment_id, d.facility_id, x.destination_facility_id from appointments a join appointment_slots s on s.slot_id=a.slot_id join docks d on d.dock_id=s.dock_id join shipments x on x.shipment_id=a.shipment_id where a.appointment_status in ('CONFIRMED','PENDING_CONFIRMATION') and d.facility_id<>x.destination_facility_id",
"Q9 active appointments for shipments that are CANCELLED/COMPLETED":
 "select a.appointment_id, a.shipment_id, x.current_status, a.appointment_status from appointments a join shipments x on x.shipment_id=a.shipment_id where a.appointment_status in ('CONFIRMED','PENDING_CONFIRMATION') and x.current_status in ('CANCELLED','COMPLETED')",
}
for k, q in Q.items():
    rows = c.execute(q).fetchall()
    print(f"\n## {k}  -> {len(rows)} row(s)")
    for r in rows: print("  ", r)
