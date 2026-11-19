-- (a) latest chat extracted ETA vs v_latest_eta effective ETA, per shipment
WITH c AS (SELECT t.shipment_id, m.chat_message_id, m.message_ts, m.extracted_eta_ts, m.is_duplicate,
  ROW_NUMBER() OVER (PARTITION BY t.shipment_id ORDER BY m.message_ts DESC) rn
  FROM chat_messages m JOIN chat_threads t USING(thread_id) WHERE m.extracted_eta_ts IS NOT NULL AND m.is_duplicate=0)
SELECT c.shipment_id, c.chat_message_id, c.message_ts, c.extracted_eta_ts chat_eta, v.effective_eta_ts, v.eta_source, v.eta_updated_at,
 CAST(ROUND((julianday(c.extracted_eta_ts)-julianday(v.effective_eta_ts))*1440) AS INT) diff_min
FROM c JOIN v_latest_eta v USING(shipment_id) WHERE rn=1 AND c.extracted_eta_ts<>v.effective_eta_ts;
-- (b) chat message AFTER the latest eta_update with no ETA extracted (ETA unknown/ambiguous) 
SELECT t.shipment_id, m.chat_message_id, m.message_ts, m.parsed_intent, m.requires_human_review, v.effective_eta_ts, v.eta_updated_at, v.eta_confidence
FROM chat_messages m JOIN chat_threads t USING(thread_id) JOIN v_latest_eta v ON v.shipment_id=t.shipment_id
WHERE m.sender_type='DRIVER' AND m.extracted_eta_ts IS NULL AND (v.eta_updated_at IS NULL OR m.message_ts>v.eta_updated_at) ORDER BY 1,3;
-- (c) shipments.latest_eta_ts differs from v_latest_eta effective ETA / eta_updates missing although latest_eta_ts moved
SELECT s.shipment_id, s.original_eta_ts, s.latest_eta_ts, v.effective_eta_ts, v.eta_source FROM shipments s JOIN v_latest_eta v USING(shipment_id)
WHERE s.latest_eta_ts IS NOT s.original_eta_ts AND v.eta_source='ORIGINAL_PLAN';
-- (d) SHP1006 has two eta_updates; shipments.latest_eta_ts matches newest?
SELECT eta_update_id, declared_eta_ts, confidence_code, created_at FROM eta_updates WHERE shipment_id='SHP1006' ORDER BY created_at;
-- (e) ETA/slot data with checkin evidence: gate_in without eta_update (ETA stale vs gate event)
SELECT c.shipment_id, c.gate_in_ts, v.effective_eta_ts, v.eta_source FROM facility_checkins c JOIN v_latest_eta v USING(shipment_id) WHERE c.gate_in_ts<>v.effective_eta_ts;
-- (f) SHP1017 range ETA collapsed to a point (note says 12:30-13:00)
SELECT eta_update_id, declared_eta_ts, confidence_code, note FROM eta_updates WHERE shipment_id='SHP1017';
