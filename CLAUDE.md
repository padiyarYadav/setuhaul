# SetuHaul Logistics: FDE Mini Project 2

Owner: Yadi. Presentation: Sat 21 or Sun 22 Nov 2026 (confirm date and time), about 10 minutes, PPT + live demo.
Goal: win. The instructor (Sameer) weights the solution, guardrails, evals and observability above the problem write-up.

## Project context (read this first)
Client: SetuHaul Logistics, an Indian third-party logistics company moving full-truckload freight (280-360 loads/day,
6 destination facilities, 32 dock doors, 190-240 receiving appointments/day, 5 ops coordinators per shift, NO live GPS:
ETAs come from the plan or from what the driver says). Design for that scale; test on the small snapshot (2 facilities, 9 docks, 21 shipments).
Problem: when a truck breaks down or runs late, the driver messages. 15-25 such messages a day normally, 20-35 within
30 minutes in a disruption spike (rain, road closure), but usable replacement dock slots stay few.
Problem statement: give drivers a conversational way to report delays, ask questions and consider revised appointments,
while many simultaneous requests meet limited warehouse capacity, WITHOUT infeasible or conflicting promises.
Example driver message: "Tyre damaged near Neemrana. Around 90 minutes late. Can I get something after 7? I also have
another pickup tonight." Ask the driver: what broke and is it fixed, is 90 min repair time or total delay, latest time they
can finish unloading, options or book. Look up in the backend (never ask the driver): which shipment, current appointment,
load priority, compatible docks and later slots, arrival/hold status.
The core trap: two drivers read the same open slot, both say yes, both get promised it. Only one promise can be true.
Our answer: code + atomic DB transaction decide capacity; the LLM only converses; humans take over risky cases.
Roles: driver (conversation), ops coordinator and warehouse planner (escalation console, visibility), head of ops (readout).

## What we are building
A conversational exception service for truck drivers who run late, plus a capacity layer that never double-books
a dock slot, plus escalation to a human when no safe answer exists. Optional extra: a facility-level scheduling tool.

Process: Frame -> Design -> Build -> Break -> Defend.

