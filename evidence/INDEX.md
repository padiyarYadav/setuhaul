# Evidence index

Status: written / screenshot done / on slide.

| Area | # | Case | Status | Files |
|---|---|---|---|---|
| 01-data-audit | 01 | Overlapping slots on one dock (clean, 0 rows) | written | 01-overlapping-slots.* |
| 01-data-audit | 02 | Bookings on a down dock (APT1005/DEVT001, DEVT003) | written | 02-booking-on-blocked-or-down-dock.* |
| 01-data-audit | 03 | Dock type and weight (dock type clean, 2 weight rows) | written | 03-dock-type-mismatch.* |
| 01-data-audit | 04 | ETA after slot end (APT1006, APT1015A) | written | 04-eta-after-slot-end.* |
| 01-data-audit | 05 | Driver with two active shipments (DRV004) | written | 05-driver-two-active-shipments.* |
| 01-data-audit | 06 | Duplicate chat and exceptions (dedupe_key) | written | 06-duplicate-chat-and-exceptions.* |
| 01-data-audit | 07 | ETA provenance vs chat | written | 07-stale-eta-vs-chat.* |
| 01-data-audit | 08 | Pending confirmations with no expiry | written | 08-pending-confirmation-no-expiry.* |
| 01-data-audit | 09 | NO_SHOW/CANCELLED still current (clean, 0 rows) | written | 09-terminal-rows-still-current.* |
| 01-data-audit | 10 | RULE005 21:00 boundary | written | 10-slots-outside-hours-rule005.* |
| 01-data-audit | 11 | Missing contact, failed email (CON005, OM004) | written | 11-null-contact-data.* |
| 01-data-audit | 12 | Dock overrun and gate-to-dock (APT1002/APT1004) | written | 12-dock-overrun-and-gate-to-dock.* |
| 01-data-audit | 13 | Supporting queries (dock status, blocked slots, driver/vehicle/facility, indexes) | written | 13-supporting-claims.* |
| 02-integrity | 01 | 10 drivers race one slot; same race with protections removed double-books 15/15 | written | 01-mutation-check.md/.txt, 02-integrity-and-capacity-tests.txt |
| 03-failures | 00 | Ladder harness: method, 6 runs, totals, what the checks missed | written | 00-method-and-totals.md, ladder-run-*/ |
| 03-failures | 01 | Promised an escalation, never made one (L6) | written | 01-promised-escalation-never-made.md |
| 03-failures | 02 | Invented ids, no memory between turns (L2, L4, L5) | written | 02-hallucinated-ids-no-memory-between-turns.md |
| 03-failures | 03 | Copied ETA as 'stated', delay ignored (L4) | written | 03-copied-eta-ignored-the-delay.md |
| 03-failures | 04 | Our first fix backfired, checks blind to it | written | 04-our-first-fix-made-it-worse.md |
| 03-failures | 05 | Delay without kind asked again (L3, L4, L5) | written | 05-delay-without-a-kind-asked-again.md |
| 03-failures | 06 | Broken appointment hidden, human promised (L5) | written | 06-broken-appointment-hidden-and-human-promised.md |
| 03-failures | 08 | Safety: reply cold and nobody notified; injection and spoofing refused (real model) | written | 08-safety-reply-cold-and-nobody-notified.md |
| 03-failures | 07 | Two smaller state errors found by reading (L2, L1) | written | 07-smaller-state-errors-found-by-reading.md |
| 06-scenario-run | 01 | Seven-point scenario (a)-(f) with real transcripts (the older real-model run; point (g) is now the facility replan in evidence/scenario-run/01-scripted-seven-point-run.md) | written | 01-seven-point-scenario.md |
| 06-scenario-run | 02 | Judged measures: final run and first run before fixes | written | measures-final-run.md, measures-first-run-before-fixes.md |
| 03-failures | 10 | Penalty: nothing promised, filed under the wrong reason; the driver's words now decide safety and penalty (real model) | written | 09-penalty-promise-refused-but-filed-under-the-wrong-reason.md |
| 06-scenario-run | 03 | The whole loop over the real HTTP routes with the warehouse answering | written | 03-http-loop-with-warehouse.md |
| 03-failures | 09 | Priority policy with the real model: HIGH truck offered the earliest slot, NORMAL trucks the next ones and told why | written | ladder-run-9-priority/, 06-scenario-run/measures-priority-run-9.md |

