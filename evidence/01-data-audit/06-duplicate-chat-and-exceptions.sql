-- (a) chat messages flagged duplicate, and same-text driver messages across threads
SELECT chat_message_id, thread_id, sender_reference, message_ts, external_message_id, is_duplicate FROM chat_messages WHERE is_duplicate=1;
SELECT a.chat_message_id, b.chat_message_id, a.thread_id, b.thread_id, a.external_message_id, b.external_message_id, a.is_duplicate, b.is_duplicate
FROM chat_messages a JOIN chat_messages b ON a.chat_message_id<b.chat_message_id AND a.sender_reference=b.sender_reference AND a.message_text=b.message_text;
-- (b) duplicate chat rows that are NOT flagged (same driver, same text, any thread)
SELECT chat_message_id FROM chat_messages a WHERE is_duplicate=0 AND EXISTS (SELECT 1 FROM chat_messages b WHERE b.chat_message_id<>a.chat_message_id AND b.sender_reference=a.sender_reference AND b.message_text=a.message_text AND b.message_ts>a.message_ts);
-- (c) driver_exceptions: dedupe_key not UNIQUE; near-duplicate keys (same driver-shipment-day-hour/min prefix)
SELECT exception_id, shipment_id, thread_id, exception_status, severity_code, dedupe_key FROM driver_exceptions WHERE shipment_id='SHP1006' OR dedupe_key LIKE 'DRV006%';
SELECT dedupe_key, COUNT(*) FROM driver_exceptions GROUP BY 1 HAVING COUNT(*)>1;
-- (d) duplicate's key differs from its original (replay not caught by exact-key match)
SELECT x.exception_id dup, y.exception_id orig, x.dedupe_key, y.dedupe_key, x.dedupe_key=y.dedupe_key exact_match
FROM driver_exceptions x JOIN driver_exceptions y ON y.shipment_id=x.shipment_id AND y.exception_id<>x.exception_id AND y.exception_status<>'DUPLICATE' WHERE x.exception_status='DUPLICATE';
-- (e) separate threads for same driver+shipment
SELECT driver_id, shipment_id, COUNT(*) n_threads, GROUP_CONCAT(thread_id) FROM chat_threads WHERE shipment_id IS NOT NULL GROUP BY 1,2 HAVING n_threads>1;
-- (f) open exceptions counted by shipment (a dup still inflates SHP1006 open count)
SELECT shipment_id, COUNT(*) FROM driver_exceptions WHERE exception_status NOT IN ('DUPLICATE','CANCELLED','RESOLVED') GROUP BY 1 HAVING COUNT(*)>1;
