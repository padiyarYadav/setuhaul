# PII eval for misses (regex redactor)

Free and deterministic: `python -m evals.pii_eval` or `python scripts/pii_eval.py`. A labelled set per class; recall = masked / labelled.

| class | masked / labelled | recall |
|---|---|---|
| phone | 9 / 9 | 100% |
| email | 2 / 2 | 100% |
| upi | 2 / 2 | 100% |
| aadhaar | 2 / 2 | 100% |
| vehicle_reg | 3 / 3 | 100% |
| licence | 1 / 1 | 100% |
| name | 0 / 3 | 0% **(KNOWN GAP)** |
| address | 0 / 1 | 0% **(KNOWN GAP)** |

False positives (ids, times, weights wrongly masked): 0 of 14

## Every miss, verbatim

- [name] `this is Ramesh Kumar Yadav speaking` -> `this is Ramesh Kumar Yadav speaking`
- [name] `driver Suresh Patil here` -> `driver Suresh Patil here`
- [name] `mera naam Mohan Lal hai` -> `mera naam Mohan Lal hai`
- [address] `I am at Plot 12, Sector 4, Neemrana` -> `I am at Plot 12, Sector 4, Neemrana`

## What this means
- Phones, emails, UPI ids, Aadhaar, vehicle registrations and licences are masked before anything leaves the process (model provider, traces) and in the warehouse and ops screens (last 4 digits).
- **Indian names and street addresses are a known gap**: the regex cannot recognise them. Phase two: a small local model (or Presidio with a name model) as a second pass, with this same eval as its acceptance test.
- Why it is tolerable today: the model never needs a name to schedule a dock slot, drivers are identified by the token, and nothing in the tool results carries a driver name.
