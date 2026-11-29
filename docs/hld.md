# SetuHaul: high-level design (HLD)

One rule shapes everything below: **the language model only talks; code decides capacity.** Feasibility, ranking, holds, confirmations, expiry and escalation records are deterministic code and one atomic SQLite transaction. The model reads the driver's words, asks questions and explains results. Every box in the diagrams below is a module that exists in this repository (file names are given in section 2).

## 1. Level 1: the system

```mermaid
flowchart TB
  subgraph users["People"]
    DRV["Driver web app"]
    WH["Warehouse screen"]
    OPS["Ops and admin screens"]
  end
  API["API - FastAPI<br/>auth, role checks, rate limits"]
  subgraph llmzone["LLM ZONE: conversation only"]
    AGENT["Agent tool loop<br/>agent.py through llm.py"]
    MODEL["OpenRouter<br/>model provider"]
  end
  subgraph codezone["CODE DECIDES: no LLM below this line"]
    SVC["Deterministic services<br/>ETA, feasibility, priority,<br/>hold, request, confirm, expiry,<br/>escalation ladder, bad-data reconciler, fleet map"]
    DB[("SQLite<br/>atomic transactions,<br/>partial unique indexes")]
  end
  LS["LangSmith<br/>traces"]
  DRV -->|"chat, screen state"| API
  WH -->|"confirm or reject"| API
  OPS -->|"hand-offs, sweep, fleet, data"| API
  API -->|"driver message"| AGENT
  AGENT <-->|"PII-masked text"| MODEL
  AGENT -->|"tool calls"| SVC
  API -->|"staff actions"| SVC
  SVC --> DB
  AGENT -.->|"masked traces"| LS
  classDef llm fill:#fff4d6,stroke:#b7791f,color:#1a1a1a
  classDef code fill:#dbeafe,stroke:#1d4ed8,color:#1a1a1a
  class AGENT,MODEL llm
  class SVC,DB code
```

The driver screen is drawn from structured facts read from the database after every turn (`ui_state.py`), never from the model's wording: a model that writes "confirmed" cannot make the screen say so.

## 2. Level 2: inside the API and the agent

```mermaid
flowchart TB
  UI["Web screens<br/>ui/static"]
  subgraph apil["API: api.py"]
    ROUTES["Routes<br/>chat, driver state, warehouse,<br/>ops, admin"]
    AUTH["auth.py<br/>driver phone + OTP<br/>staff username + password<br/>roles warehouse, ops, admin"]
    RL["ratelimit.py"]
    GATE["trips.py<br/>trip-in-progress gate"]
  end
  subgraph turn["One chat turn: service.py"]
    MEM["chat_store.py<br/>memory, duplicate messages"]
    CS["case_state.py<br/>facts read from the DB"]
    NBA["nba.py<br/>next best action"]
    LOOP["agent.py<br/>tool loop, step limit"]
    LLMI["llm.py and llm_openrouter.py"]
    RED["redact.py<br/>PII masked before the model"]
    GR["guardrails.py and claims.py<br/>claim check, penalty words,<br/>hand-off promises"]
    NOLLM["status.py and degraded.py<br/>answers without the model"]
    UIS["ui_state.py<br/>structured facts for the screen"]
    TR["tracing.py"]
  end
  TOOLS["tools.py - 8 tools<br/>get_my_shipments, get_shipment_context,<br/>declare_eta, list_options, hold_option,<br/>confirm_option, cancel_hold, escalate_to_human"]
  subgraph core["Deterministic core"]
    ETA["eta.py<br/>revised-ETA rule"]
    SCH["scheduler.py<br/>feasibility, options"]
    CAP["capacity.py<br/>hold, confirm, expire<br/>BEGIN IMMEDIATE"]
    PRI["priority.py and solver.py<br/>offer-time score"]
    FLT["fleet.py<br/>positions, ETA cross-check"]
    CON["console.py<br/>warehouse and ops actions"]
    LAD["ladder.py<br/>nudge, message, ticket"]
    REC["reconcile.py<br/>bad-data rules"]
    CMS["cms.py<br/>admin data screen"]
    REP["replan.py<br/>read-only proposal"]
  end
  DBPY["db.py<br/>connection, migrations,<br/>transaction helper"]
  SQL[("SQLite file")]
  UI --> ROUTES
  ROUTES --> AUTH
  ROUTES --> RL
  ROUTES --> GATE
  ROUTES -->|"chat"| MEM
  MEM --> CS
  CS --> NBA
  NBA --> LOOP
  NBA -->|"status question"| NOLLM
  LOOP --> LLMI
  LLMI --> RED
  LOOP -->|"tool calls"| TOOLS
  LOOP --> GR
  LOOP -.->|"model down"| NOLLM
  GR --> UIS
  LOOP -.-> TR
  NOLLM --> TOOLS
  TOOLS --> ETA
  TOOLS --> SCH
  TOOLS --> CAP
  TOOLS --> PRI
  TOOLS --> FLT
  PRI --> SCH
  CAP --> SCH
  ROUTES -->|"staff routes"| CON
  ROUTES --> LAD
  ROUTES --> REC
  ROUTES --> FLT
  ROUTES --> CMS
  CON --> CAP
  LAD --> TOOLS
  REC --> CAP
  UIS --> DBPY
  core --> DBPY
  DBPY --> SQL
  classDef llm fill:#fff4d6,stroke:#b7791f,color:#1a1a1a
  classDef code fill:#dbeafe,stroke:#1d4ed8,color:#1a1a1a
  class LOOP,LLMI llm
  class ETA,SCH,CAP,PRI,FLT,CON,LAD,REC,CMS,REP,DBPY code
```

