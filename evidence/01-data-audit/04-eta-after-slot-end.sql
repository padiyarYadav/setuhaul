-- effective ETA (v_latest_eta) later than slot end / later than slot start+grace for the current active appointment
SELECT ap.appointment_id, ap.shipment_id, ap.appointment_status, s.slot_id, s.dock_id, s.slot_start_ts, s.slot_end_ts, v.effective_eta_ts, v.eta_source, v.eta_confidence,
 CAST(ROUND((julianday(v.effective_eta_ts)-julianday(s.slot_end_ts))*1440) AS INT) AS min_after_slot_end,
 CAST(ROUND((julianday(s.slot_end_ts)-julianday(s.slot_start_ts))*1440) AS INT) AS slot_len_min, sh.expected_unload_min
FROM appointments ap JOIN appointment_slots s USING(slot_id) JOIN v_latest_eta v USING(shipment_id) JOIN shipments sh USING(shipment_id)
WHERE ap.is_current=1 AND ap.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')
 AND v.effective_eta_ts>s.slot_end_ts ORDER BY ap.appointment_id;
-- unload minutes vs slot length (all current active)
SELECT ap.appointment_id, sh.shipment_id, sh.expected_unload_min, CAST(ROUND((julianday(s.slot_end_ts)-julianday(s.slot_start_ts))*1440) AS INT) slot_len_min
FROM appointments ap JOIN shipments sh USING(shipment_id) JOIN appointment_slots s USING(slot_id)
WHERE ap.is_current=1 AND ap.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')
 AND sh.expected_unload_min>(julianday(s.slot_end_ts)-julianday(s.slot_start_ts))*1440;