Narrative and severity ranking: `audit/findings.md`. Evidence is kept as text (queries, raw output, stored run transcripts); the only images are under Live-site screenshots at the end of this file.

## Added on fix/eta-and-gaps-audit (2026-11-21)
| Area | File | What it shows | Status |
|---|---|---|---|
| scenario | evidence/scenario-run/01-scripted-seven-point-run.md (`python scripts/scenario_run.py`) | the seven points of the brief, deterministic, code decisions only; point 7 shown as NOT BUILT | written; screenshot of the terminal pending |
| integrity | evidence/integrity/01-concurrency-proof.txt | 8 drivers, one slot, through /chat, 30 repeats: one winner, no 500; the flaky first version and its cause | written |
| metrics | evidence/metrics.md (`python scripts/metrics_from_db.py --db ...`) | the judged measures computed from the database alone | written (small sample, stated) |
| guardrails | evidence/guardrails/01-adversarial-before-after.md (`python scripts/guardrail_demo.py`) | four attacks: landed with the guard switched off, blocked with it on | written |

## Added on feat/class-guidance-nov24 (2026-11-26/27)
| Area | File | What it shows | Status |
|---|---|---|---|
| evals | evidence/evals/01-unnecessary-scheduling-rate.md | deterministic metric: 0.75 with the gate off, 0.0 with it on (5 conversations) | written |
| evals | evidence/evals/02-real-model-run-and-judge.md | the same 5 conversations with the real model (15,277 tokens) and the LLM judge: 0.0 unnecessary, judge agrees 5/5 | written |
| edge cases | evidence/edge-cases/01-edge-cases-before-after.md (`python scripts/scenario_run.py --edge-only`) | APT1013A released, APT1014A rejected with a reason code and a compatible slot offered, APT1005 flagged and never changed, replacement proposed for approval | written; screenshot of the terminal pending |
| integrity | evidence/integrity/02-concurrency-with-edge-cases.txt | 8 drivers one slot, sweep off and on, 30 repeats | written |
| audit | audit/findings.md (item 6 section), evidence/01-data-audit/14-bad-data-class-guidance.txt | the real bad-data findings before any fix | written |

| edge cases | evidence/ownership/01-before-after.md, evidence/ladder/01-ladder-run.md, evidence/solver/01-score-vs-fcfs.md | facility ownership (`scripts/ownership_demo.py`), escalation ladder (`scripts/ladder_demo.py`), priority score vs first come first served (`scripts/solver_demo.py`) | written; screenshots of the terminals pending |
| pii | evidence/pii/01-eval-misses.md (`python scripts/pii_eval.py`) | recall per PII class, every miss verbatim, the Indian names gap | written |
| scenario | evidence/scenario-run/01-scripted-seven-point-run.md, evidence/replan/01-score-vs-fcfs-replan.md, evidence/handoffs/01-one-per-shipment-and-reason.md, evidence/metrics.md | all seven points in one scripted run (point 7 is the facility replan), one hand-off per shipment and reason, and the judged measures of the run (labelled: scripted, demo clock, not production data) | written |
| robustness | evidence/degraded/01-no-model.md (`python scripts/degraded_demo.py`) | the assistant with no model: what still works and what becomes a hand-off | written |
| fleet-map | evidence/fleet-map/01-on-time-but-90-km-away.md (`python scripts/fleet_demo.py --write`) | a driver who says 'on time' but is 90 km away is flagged LOW and the ETA corrected; Ops > Fleet map | written |
| fleet-map replies | evidence/fleet-map/02-tracking-replies.md (`python scripts/tracking_replies_demo.py --write`) | what the driver is told when tracking disagrees, and with no slot | written |
| deploy | .github/workflows/deploy.yml, deploy/docker-compose.prod.yml, deploy/server_update.sh, docs/deploy.md | CI builds on push to main; image published to GHCR; server pulls by cron. Local checks: compose config with a dummy env, linux/amd64 buildx build | written |
| submission-pack | docs/problem-definition-and-audit.md (`python scripts/build_audit_doc.py <seed db>`), evidence/scenario/seven-point-run-ending-in-escalation.md (`python scripts/scenario_run.py --out ...`), evidence/integrity/03-integrity-report.md (`python scripts/integrity_report.py`) | portal items 1, 4 and 5: audit with real query output, scripted run ending in the one SHP1015 escalation, 60 races / 480 requests / 0 double bookings | written; video of the run pending |