Amber boxes are the only places a model is involved (`agent.py` runs the loop, `llm_openrouter.py` makes the HTTP call). Everything blue is deterministic. `redact.py` sits on the path to the model: every string, tool result and earlier tool argument is masked first.

### Components and the file that implements each

| Component | File | Role |
|---|---|---|
| Routes, role checks | `api.py` | Every endpoint names the role it accepts; identity comes only from the verified token |
| Tokens, OTP, staff login | `auth.py` | Driver `v1` token, role `v2` token (warehouse, ops, admin), salted password hashes; admin passes every role check |
| Rate limits, lockouts | `ratelimit.py` | In memory, single instance: 10 chat messages a minute per driver, login lockouts |
| Trip gate | `trips.py` | A driver with no trip in progress is turned away; one conversation per session and trip |
| Memory, duplicates | `chat_store.py` | Conversation log on the supplied chat tables; a replayed message id returns the stored reply |
| Case facts | `case_state.py` | Authoritative state built from the database and injected into every turn |
| Next best action | `nba.py` | One structured action per turn (ACKNOWLEDGE_ON_TIME, ASK_CLARIFY, OFFER_SLOTS, ESCALATE, ANSWER_STATUS); scheduling tools exist only inside OFFER_SLOTS |
| Tool loop | `agent.py` | Bounded loop; the model requests tools, code runs them |
| Model interface | `llm.py`, `llm_openrouter.py` | One interface; OpenRouter adapter today, Bedrock adapter planned |
| PII masking | `redact.py` | Phones, emails, UPI, Aadhaar, vehicle and licence numbers; names are not covered |
| Guardrails | `guardrails.py`, `claims.py` | Clear-yes rule, penalty and safety words, hand-off promises, claim-versus-action check |
| No-model answers | `status.py`, `degraded.py` | Status questions and a model outage answered from records |
| Screen facts | `ui_state.py` | Option cards, hold countdown and notices from the database |
| Tools | `tools.py` | The 8 tools; none takes an identity from the model |
| ETA rule | `eta.py` | Plan, stated time or delay; repair time alone is no ETA; source-trust order |
| Feasibility | `scheduler.py` | Fixed rule order, reason codes, options |
| Hold, confirm, expire | `capacity.py` | One `BEGIN IMMEDIATE` transaction per write; own facilities book directly, third-party facilities get a request |
| Priority score | `priority.py`, `solver.py` | Offer-time ordering with fixed weights; the transaction stays the only arbiter |
| Fleet map | `fleet.py` | Simulated or driver-shared positions, haversine, ETA cross-check |
| Warehouse and ops actions | `console.py` | Confirm, reject, list and resolve hand-offs, tell the driver |
| Escalation ladder | `ladder.py` | Nudge, message again, then ticket and queued email; run from the ops button |
| Bad-data reconciler | `reconcile.py` | Three deterministic rules, run from the ops button (and per chat turn when `SETUHAUL_RECONCILE` is on) |
| Admin data screen | `cms.py` | Allow-listed tables, safe contact edits, staff logins, audit file |
| Replan (optional tool) | `replan.py` | Read-only proposal; called by `scripts/scenario_run.py`, not exposed as an endpoint |
| Database helper | `db.py` | Connection settings, migrations, the transaction helper |
| Tracing | `tracing.py` | LangSmith spans with masked inputs; a tracing failure never breaks a turn |
| Settings, clock | `config.py`, `clock.py` | Policy values from the environment; the one place the wall clock is read |

## 3. Slot state machine

