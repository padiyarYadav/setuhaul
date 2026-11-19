-- (a) active appointments on BLOCKED/CLOSED slots
SELECT ap.appointment_id, ap.shipment_id, ap.appointment_status, s.slot_id, s.dock_id, s.slot_start_ts, s.slot_end_ts, s.slot_status, s.block_reason
FROM appointments ap JOIN appointment_slots s USING(slot_id)
WHERE ap.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS') AND s.slot_status<>'OPEN';
-- (b) active appointments overlapping a dock_status_event (slot still OPEN or not)
SELECT ap.appointment_id, ap.shipment_id, ap.appointment_status, s.slot_id, s.slot_status, s.slot_start_ts, s.slot_end_ts, e.dock_event_id, e.event_type, e.event_start_ts, e.event_end_ts
FROM appointments ap JOIN appointment_slots s USING(slot_id)
JOIN dock_status_events e ON e.dock_id=s.dock_id AND e.event_type<>'REOPENED'
 AND s.slot_start_ts<COALESCE(e.event_end_ts,'9999') AND e.event_start_ts<s.slot_end_ts
WHERE ap.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS');
-- (c) OPEN slots that overlap a dock event (bookable by the unique indexes)
SELECT e.dock_event_id, e.event_type, s.slot_id, s.slot_status, s.slot_start_ts, s.slot_end_ts
FROM dock_status_events e JOIN appointment_slots s ON s.dock_id=e.dock_id
 AND s.slot_start_ts<COALESCE(e.event_end_ts,'9999') AND e.event_start_ts<s.slot_end_ts
WHERE s.slot_status='OPEN' ORDER BY 1,3;
-- (d) actual_dock_id on a checkin vs dock event
SELECT c.checkin_id,c.shipment_id,c.actual_dock_id,c.queue_state,c.notes FROM facility_checkins c WHERE c.notes LIKE '%dock D3%';
