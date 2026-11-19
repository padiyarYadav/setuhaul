-- (a) NO_SHOW/CANCELLED/REJECTED/COMPLETED rows with is_current=1
SELECT appointment_id, shipment_id, appointment_status, is_current FROM appointments WHERE appointment_status IN ('NO_SHOW','CANCELLED','REJECTED') AND is_current=1;
SELECT appointment_status, is_current, COUNT(*) FROM appointments GROUP BY 1,2;
-- (b) shipments with NO current appointment while not completed/cancelled, or whose only current row is terminal
SELECT s.shipment_id, s.current_status, (SELECT group_concat(appointment_id||':'||appointment_status||':cur='||is_current) FROM appointments a WHERE a.shipment_id=s.shipment_id) appts
FROM shipments s WHERE s.current_status NOT IN ('COMPLETED','CANCELLED')
 AND NOT EXISTS (SELECT 1 FROM appointments a WHERE a.shipment_id=s.shipment_id AND a.is_current=1 AND a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS'));
-- (c) replacement chain: replaced_appointment_id never populated although APT1012A/1013A/1014A/1016A look like replacements
SELECT COUNT(*) rows_with_replaced_id FROM appointments WHERE replaced_appointment_id IS NOT NULL;
SELECT appointment_id, slot_id, appointment_status, is_current FROM appointments WHERE slot_id='SLOT-JAI-003';
-- (d) shipment CANCELLED/appointment mismatch and NO_SHOW shipment status
SELECT a.appointment_id, a.appointment_status, s.shipment_id, s.current_status FROM appointments a JOIN shipments s USING(shipment_id)
WHERE (a.appointment_status='NO_SHOW' AND s.current_status<>'CANCELLED') OR (a.appointment_status='CANCELLED' AND s.current_status NOT IN ('CANCELLED') AND a.is_current=0);
-- (e) no-show: no checkin row vs RULE002 (30 min after slot start)
SELECT a.appointment_id, sl.slot_start_ts, a.updated_at, c.checkin_id FROM appointments a JOIN appointment_slots sl USING(slot_id) LEFT JOIN facility_checkins c USING(shipment_id) WHERE a.appointment_status='NO_SHOW';
