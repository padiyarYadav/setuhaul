# Missing contact and failed email
- **Date/time:** 2026-11-20 (snapshot data 2026-08-04 +05:30)
- **What we did:** ran `11-null-contact-data.sql` read-only against `data/setuhaul_work.db`.
- **What happened:** CON005 has no email; OM004 FAILED, so the night-shift escalation never went out.

```
t                  id      contact_role             contact_name     email  phone            active_flag
-----------------  ------  -----------------------  ---------------  -----  ---------------  -----------
facility_contacts  CON005  NIGHT_SHIFT_COORDINATOR  Vacant Position         +91-124-5001209  1          
'checkins nulls'  COUNT(*)
----------------  --------
checkins nulls    2       
facility_id  contact_role             active_flag  contact_name     no_email
-----------  -----------------------  -----------  ---------------  --------
FAC-GGN-01   WAREHOUSE_COORDINATOR    1            Rohit Arora      0       
FAC-GGN-01   NIGHT_SHIFT_COORDINATOR  1            Vacant Position  1       
operational_message_id  recipient_address             delivery_status
----------------------  ----------------------------  ---------------
OM004                   night.shift@setuhaul.example  FAILED         
```

- **Why it matters:** not covered by the two partial unique indexes; see `audit/findings.md`.
- **Fix or guardrail:** Never treat a failed message as confirmation; hand-off record must not depend on email.
- **Re-test result:** n/a (audit only, data is not cleaned).
- **Slide use:** data audit slide, one proof query per issue.
- **Evidence format:** the result is kept as text, not an image: query `evidence/01-data-audit/11-null-contact-data.sql`, raw output `evidence/01-data-audit/11-null-contact-data.txt`.
