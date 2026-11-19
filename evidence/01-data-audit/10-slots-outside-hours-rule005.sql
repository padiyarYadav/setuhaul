-- (a) slots outside facility open/close
SELECT s.slot_id, s.facility_id, s.dock_id, s.slot_start_ts, s.slot_end_ts, s.slot_status, f.open_time, f.close_time
FROM appointment_slots s JOIN facilities f USING(facility_id)
WHERE substr(s.slot_start_ts,12,5)<f.open_time OR substr(s.slot_end_ts,12,5)>f.close_time ORDER BY 1;
-- (b) slots starting at/after RULE005 21:00 (JAI only), by status
SELECT slot_status, COUNT(*) n, MIN(slot_id), MAX(slot_id) FROM appointment_slots WHERE facility_id='FAC-JAI-01' AND substr(slot_start_ts,12,5)>='21:00' GROUP BY 1;
SELECT slot_id, dock_id, slot_start_ts, slot_end_ts, slot_status FROM appointment_slots WHERE facility_id='FAC-JAI-01' AND substr(slot_start_ts,12,5)>='21:00' ORDER BY dock_id, slot_start_ts;
-- (c) active appts whose slot starts >=21:00 or whose unload would start after 21:00 (ETA-based)
SELECT ap.appointment_id, ap.shipment_id, s.slot_start_ts, v.effective_eta_ts FROM appointments ap JOIN appointment_slots s USING(slot_id) JOIN v_latest_eta v USING(shipment_id)
WHERE ap.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS') AND s.facility_id='FAC-JAI-01' AND (substr(s.slot_start_ts,12,5)>='21:00' OR substr(v.effective_eta_ts,12,5)>='21:00');
-- (d) slot window crosses 21:00 (start before, end after) - unload could start after cutoff
SELECT slot_id, dock_id, slot_start_ts, slot_end_ts, slot_status FROM appointment_slots WHERE facility_id='FAC-JAI-01' AND substr(slot_start_ts,12,5)<'21:00' AND substr(slot_end_ts,12,5)>'21:00';
-- (e) timestamp format check: any ts without +05:30
SELECT 'slots' t, COUNT(*) FROM appointment_slots WHERE slot_start_ts NOT LIKE '%+05:30' OR slot_end_ts NOT LIKE '%+05:30'
UNION ALL SELECT 'eta',COUNT(*) FROM eta_updates WHERE declared_eta_ts NOT LIKE '%+05:30'
UNION ALL SELECT 'chat',COUNT(*) FROM chat_messages WHERE message_ts NOT LIKE '%+05:30' OR extracted_eta_ts NOT LIKE '%+05:30';
-- (f) GGN slots: unbookable window 07:00-09:00 and 18:00-21:00 never created (info)
SELECT facility_id, MIN(substr(slot_start_ts,12,5)), MAX(substr(slot_end_ts,12,5)), COUNT(*) FROM appointment_slots GROUP BY 1;
