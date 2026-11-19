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
DECIDED by Yadi, 2026-11-20: deploy on AWS only, Amazon Bedrock (models) + AWS AgentCore (hosting; class method: Cognito, IAM, Boto3,
JWT, CloudWatch). To be done LATER, after the agent works locally. The earlier simple-platform default (Render, Fly.io, Railway) is dropped.
Already built: container skeleton (Dockerfile, /health, hashed lock file, self-seeding SQLite volume); the image was built and run locally on 2026-11-20 (healthy, non-root, volume survives restart).
OPEN DESIGN RISK to settle BEFORE deploying: SQLite is one local file with one writer, and AgentCore sessions are, as far as we know, isolated
microVMs with no shared disk (VERIFY in current AWS docs). Two drivers racing for one slot must hit ONE database, so either
(a) keep a capacity service with the SQLite file on a single EC2 + EBS host and call it as a tool from the AgentCore agent (HTTP/Gateway), or
(b) move capacity to a shared managed database (Aurora/RDS Postgres with SELECT ... FOR UPDATE, or DynamoDB conditional writes) and re-run the
same integrity proof (tests/test_integrity.py) against it. Keep all SQL in db.py/scheduler.py/capacity.py behind one interface so this is a swap.
Also verify at that time: the AgentCore Runtime container contract (ARM64 image, port, invocation and ping endpoints), Bedrock model access and quota.
Secrets via AWS (Secrets Manager or env), never in the repo. Needs `aws login` credentials and a billing alarm first.
SQLite caveat: a file DB on an ephemeral disk is lost on restart and breaks with several instances. Run exactly ONE instance with a
persistent volume, seed on first start, and say so in the readout. Scale path: Postgres with row locks (SELECT ... FOR UPDATE), Redis for
chat memory, stateless instances, a queue for spikes, idempotency keys.
Protect the public URL: simple login or demo token, rate limit, OpenRouter spend cap, no keys in logs or traces, redact phones.
Cheap-model default in production; a bigger VM only for load tests, small for the demo (instructor's advice).
Evidence to capture: deployed URL working, /health, one traced chat on the deployed app, redeploy after merge.
Class also mentioned Cloudflare (DDoS/API protection), Presidio (PII), LiteLLM (model routing): mention as extensions only.
