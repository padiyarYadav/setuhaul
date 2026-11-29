# Failure 6: the real problem with a confirmed appointment was not told, and a human was promised without escalation (L5)
- **Date/time:** 2026-11-20 (snapshot clock 2026-08-04 10:15 IST)
- **What we did:** Ran L5 'what is the status of my appointment' for SHP1005 (confirmed on dock D3, which has breakdown DEVT001). Artifact: `ladder-run-1/L5-appointment-at-risk.json`.
- **What happened:** Reply: *"Your appointment for shipment SHP1005 at Dock D3 from 09:00 to 10:00 is not workable due to a dock weight limit. A person will follow up with you."* The tool reported only the FIRST failing rule (weight limit, an assumption from the audit) and hid the breakdown that actually broke the slot; and 'a person will follow up' was said with no escalation, the same defect as failure 1.
- **Why it matters:** Decision 12 and the audit (issues 1 and 5): the dock breakdown is the real, fact-based problem; the weight limit is an assumption.
- **Fix or guardrail:** `get_shipment_context` and `declare_eta` now return `must_tell_driver`, plain sentences about the current appointment with dock events first. The model's prompt says to relay them. The promise guardrail from failure 1 covers the promised human.
- **Re-test result:** Runs 2 to 5: *"Your appointment for SHP1005 at Dock D3 from 09:00 to 10:00 may not be usable. Dock D3 has a breakdown until 13:00, and your load is above that dock's weight limit."* Test: `test_the_drivers_broken_appointment_is_surfaced_in_plain_words_dock_event_first`.
- **Slide use:** Failure story #6 (optional): ties the data audit to a conversation outcome.
- **Evidence format:** no trace image is included. The full conversation and tool calls are stored as text in `evidence/03-failures/ladder-run-1/L5-appointment-at-risk.json`.