## Non-negotiable rules (these are graded)
1. The LLM NEVER decides capacity. Feasibility, ranking and slot commit are deterministic code. LLM = conversation only.
2. Identity comes from the session token, never from LLM arguments. Tools take no driver_id from the model and
   enforce ownership (driver A must never see driver B's shipment).
3. Idempotent. Duplicate/replayed messages and retries cannot create a second booking. "Change my appointment"
   modifies the existing booking, it does not create a new one.
4. Concurrency-safe. Hold/confirm is one atomic DB transaction (compare-and-swap). Integrity test: N parallel
   requests for the same slot -> exactly one winner, the rest get fresh alternatives, zero double bookings.
5. Guardrails + observability + evals matter as much as the agent. Show 3-4 REAL failures we hit, how LangSmith
   traces/evals exposed them, and the guardrail we added. Show the rubric and why we chose it.
6. State assumptions explicitly (gate-to-dock time varies by facility, pending warehouse confirmation expires ~30 min, etc).
7. Do not over-clean the data. Minimal schema changes. Synthetic extra data is allowed. Handle the common cases,
   cover most seed cases, leave edge cases for "phase two".
8. Escalate when no feasible slot exists, with a complete hand-off record. Never invent availability.
9. Bring one thing other teams will not: e.g. scheduling tool (simple dispatch score first, CP-SAT only if justified),
   a small ETA-confidence function, a custom dashboard.

## Stack (matches what was taught in class)
Python 3.12, FastAPI, SQLite (supplied DB), LangChain tool-calling loop, Pydantic structured output,
LangSmith tracing/evals, optional OR-Tools. LLM: OpenRouter for development; Amazon Bedrock for the final deployment (assumption: Yadi to
correct). Keep the model behind one interface so the provider is config. DEPLOY (decided 2026-11-20): AWS only, Bedrock + AgentCore, LATER.
Files: api.py (auth + endpoints), agent.py (tool loop), tools.py (business tools), db.py (txn helpers),
scheduler.py (deterministic feasibility/ranking), guardrails.py, evals/ (rubric.md + evaluators), tests/.
Secrets in .env (OPENROUTER_API_KEY, LANGSMITH_API_KEY, LANGSMITH_TRACING=true, LANGSMITH_PROJECT=setuhaul). Never commit .env.

## Layers (from the brief)
- Conversation (LLM + memory): read free text, ask questions, call tools, explain options. Must not promise capacity.
- Business tools: read shipment, check feasibility, search capacity, request changes, return structured results.
- Scheduling logic (code): compatibility, timing, priority, concurrency rules.
- Database: system of record. No conflicting commits, no unclear booking status.
- Human ops: safety, disputed data, no-slot cases, penalties.

## Slot state model (to design and defend)
open -> held (TTL, one driver) -> requested (awaiting warehouse confirmation, expires) -> confirmed -> released/expired/cancelled.
"Showing an option" is NOT reserving. Reserving is NOT confirming. Re-check feasibility at confirmation time.

## Six deliverables (+ optional)
1. Problem Definition Sheet + data audit: facts vs estimates vs assumptions vs unknowns; every data issue backed by a SQL query.
2. Decision register: answer to all 13 decisions below, each with reason + evidence.
3. Working prototype: conversation layer, tools, state; README names library versions.
4. Scenario run: scripted or recorded; must show (a) delay + clarifying questions, (b) later options compared,
   (c) several requests on one facility, (d) at least two competing for the same capacity, (e) an option that
   changes or disappears and the driver is told, (f) at least one escalation, (g) optional scheduling tool replan.
5. Integrity proof: test that fires competing requests at one slot and shows no double booking.
6. Client readout: short plain-language note for head of ops + warehouse planner (policy, limits, open risks).
+ Optional: scheduling tool with explicit objective, compared with simple dispatch rules.

## 13 decisions to answer
Understand: 1 what to collect before showing options; 2 link conversation -> driver/shipment/appointment (a driver can
hold two shipments); 3 revised ETA rule + confidence (repair time != arrival time).
Decide: 4 what makes a slot feasible; 5 what "available" means while another driver is deciding.
Commit: 6 hold/request/reserve/confirm states; 7 ordering of simultaneous requests (priority policy);
8 optional: when to recalc the schedule; 9 stale options, cancellations, duplicate messages, retries.
Fail safely: 10 no feasible slot; 11 refusal messages in plain words; 12 what needs human approval.
Prove: 13 how we prove no double booking.

## Judged measures (log these in the scenario run)
Time to usable outcome, % resolved without human, conflicting/duplicate allocations (target 0), options later found
infeasible, correct no-slot escalations, avg driver wait after rescheduling, slot utilisation, priority-policy
violations, clarification turns per case.

## Data (SQLite snapshot 4 Aug 2026, Asia/Kolkata, +05:30)
18 tables: carriers, drivers, vehicle_types, vehicles, shipments, eta_updates | facilities, docks, facility_rules,
appointment_slots, appointments, dock_status_events | facility_checkins, chat_threads, chat_messages,
driver_exceptions, operational_messages, facility_contacts. Views: v_latest_eta, v_slot_availability,
v_inbound_operational_state, v_current_facility_queue. 2 facilities, 9 docks, 21 shipments.
DB already enforces: one active appointment per slot, one current active appointment per shipment (partial unique
indexes). Ask what those do NOT cover (overlaps, blocked/maintenance slots, dock-type mismatch, ETA past slot end, etc).
No live GPS: ETA comes from plan, driver declaration, warehouse estimate or ops override.

Ladder (climb from the bottom, do not start at the top):
L1 only asks options: THR011, SHP1017 | L2 missing facts: THR003, SHP1013, THR010, DRV004 |
L3 rules/compatibility: SHP1010, SHP1015, SHP1016, RULE005 | L4 several trucks chase slots: SHP1006, 1012, 1013, 1014, 1009 |
L5 world changes mid-chat: SHP1005, APT1008, THR001, THR009, SHP1002 | L6 no feasible slot: SHP1015, THR005, OM004 |
+ scheduling: SHP1002, 1003, 1004, 1006.

## UI (keep it small; grading is on behaviour, not pixels)
Build one screen at a time, in this order, only after the backend works for it:
1. Driver chat (options shown as selectable cards, live status of a hold/confirmation, clear "this option changed" message).
2. Ops escalation console (list of escalated cases, full hand-off record, take-over/approve buttons).
3. Observability/eval dashboard (LangSmith dashboard may be enough; custom is a bonus).
Designs come from Google Stitch exports (HTML/CSS or screenshots) kept in /design. Implement in Streamlit or simple HTML
calling the FastAPI endpoints. Do not redesign; match /design. UI starts Friday afternoon, after the concurrency proof passes and /chat exists.

## Evidence folder (everything that can go in the PPT)
Whenever a test, failure, eval run, guardrail or scenario result happens that could be shown on a slide, IMMEDIATELY write
evidence/<area>/<NN-short-name>.md. Areas: 01-data-audit, 02-integrity, 03-failures, 04-evals, 05-guardrails, 06-scenario-run, 07-dashboard.
Template (keep terse): Title | Date/time | What we did | What happened (paste raw output: SQL result, test output, trace id/link) |
Why it matters (rubric or decision number) | Fix or guardrail | Re-test result | Slide use (one line) | Screenshot checklist.
Save raw artifacts beside it (txt/csv/json), redacting keys and phone numbers. Claude Code cannot screenshot LangSmith or a browser
on its own: add a line such as (example only, this file does not exist) `screenshot to capture: LangSmith trace of a failure -> evidence/03-failures/<NN-name>.png` and, at the end of every task,
list the screenshots still pending so Yadi can capture them (Win+Shift+S or Cmd+Shift+4). Playwright for local UI screenshots only after asking (cost/setup).
Keep evidence/INDEX.md: one row per case with status (written / screenshot done / on slide). Commit evidence with the feature PR.

## Class guidance, Nov 24 (details and mapping in docs/class-guidance-nov24.md; items 1-7 and 9 DONE, item 8 as a SIMULATED fleet map, see docs/fleet-map.md)
1 Auth gate: reject a driver with no IN_PROGRESS shipment; one conversation per trip keyed (session_id, trip_id). 2 Structured next_best_action before any tool call (ACKNOWLEDGE_ON_TIME,
ASK_CLARIFY, OFFER_SLOTS, ESCALATE, ANSWER_STATUS); scheduling tools only for OFFER_SLOTS; claim-vs-action check (never "done" unless a tool succeeded). 3 Metric unnecessary_scheduling_rate scored by an
LLM judge, 5 test conversations incl. "I'm arriving on time", results in evidence/evals/. 4 Escalation ladder: max 2 clarifying follow-ups then escalate; option timeout config (10 min normal, 5 spike),
nudge once, message again, admin ticket + email; calls only as a future-plan slide. 5 Facility ownership flag: OWN = direct booking, THIRD_PARTY = confirmation request with 2-3 tentative times and a
timeout (30 min, configurable). 6 Bad data: shipments sharing one confirmed slot (SQL proof in audit/findings.md), resolved deterministically by priority, shown in the scenario run. 7 Solver: priority
score (urgency, cargo, vehicle next shipment), batch only contended requests in a 5-minute window (config), atomic transaction still commits; assume 5 coordinators always available. 8 ETA: optional
driver-shared GPS primary, driver claim cross-checked, buffers (gate entry 15 min, load/unload) in config. 9 SQL pre-written only (LLM never writes SQL), secrets from env + SSM Parameter Store plan,
PII masked with regex + Presidio + an eval for misses. No WhatsApp, no multi-language.

## Docs index (read on demand, do not load all)
- docs/backend-spec.md: DB source, states, feasibility rules, hold/confirm transactions, ETA rule, priority policy, tools, hand-off record, tests. READ before touching db, scheduler or capacity code.
- docs/observability-evals-guardrails.md: LangSmith, failure taxonomy, evaluators, guardrails, the failure story. READ before adding tracing, evals or guardrails.
- docs/security-and-data-handling.md: SQL pre-written only, secrets (env now, SSM plan), PII (regex, the miss eval, the names gap). READ before security or PII work.
- docs/class-guidance-nov24.md: the nine items from the Nov 24 class, our mapping, assumptions, open decisions. READ before starting any of them.
- docs/presentation-and-boundaries.md: 10-minute outline, agent/human boundaries, scheduling tool, deployment talk-track. READ before slides, readout or scope questions.
Rule: if a doc and this file disagree, ask Yadi. Update the doc when a decision changes.

## Plan: PRESENTATION MAY BE SATURDAY 21 NOV (Yadi to confirm the time; instructor said "22nd, I think")
Assume the worst case. CODE FREEZE 3 hours before the presentation: after that only slides, rehearsal, evidence screenshots.
Slides are drafted continuously from evidence/ and the decision register, not at the end. One branch per item, /ship each.
The demo runs on the DEPLOYED URL (Yadi's requirement). See docs/presentation-and-boundaries.md, Deployment.
TONIGHT (20 min): unzip kit, git init, private repo, gh auth, .env keys + spend caps, venv, get the DB or build synthetic.
FRIDAY MORNING (core, then a deployed skeleton)
 1 feat/data-audit: data-auditor in the background; top 6-8 issues with proof queries (Deliverable 1).
 2 feat/feasibility + feat/slot-hold: reason-coded rules, atomic hold/confirm/idempotency/expiry, 10-drivers-one-slot test (Deliverable 5).
 3 feat/deploy-skeleton: DONE (Dockerfile, /health, self-seeding volume; image built and run locally 2026-11-20). The real deploy is AWS Bedrock + AgentCore,
   decided for LATER; see docs/presentation-and-boundaries.md (shared-database risk). Do not lose the demo to it: keep a local/terminal demo path.
FRIDAY AFTERNOON (agent + the screen)
 4 feat/agent-tools: /chat endpoint with token auth, auth-scoped tools, tool loop, memory, ETA rule, escalate_to_human (Deliverable 3).
 5 feat/ui-driver-chat: minimal Streamlit screen over /chat, from /design if Stitch exports exist, else plain. Deployed with the API.
FRIDAY EVENING (what wins, protect this block)
 6 feat/tracing: LangSmith on, scripted chats for ladder cases L1-L6, collect REAL failures from the deployed app.
 7 feat/guardrails-evals: failures -> evals -> guardrails -> re-test, evidence for every case.
 8 feat/escalation: hand-off record, no-slot flow, plain-language refusals.
 Write decision-register entries as each item merges.
SATURDAY MORNING (until freeze)
 9 Scenario run on the deployed URL (7-point list, judged measures logged); fix only blockers; redeploy and freeze.
 10 Client readout, finish decision register, final slides, pending screenshots, rehearse inside 10 minutes.
CUT FIRST (only do if all above done): scheduling tool, custom dashboard, UI polish, Stitch designs, ops escalation console.
Scope guards: common cases, no edge-case chasing, no data cleaning, state assumptions, leave the rest for phase two.
NEVER drop: concurrency proof, auth-scoped tools, real failures with evals and guardrails, escalation hand-off record, decision register.
Friday is overloaded: if behind, drop the UI to a minimal page or a scripted terminal demo BEFORE touching the failure story or evals.

## Token and cost discipline (Yadi wants to see this)
- This file loads on every turn, so keep it short. Never read the full class transcript; this file already holds what matters.
- Do not read whole files when a grep, a function, or the code graph answers it. Prefer targeted reads.
- Before any large read, batch run, or LLM-judge eval over many traces, say roughly how many tokens/rupees it will cost and ask.
- Report after each task: what was read/run, rough tokens in/out, rough cost, cheaper alternative, non-AI option, security and licence notes.
- Use the cheap model for dev and tests (fake LLM for unit/concurrency tests = zero cost). Plan mode before big changes.
- Suggest /compact or /clear when context gets long; show /context or /cost when asked.

## Agents and models (who does what)
Main session = Sonnet (default in .claude/settings.json). Delegate; do not do everything in the main chat.
| Work | Who | Model | Why |
|---|---|---|---|
| Build features, tools, agent loop, glue | main session | Sonnet | best cost/quality for coding |
| Design slot state model, scheduler objective, concurrency approach | main, plan mode (`/model opusplan` or Opus briefly) | Opus for plan only | costly mistakes; short, high-value |
| Run tests, concurrency proof, summarize failures | `test-runner` subagent | Haiku | cheap, keeps noisy output out of main context |
| Review diff vs project rules before commit | `code-reviewer` subagent | Sonnet | needs judgement, read-only |
| Data audit with proof queries (Deliverable 1) | `data-auditor` subagent | Sonnet | SQL reasoning, writes audit/findings.md |
| Broad "where is X" file searches | built-in Explore | light model | cheap |
Rules: no subagent edits code except the main session. Agents never call a paid LLM in tests (fake LLM). Do not add more agents
without asking: each has its own context and adds token cost. Say which agent/model you used and the rough cost in each report.

## Git workflow (one branch per feature, PR, review, then merge)
- Never commit to `main`. One feature = one short-lived branch = one small PR (small diffs also keep review tokens cheap).
- Branches: `feat/data-audit`, `feat/feasibility`, `feat/slot-hold`, `feat/agent-tools`, `feat/guardrails-evals`,
  `feat/escalation`, `feat/scheduler`, `docs/decision-register`, `docs/client-readout`.
- Flow: `git switch -c feat/<name>` -> build -> `/ship`. `/ship` runs `test-runner`, then `code-reviewer`, commits, pushes,
  opens the PR with `gh pr create`, and squash-merges ONLY if tests pass and the reviewer found no blockers.
- Otherwise leave the PR open and report why. Never force-push, never push to main, never commit .env or database files.
- Repo must be PRIVATE (course material). Yadi runs `gh auth login` once. Optional: GitHub branch protection on main requiring a PR.

## Code graph (Graphify), set up LATER once src/ exists, not now
Open source (check licence in repo). Correct PyPI package name is `graphifyy` (two y's), CLI is `graphify`. Verify the
repo is Graphify-Labs/graphify before installing (lookalike-package risk), pin the version, run pip-audit.
Steps: `pip install graphifyy` -> `graphify install --project` (project-scoped, writes under .claude/) -> `/graphify src`.
Run it on code folders ONLY. Code is parsed locally and free (tree-sitter). Docs, PDFs and images are sent to Claude and
cost tokens, so do not point it at the brief, transcript or logs. Rebuild after big refactors; graphify-out/ is gitignored.

## Working agreement for Claude Code
Plan first and wait for approval on anything touching the schema. Small steps, run tests after each, small commits.
Keep decisions in code, not in prompts. Do not edit the original DB: work on a copy (setuhaul_work.db).

<!-- gitnexus:start -->
# GitNexus — Code Intelligence

This project is indexed by GitNexus as **setuhaul** (1787 symbols, 5092 relationships, 143 execution flows).

> Index stale? Run `node .gitnexus/run.cjs analyze --index-only` from the project root — it auto-selects an available runner. No `.gitnexus/run.cjs` yet? Bootstrap with `npx`, `bunx`, or `pnpm dlx` — e.g. `bunx gitnexus@latest analyze` (npm 11 npx crash; #1939).

## Always Do

- **MUST run impact before editing.** Use `impact({target: "symbolName", direction: "upstream"})` or `node .gitnexus/run.cjs impact "symbolName" --direction upstream --repo .`; report callers, processes, and risk. Never substitute grep for graph analysis.
- **MUST analyze graph changes before committing.** Use `detect_changes({scope: "all"})` (MCP) or `node .gitnexus/run.cjs detect-changes --scope all --repo .` (CLI fallback). `partial: true` or `truncated: true` is not a clean check — a zero means unseen, not unaffected; re-run it. For regression review: `detect_changes({scope: "compare", base_ref: "main"})` or `node .gitnexus/run.cjs detect-changes --scope compare --base-ref "main" --repo .`.
- MUST warn on HIGH/CRITICAL `risk` pre-edit; never use `riskSharedAxes` to waive a HIGH/CRITICAL `risk` warning. Compare File/symbol: MCP File omits axes; Graph-RAG expands File.
- **MUST treat `risk: UNKNOWN` as unresolved, not as low.** An empty caller set is not evidence the symbol is unused — it can also mean the callers are not resolvable by the index (plain-object property access, dynamic dispatch, cross-language calls). `impact` pairs `UNKNOWN` with a `riskNote` saying so. Confirm with a text search before treating the symbol as safe to change or delete; do not proceed on the strength of a zero.
- **MUST use `query({search_query: "concept"})` for concepts/flows, `context({name: "symbolName"})` for a named symbol, or `impact` for blast radius, on read-only callers, dependencies, imports, or execution flow.** Graph first; text search only for empty/`UNKNOWN`/literals.
- For security review, `explain({target: "fileOrSymbol"})` lists taint findings (source→sink flows; needs `analyze --pdg`).

## Never Do

- NEVER edit a function, class, or method before MCP/CLI impact analysis.
- NEVER ignore HIGH or CRITICAL risk warnings from impact analysis, and never read `UNKNOWN` as an all-clear — it means the walk could not answer, which is the one verdict that requires confirming by other means.
- NEVER rename symbols with find-and-replace — use `rename` which understands the call graph.
- NEVER commit before MCP/CLI graph change analysis.

## Resources

| Resource | Use for |
| --- | --- |
| `gitnexus://repo/setuhaul/context` | Codebase overview, check index freshness |
| `gitnexus://repo/setuhaul/clusters` | All functional areas |
| `gitnexus://repo/setuhaul/processes` | All execution flows |
| `gitnexus://repo/setuhaul/process/{name}` | Step-by-step execution trace |

## CLI

| Task | Read this skill file |
| --- | --- |
| Understand architecture / "How does X work?" | `.claude/skills/gitnexus-exploring/SKILL.md` |
| Blast radius / "What breaks if I change X?" | `.claude/skills/gitnexus-impact-analysis/SKILL.md` |
| Trace bugs / "Why is X failing?" | `.claude/skills/gitnexus-debugging/SKILL.md` |
| Rename / extract / split / refactor | `.claude/skills/gitnexus-refactoring/SKILL.md` |
| Tools, resources, schema reference | `.claude/skills/gitnexus-guide/SKILL.md` |
| Index, status, clean, wiki CLI commands | `.claude/skills/gitnexus-cli/SKILL.md` |

<!-- gitnexus:end -->
