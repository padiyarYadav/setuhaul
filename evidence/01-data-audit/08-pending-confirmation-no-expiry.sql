-- schema has no expires_at column on appointments
SELECT name FROM pragma_table_info('appointments') WHERE name LIKE '%expir%' OR name LIKE '%ttl%' OR name LIKE '%deadline%';
-- age at snapshot 2026-08-04T10:30:00+05:30 (assumed snapshot time = last timestamp in data ~10:15; see query 2)
SELECT MAX(ts) latest_ts_in_data FROM (SELECT MAX(updated_at) ts FROM appointments WHERE updated_at<'2026-08-04T12' UNION SELECT MAX(message_ts) FROM chat_messages WHERE message_ts<'2026-08-04T12' UNION SELECT MAX(created_at) FROM eta_updates WHERE created_at<'2026-08-04T12');
SELECT appointment_id, shipment_id, slot_id, booking_source, booked_at, confirmed_at, warehouse_confirmation_ref,
 CAST(ROUND((julianday('2026-08-04T10:15:00+05:30')-julianday(booked_at))*1440) AS INT) age_min_at_1015,
 CAST(ROUND((julianday('2026-08-04T10:15:00+05:30')-julianday(s.slot_start_ts))*1440) AS INT) min_since_slot_start
FROM appointments JOIN appointment_slots s USING(slot_id) WHERE appointment_status='PENDING_CONFIRMATION';
-- pending slot start/end and ETA (APT1013A, APT1014A)
SELECT ap.appointment_id, s.slot_start_ts, s.slot_end_ts, v.effective_eta_ts, s.slot_status, s.dock_id FROM appointments ap JOIN appointment_slots s USING(slot_id) JOIN v_latest_eta v USING(shipment_id) WHERE ap.appointment_status='PENDING_CONFIRMATION';
-- other times of day: operational_messages for pending
SELECT operational_message_id, appointment_id, channel, sent_at, delivery_status, subject FROM operational_messages;
