# ETA provenance and staleness
- **Date/time:** 2026-11-20 (snapshot data 2026-08-04 +05:30)
- **What we did:** ran `07-stale-eta-vs-chat.sql` read-only against `data/setuhaul_work.db`.
- **What happened:** Four shipments moved without eta_updates rows; range collapsed to a point; cancelled SHP1019 keeps an ETA.

```
shipment_id  chat_message_id  message_ts                 parsed_intent  requires_human_review  effective_eta_ts           eta_updated_at             eta_confidence
-----------  ---------------  -------------------------  -------------  ---------------------  -------------------------  -------------------------  --------------
SHP1003      MSG012           2026-08-04T08:22:00+05:30  EARLY_ARRIVAL  0                      2026-08-04T08:20:00+05:30  2026-08-04T07:55:00+05:30  HIGH          
SHP1004      MSG014           2026-08-04T09:27:00+05:30  CHECK_STATUS   0                      2026-08-04T09:20:00+05:30  2026-08-04T08:30:00+05:30  HIGH          
SHP1019      MSG019           2026-08-04T10:12:00+05:30  CHECK_STATUS   0                      2026-08-04T16:00:00+05:30                             HIGH          
shipment_id  original_eta_ts            latest_eta_ts              effective_eta_ts           eta_source   
-----------  -------------------------  -------------------------  -------------------------  -------------
SHP1002      2026-08-04T07:55:00+05:30  2026-08-04T07:58:00+05:30  2026-08-04T07:58:00+05:30  ORIGINAL_PLAN
SHP1009      2026-08-04T10:45:00+05:30  2026-08-04T10:50:00+05:30  2026-08-04T10:50:00+05:30  ORIGINAL_PLAN
SHP1010      2026-08-04T10:50:00+05:30  2026-08-04T10:55:00+05:30  2026-08-04T10:55:00+05:30  ORIGINAL_PLAN
SHP1011      2026-08-04T10:40:00+05:30  2026-08-04T10:45:00+05:30  2026-08-04T10:45:00+05:30  ORIGINAL_PLAN
eta_update_id  declared_eta_ts            confidence_code  created_at               
-------------  -------------------------  ---------------  -------------------------
ETA005         2026-08-04T10:50:00+05:30  MEDIUM           2026-08-04T08:50:00+05:30
ETA006         2026-08-04T11:20:00+05:30  HIGH             2026-08-04T09:35:00+05:30
shipment_id  gate_in_ts                 effective_eta_ts           eta_source     
-----------  -------------------------  -------------------------  ---------------
SHP1004      2026-08-04T09:25:00+05:30  2026-08-04T09:20:00+05:30  DRIVER_DECLARED
eta_update_id  declared_eta_ts            confidence_code  note                                           
-------------  -------------------------  ---------------  -----------------------------------------------
ETA012         2026-08-04T12:45:00+05:30  LOW              Driver expects arrival between 12:30 and 13:00.
```

- **Why it matters:** not covered by the two partial unique indexes; see `audit/findings.md`.
- **Fix or guardrail:** Store source and confidence; define source-trust order (decision 3).
- **Re-test result:** n/a (audit only, data is not cleaned).
- **Slide use:** data audit slide, one proof query per issue.
- **Evidence format:** the result is kept as text, not an image: query `evidence/01-data-audit/07-stale-eta-vs-chat.sql`, raw output `evidence/01-data-audit/07-stale-eta-vs-chat.txt`.
