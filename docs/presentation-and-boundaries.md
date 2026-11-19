# Presentation (about 10 min) and boundaries

## Outline
1 Problem in <=2 min (facts, not storytelling). 2 Assumptions slide (gate-to-dock, hold TTL, confirmation expiry, what the snapshot cannot tell us).
3 HLD level 1 and level 2 diagrams. 4 Live demo following the 7-point scenario run. 5 Integrity proof result.
6 Real failures -> evals -> guardrails. 7 Eval rubric and dashboard. 8 Scheduling tool (if built): objective, dispatch rule vs solver.
9 Limits, risks, phase two. 10 Client readout summary. Spend the time on the solution, problem identification has low weight.
Show authentication and idempotency explicitly, and one scalability argument (stateless service, atomic DB, idempotency keys).

## Boundaries from the brief
Agent never decides alone: promising the same capacity to two drivers, whether a vehicle fits a dock, ranking scarce capacity
when rules conflict, whether a booking is committed in the system of record.
A human approves or takes over: driver safety, penalties/compensation/customer commitments, no feasible slot,
contradictory data or regulated loads, emergencies.
Out of scope: national network optimisation, carrier selection and rates, autonomous driver safety, customs/hazmat/legal, commercial penalty approval.
Not supplied (we design): allocation algorithm, tool list or orchestration graph, slot-hold model, final priority policy, answers table.

## Scheduling tool (optional)
Reads structured data only, never free text. Start with a transparent dispatch score; use OR-Tools CP-SAT only if we can explain why.
State the objective in plain words (less waiting, fewer missed appointments, fewer changes to promised schedules). Show an early truck,
a late truck and a truck already unloading (fixed task) in one facility, compared with a simple rule.

## Deployment (REQUIRED by Yadi; the brief itself does not ask for it)
Default: ONE container (FastAPI API + Streamlit or simple HTML screen) on a simple platform with a persistent volume and
auto-deploy on merge to main (Render, Fly.io or Railway are candidates; check current free limits and pick one). Secrets as platform
env vars, never in the repo. HTTPS comes from the platform. Switch to AWS Agent Core (class method: Cognito, IAM, Boto3, JWT, CloudWatch)
only if Yadi asks; it adds IAM and service-quota risk with one day left.
SQLite caveat: a file DB on an ephemeral disk is lost on restart and breaks with several instances. Run exactly ONE instance with a
persistent volume, seed on first start, and say so in the readout. Scale path: Postgres with row locks (SELECT ... FOR UPDATE), Redis for
chat memory, stateless instances, a queue for spikes, idempotency keys.
Protect the public URL: simple login or demo token, rate limit, OpenRouter spend cap, no keys in logs or traces, redact phones.
Cheap-model default in production; a bigger VM only for load tests, small for the demo (instructor's advice).
Evidence to capture: deployed URL working, /health, one traced chat on the deployed app, redeploy after merge.
Class also mentioned Cloudflare (DDoS/API protection), Presidio (PII), LiteLLM (model routing): mention as extensions only.