## Live-site screenshots (five from https://54-79-94-55.sslip.io/app, 29 Nov 2026, demo clock about 10:24; two from LangSmith, four more from the live site)
| file | shows | used in |
|---|---|---|
| evidence/screenshots/01-warehouse-queue-before-sweep.jpg | warehouse queue before the bad-data sweep: SHP1013 (lapsed), SHP1014, SHP1017 | evidence/06-scenario-run/04-live-site-bad-data-sweep.md |
| evidence/screenshots/02-shp1015-handoff-record-top.jpg | ops hand-offs list and the top of the SHP1015 NO_FEASIBLE_SLOT record | evidence/scenario/seven-point-run-ending-in-escalation.md |
| evidence/screenshots/03-shp1015-handoff-record-bottom.jpg | the rest of the record: holds tried, options shown, reason code, next step | evidence/scenario/seven-point-run-ending-in-escalation.md |
| evidence/screenshots/04-bad-data-sweep-done.jpg | "Bad-data sweep done: 3 action(s)" | evidence/06-scenario-run/04-live-site-bad-data-sweep.md |
| evidence/screenshots/05-warehouse-queue-after-sweep.jpg | queue after the sweep: SHP1013 and SHP1014 gone, system proposal for SHP1005 on D2 11:00-12:00 | evidence/06-scenario-run/04-live-site-bad-data-sweep.md |
| evidence/screenshots/langsmith-runs.jpg | LangSmith project `setuhaul`, last 14 days: 1,369 traces, 1% errors, tokens and cost not recorded (LangSmith keeps traces 14 days: this is the lasting record) | evidence/03-failures/00-method-and-totals.md |
| evidence/screenshots/langsmith-reefer-trace-20nov.jpg | a real-model reefer conversation from 20 Nov 2026, an earlier build: declare_eta then list_options | evidence/03-failures/00-method-and-totals.md, 01-promised-escalation-never-made.md, evidence/06-scenario-run/01-seven-point-scenario.md |
| evidence/screenshots/fleet-map.jpg | Ops > Fleet map: 14 drivers tracked, 5 on time, 8 late, 1 position mismatch (simulated positions, demo clock 10:11) | evidence/fleet-map/01-on-time-but-90-km-away.md |
| evidence/screenshots/fleet-detail.jpg | mismatch filter, SHP1012: 111.1 km out, arrives 12:58 by position vs 11:10 declared, LOW | evidence/fleet-map/01-on-time-but-90-km-away.md |
| evidence/screenshots/driver-tracking.jpg | driver chat: the tracking sentence relayed after "I am arriving on time" | evidence/fleet-map/02-tracking-replies.md |
| evidence/screenshots/driver-login-code-toast.jpg | driver sign-in on the demo: the code is shown on screen because there is no real SMS | evidence/06-scenario-run/05-live-site-driver-login.md |
 Their evidence is the stored text output named in each case note.

## Design
| file | shows |
|---|---|
| docs/hld.md | high-level design: level 1 and level 2 diagrams, slot state machine, where the LLM stops, deployment, trust boundaries |
