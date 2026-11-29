# Portal answers (paste these)

> **TODO BEFORE SUBMITTING (2 items, search this file for "TODO"):**
> 1. **TODO: ADD YOUR FULL NAME** (the Name line below).
> 2. **TODO: PASTE THE SCENARIO VIDEO LINK** (item 4 below).
> Also: the repo must be PUBLIC (or share a Drive copy) for the links below to open.

Links point at `main`: they work once the repo is public and this branch is merged.
Repo: https://github.com/padiyarYadav/setuhaul

**Name:** **TODO: ADD YOUR FULL NAME HERE**

**Repo link:** https://github.com/padiyarYadav/setuhaul (must be public, or share a Google Drive copy; see TODO list in the PR)

**Live demo link:** https://54-79-94-55.sslip.io/app

**Stack used:** Python 3.12, FastAPI 0.165.0, uvicorn 0.54.0, pydantic 2.14.4, SQLite (supplied snapshot plus our migrations), tool-calling loop behind one model interface (OpenRouter in development; Amazon Bedrock is the planned final provider, not deployed), LangSmith tracing, plain HTML/JS screens. Docker image built by GitHub Actions, served from one EC2 instance behind Caddy.

**1. Problem Definition Sheet and data audit:** https://github.com/padiyarYadav/setuhaul/blob/main/docs/problem-definition-and-audit.md
Top data issue: APT1005 (shipment SHP1005, CONFIRMED) sits on slot SLOT-JAI-030, which the database calls OPEN, while dock D3 is broken down from 09:15 to 13:00 (DEVT001) and the 20,500 kg load is also over D3's 20,000 kg limit. The two unique indexes cannot see it. The same audit shows the two pending requests APT1013A (lapsed at 10:02 but still holding D2 11:00) and APT1014A (a CRITICAL 21,000 kg load on a 20,000 kg dock). Every issue has its query and real output.

**2. Decision register:** https://github.com/padiyarYadav/setuhaul/blob/main/docs/decision-register.md
How we order competing requests: the database transaction is the only arbiter, so for one slot exactly one request wins and the rest get fresh options at once. Before that, when drivers ask for options, waiting trucks at the same facility are ranked by a fixed score (urgency critical 300, high 200, normal 100, low 0; perishable counts as at least high; plus 15 perishable cargo, 20 lost appointment, 10 next shipment); a higher-ranked truck that is already waiting gets first call on its slot for at most 30 minutes, nobody is starved, and nothing already held or booked is taken away.

**3. How to run it (one command):** `./run_local.sh` then open http://localhost:8000/app (README: https://github.com/padiyarYadav/setuhaul/blob/main/README.md). Library versions are in the README and `requirements.txt`.

**4. Scenario video:** **TODO: PASTE THE VIDEO LINK HERE**. Script and transcript: https://github.com/padiyarYadav/setuhaul/blob/main/evidence/scenario/seven-point-run-ending-in-escalation.md (regenerate with `python scripts/scenario_run.py`).
Case that escalates: shipment SHP1015, a refrigerated load. The truck can only arrive at 18:30, the only reefer dock (D5) goes into maintenance at 18:00 and the other docks are the wrong type, so no safe slot exists. The assistant invents none; code writes a hand-off (reason NO_FEASIBLE_SLOT, ETA with source and confidence, priority, load type, latest finish, options tried, suggested next step) and the driver is told a person will follow up.

**5. Integrity test:** https://github.com/padiyarYadav/setuhaul/blob/main/tests/test_integrity.py and https://github.com/padiyarYadav/setuhaul/blob/main/tests/test_concurrency_http.py. Result (https://github.com/padiyarYadav/setuhaul/blob/main/evidence/integrity/03-integrity-report.md): 60 races, 480 requests sent (8 drivers per race through the real chat route), 60 holds granted (one per race), 0 double bookings, 0 server errors, 30 repeats; plus a capacity-layer suite (10 drivers on one slot, duplicates, spillover, hold racing expiry) 8 passed. With the protections removed the same race double-books 15 of 15 times (https://github.com/padiyarYadav/setuhaul/blob/main/evidence/02-integrity/01-mutation-check.md).

**6. Client readout:** https://github.com/padiyarYadav/setuhaul/blob/main/docs/client-readout.md

**Optional scheduling tool:** a read-only facility replan (`replan.py`, `solver.py`), a simple priority-score dispatch rule compared with first come first served; no optimiser, because at this scale it was not justified. Result: high-priority trucks wait 125 minutes instead of 161, all trucks 170 instead of 159. https://github.com/padiyarYadav/setuhaul/blob/main/evidence/replan/01-score-vs-fcfs-replan.md

**What does not work yet:** simulated GPS (arrival time is the plan or the driver's words); real-model evals are small (5 and 10 conversations, one model, judge from the same family); the claim-versus-action check is regex; no real email, SMS or calls; Indian names are not masked (phones, emails, UPI, Aadhaar and vehicle numbers are); one SQLite file on one instance, not load-tested.
