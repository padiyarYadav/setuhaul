# Duplicate/replayed messages
- **Date/time:** 2026-11-20 (snapshot data 2026-08-04 +05:30)
- **What we did:** ran `06-duplicate-chat-and-exceptions.sql` read-only against `data/setuhaul_work.db`.
- **What happened:** MSG015, EXC009 share dedupe_key with EXC001; no unique index.

```
chat_message_id  thread_id  sender_reference  message_ts                 external_message_id  is_duplicate
---------------  ---------  ----------------  -------------------------  -------------------  ------------
MSG015           THR009     DRV006            2026-08-04T09:35:02+05:30  wa-9009              1           
chat_message_id  chat_message_id  thread_id  thread_id  external_message_id  external_message_id  is_duplicate  is_duplicate
---------------  ---------------  ---------  ---------  -------------------  -------------------  ------------  ------------
MSG001           MSG015           THR001     THR009     wa-9001              wa-9009              0             1           
chat_message_id
---------------
MSG001         
exception_id  shipment_id  thread_id  exception_status   severity_code  dedupe_key                  
------------  -----------  ---------  -----------------  -------------  ----------------------------
EXC001        SHP1006      THR001     NEEDS_INFORMATION  HIGH           DRV006-SHP1006-20260804-0934
EXC009        SHP1006      THR009     DUPLICATE          LOW            DRV006-SHP1006-20260804-0934
dedupe_key                    COUNT(*)
----------------------------  --------
DRV006-SHP1006-20260804-0934  2       
dup     orig    dedupe_key                    dedupe_key                    exact_match
------  ------  ----------------------------  ----------------------------  -----------
EXC009  EXC001  DRV006-SHP1006-20260804-0934  DRV006-SHP1006-20260804-0934  1          
driver_id  shipment_id  n_threads  GROUP_CONCAT(thread_id)
---------  -----------  ---------  -----------------------
DRV006     SHP1006      2          THR001,THR009          
```

- **Why it matters:** not covered by the two partial unique indexes; see `audit/findings.md`.
- **Fix or guardrail:** Idempotency key + unique index on the work copy; dedupe before processing.
- **Re-test result:** n/a (audit only, data is not cleaned).
- **Slide use:** data audit slide, one proof query per issue.
- **Evidence format:** the result is kept as text, not an image: query `evidence/01-data-audit/06-duplicate-chat-and-exceptions.sql`, raw output `evidence/01-data-audit/06-duplicate-chat-and-exceptions.txt`.
