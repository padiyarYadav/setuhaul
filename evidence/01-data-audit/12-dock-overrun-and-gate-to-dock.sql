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
-- (b) observed gate->dock, dock->unload, unload duration vs expected (only rows with data)
SELECT c.checkin_id, c.shipment_id, CAST(ROUND((julianday(dock_in_ts)-julianday(gate_in_ts))*1440) AS INT) gate_to_dock_min,
 CAST(ROUND((julianday(unload_start_ts)-julianday(dock_in_ts))*1440) AS INT) dock_to_unload_min,
 CAST(ROUND((julianday(unload_end_ts)-julianday(unload_start_ts))*1440) AS INT) actual_unload_min, sh.expected_unload_min
FROM facility_checkins c JOIN shipments sh USING(shipment_id);
-- (c) latest timestamp present per table (snapshot time is not recorded anywhere)
SELECT 'appointments' t, MAX(updated_at) FROM appointments UNION ALL SELECT 'shipments', MAX(updated_at) FROM shipments UNION ALL SELECT 'chat', MAX(message_ts) FROM chat_messages
UNION ALL SELECT 'eta', MAX(created_at) FROM eta_updates UNION ALL SELECT 'opmsg', MAX(sent_at) FROM operational_messages;