```mermaid
stateDiagram-v2
  [*] --> Suggested
  Suggested --> Held: hold_option
  Held --> Requested: driver says yes in a later message
  Held --> Confirmed: own facility books directly
  Held --> Released: cancel_hold
  Held --> Expired: hold timeout
  Requested --> Confirmed: warehouse confirms
  Requested --> Rejected: warehouse rejects
  Requested --> Expired: no answer in time
  Confirmed --> Cancelled: replaced by a newer booking
  Rejected --> [*]
  Released --> [*]
  Expired --> [*]
  Cancelled --> [*]
  note right of Suggested
    shown to the driver, not reserved
  end note
```

Showing an option is not reserving; reserving is not confirming. Held lasts 10 minutes (5 in a spike); a pending request waits 30 minutes for the facility. Released, Rejected and Expired give the slot back at once. Every step re-runs feasibility inside its own transaction, and the partial unique indexes are the last line of defence. A change of appointment is one swap: the driver keeps the old booking until the new one is confirmed. Storage names: Held and its end states live in `slot_holds` (HELD, CONFIRMED, RELEASED, EXPIRED); Requested is an appointment with status PENDING_CONFIRMATION; a request nobody answers is stored as CANCELLED with the reason PENDING_EXPIRED, and a warehouse reject as REJECTED.

## 4. Where the LLM stops and code decides

| Step | Who | Where |
|---|---|---|
| Reading the driver's words, asking clarifying questions | LLM | `agent.py` |
| Choosing the kind of turn | LLM proposes, code limits which tools are reachable | `nba.py` |
| Turning "N minutes late" into an arrival time | Code | `eta.py` |
| Which slots are feasible | Code | `scheduler.py` |
| Who is ranked first when trucks compete | Code | `priority.py`, `solver.py` |
| Hold, request, confirm, expire | Code and one DB transaction | `capacity.py` |
| Whether the driver said a clear yes | Code | `guardrails.py` |
| Whether "booked" or "done" is true | Code | `claims.py` |
| Appointment status answers | Code | `status.py` |
| No feasible slot: the hand-off record | Code | `tools.py`, `console.py` |
| What the option cards and hold strip show | Code | `ui_state.py` |
| Plain-language wording of results | LLM, from facts returned by tools (key sentences are built in code) | `agent.py`, `tools.py` |

## 5. Deployment

```mermaid
flowchart LR
  DEV["Developer push to main"] --> GHA["GitHub Actions<br/>builds amd64 image"]
  GHA --> GHCR["GHCR<br/>private image"]
  BR["Browsers"] -->|"HTTPS"| CADDY
  subgraph ec2["AWS EC2 instance"]
    CRON["cron every 2 min<br/>server_update.sh"]
    subgraph compose["Docker compose"]
      CADDY["Caddy<br/>automatic HTTPS"]
      APP["app container<br/>FastAPI and uvicorn"]
    end
    VOL[("Volume<br/>SQLite file")]
    BK["cron backup<br/>14 days kept"]
  end
  CADDY --> APP
  APP --> VOL
  BK --> VOL
  CRON -->|"pull image"| GHCR
  CRON -->|"recreate if changed"| APP
  APP -->|"PII-masked prompts"| OR["OpenRouter"]
  APP -.->|"masked traces"| LS["LangSmith"]
```

GitHub has no access to the server: the server pulls. One instance and one SQLite file, so competing drivers share one database; Bedrock and a shared managed database are the planned next step (`docs/deploy.md`, `docs/decision-register.md`).

## 6. Trust boundaries

- **Two kinds of token.** A driver token (`v1`) works only on driver endpoints; a role token (`v2`: warehouse, ops, admin) works only on staff endpoints. Each is a 403 on the other side; a missing, expired or tampered token is a 401.
- **Identity never comes from the model.** Tools take no driver id; the driver is taken from the verified token, and every tool checks the shipment or hold belongs to that driver. A foreign id looks like an unknown one.
- **Driver text is untrusted.** Control characters are stripped, text copied into hand-offs is marked "driver-reported text, untrusted", and the web screens never insert text as HTML (strict content-security policy).
- **Redaction before the model and before traces.** `redact.py` masks phones, emails, UPI, Aadhaar, vehicle and licence numbers in everything sent to the provider and to LangSmith. Indian names are not masked (known gap).
- **Model output is untrusted.** Tools are limited per turn, a booking needs a clear yes in the driver's current message, claims are checked against the tool trace, and the screen is drawn from the database.
- **SQL is pre-written.** The model never writes SQL; a test fails on any statement built from anything unreviewed.
- **Secrets stay in the environment.** Nothing secret is in the repository or the image. The demo SMS flag shows the login code on screen; with it on, a phone number alone signs a driver in (documented risk).
- **Provider boundary.** The model provider receives masked text only; capacity data never leaves the database except as tool results the model needs to explain.

## 7. Code structure (generated)

_Not generated in this version of the document._
