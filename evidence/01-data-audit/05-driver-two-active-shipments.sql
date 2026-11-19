-- drivers with >1 non-terminal shipment
SELECT driver_id, COUNT(*) n, GROUP_CONCAT(shipment_id||':'||current_status||'@'||original_eta_ts,' | ') shipments
FROM shipments WHERE current_status NOT IN ('COMPLETED','CANCELLED') GROUP BY driver_id HAVING n>1;
-- same drivers: do the active appointment windows overlap in time? (windows widened to ETA)
SELECT a.shipment_id, b.shipment_id, a.driver_id, sa.slot_start_ts, sa.slot_end_ts, sb.slot_start_ts, sb.slot_end_ts, va.effective_eta_ts, vb.effective_eta_ts
FROM shipments a JOIN shipments b ON a.driver_id=b.driver_id AND a.shipment_id<b.shipment_id
JOIN appointments aa ON aa.shipment_id=a.shipment_id AND aa.is_current=1 JOIN appointment_slots sa ON sa.slot_id=aa.slot_id
JOIN appointments ab ON ab.shipment_id=b.shipment_id AND ab.is_current=1 JOIN appointment_slots sb ON sb.slot_id=ab.slot_id
JOIN v_latest_eta va ON va.shipment_id=a.shipment_id JOIN v_latest_eta vb ON vb.shipment_id=b.shipment_id
WHERE a.current_status NOT IN ('COMPLETED','CANCELLED') AND b.current_status NOT IN ('COMPLETED','CANCELLED');
-- chat threads with no shipment_id for those drivers
SELECT t.thread_id, t.driver_id, t.shipment_id, m.message_text FROM chat_threads t JOIN chat_messages m USING(thread_id) WHERE t.shipment_id IS NULL;
