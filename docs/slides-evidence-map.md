# Slide to evidence map (10 minutes; spend the time on the solution)
| # | Slide | Evidence or doc | Notes |
|---|---|---|---|
| 1 | Problem in 2 minutes | CLAUDE.md context; `audit/findings.md` top 3 | facts, not story: the same slot offered twice |
| 2 | Assumptions | `docs/decision-register.md` (assumptions list) | hold 5 min, pending 30 min, gate-to-dock, 21:00, weight limit |
| 3 | Design level 1 and 2 | `docs/backend-spec.md`, README | LLM converses only; code and the database decide; humans take the rest |
| 4 | Live demo: the 7-point run | `evidence/06-scenario-run/01-seven-point-scenario.md`; `python scripts/run_ladder.py --cases L4-three-trucks` | demo from a LOCAL run (AWS deploy is later); keep a recorded fallback |
| 5 | Integrity proof | `evidence/02-integrity/01-mutation-check.md` | 0 of 15 vs 15 of 15 double bookings |
| 6 | Real failures to evals to guardrails | `evidence/03-failures/` notes 01, 02, 03, 04 (pick 3 to 4) | before and after LangSmith traces (screenshots pending) |
| 7 | Eval rubric and measures | `evals/rubric.md`, `evidence/06-scenario-run/measures-*.md` | before (first run) versus after (final run) |
| 8 | Priority policy (decision 7); scheduling tool not built | `priority.py`, `tests/test_priority.py`, `evidence/03-failures/ladder-run-9-priority`, decision register 7 | offer-time ordering, nothing reserved; scheduling tool: say so, phase two |
| 9 | Limits, risks, phase two | decision register (open risks), client readout | priority not enforced; shared database for AWS |
| 10 | Client readout | `docs/client-readout.md` | one paragraph |
Also show explicitly: authentication (signed token with roles, driver login with a one-time code, role-protected warehouse and ops endpoints, no identity in tool arguments; demo-grade, Cognito on AWS), idempotency (keys derived in code, duplicate messages), and one scalability argument (stateless service, atomic database, idempotency keys; the honest ceiling is one SQLite file).
