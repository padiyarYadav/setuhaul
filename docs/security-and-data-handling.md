# Security and data handling (class guidance item 9)

## 1. The model never writes SQL
- Every SQL statement is written by us, in the top-level modules that call `execute` (the data layer and the tools, the sweeps, the status and screen helpers, and the evidence scripts under `scripts/` and `evals/`). A model message becomes SQL nowhere.
- The model reaches the database only through the 8 typed tools. Each tool takes a small Pydantic object with `extra=forbid`: no SQL, no table or column name, no driver id (identity comes from the signed token). Every value reaches the database as a BOUND PARAMETER (`?`).
- The only f-strings that reach `execute()` splice question marks (`IN (?,?,?)` lists) or module constants (`ACTIVE_IN`, `BUSY_TIMEOUT_MS`, `SEVERITY_ORDER`); the statuses behind a placeholder list come from config that is validated at start. Tripwire: `tests/test_sql_policy.py` parses every module with the `ast` (root, `scripts/`, `evals/`) and requires each `execute`, `executemany` and `executescript` call to receive a constant string, an f-string that splices only question-mark lists and named constants, a concatenation of constants and reviewed fragments, or one of a short reviewed list (the migration and seed files); `%`-formatting, `.format`, other f-strings and any variable fail until a person reviews them. It also checks that no tool has a field named sql, query, table, column, where, order_by or driver_id.
- Audit by hand: `grep -n 'execute(f' *.py`. The reviewer agent checked this on every PR.
- The scripts that read the database for evidence (`audit_bad_data.py`, `metrics_from_db.py`) contain their own fixed SQL and open the file read-only.

## 2. Secrets: environment now, SSM Parameter Store plan
Today (works locally and in the container): secrets come from the ENVIRONMENT only: `AUTH_SECRET`, `WAREHOUSE_SECRET`, `OPS_SECRET`, `OPENROUTER_API_KEY`, `LANGSMITH_API_KEY`. `.env` is read by the developer's machine only and is git-ignored; the image never contains it (the Dockerfile copies named files). The service refuses to start if two of the three auth secrets are equal; a secret that is unset or shorter than 16 characters does not stop the start but FAILS CLOSED on every request that needs it (503). Scripts that need secrets (http_smoke, tests) generate throwaway ones; tests blank every credential and block the network. No secret, request or response body is printed or logged (traces are redacted and ids hashed; log lines carry exception types, status codes or short fixed errors). `deploy/demo.env.example` holds only non-secret settings.

Plan on AWS (not built; the deployment is a later step):
| Item | Plan |
|---|---|
| Where | SSM Parameter Store, SecureString, KMS key `alias/setuhaul`: `/setuhaul/prod/AUTH_SECRET`, `/setuhaul/prod/WAREHOUSE_SECRET`, `/setuhaul/prod/OPS_SECRET`, `/setuhaul/prod/LANGSMITH_API_KEY` |
| Who can read | the AgentCore/ECS task role only: `ssm:GetParameters` on `arn:...:parameter/setuhaul/prod/*` plus `kms:Decrypt` on that key; nobody gets read access by default |
| How it gets in | an entrypoint step (boto3 `get_parameters(WithDecryption=True)`) exports them into the process environment before uvicorn starts, so the application code does not change |
| Model access | Amazon Bedrock through the task's IAM role: no model API key at all; `OPENROUTER_API_KEY` is dev only |
| Process hygiene | the entrypoint exports the values into the SAME process that then runs uvicorn (setpriv, then exec), so there is no child process to inherit them; never print `os.environ`; no `ssm:GetParametersByPath` and no `*` resource in the policy; `.dockerignore` already excludes `.env` as a second guard |
| Rotation | `AUTH_SECRET`: rotate by changing the parameter and restarting; tokens last 8 hours so everyone logs in again (acceptable for a demo). Warehouse and ops shared secrets are replaced by Cognito groups |
| Hygiene | a billing alarm first; CloudTrail on parameter reads; never in the image, the repo, a trace or a log |

## 3. PII: regex masking, an eval for misses, and the names gap
- **Over-masking is accepted:** the vehicle-registration pattern also masks some part and PO numbers (for example `AB1CD 2025`): a privacy-first redactor may over-mask, never under-mask. Inputs to the redactor are chat-sized and its patterns are bounded (the email pattern is length-limited so a hostile long token cannot make it slow).
- **Where it is masked** (`redact.py`): everything sent to the model provider; every LangSmith trace; and every ops and warehouse API response (phones keep the last 4 digits, free text masked, the unmasked number never appears in a response or a log line: `tests/test_pii_masking.py`).
- **Why regex and not Presidio:** the identifiers here have fixed shapes (Indian mobiles and landlines, Aadhaar, UPI, vehicle registrations, licences), the redactor is deterministic and fast, it adds no dependency and no model download. Presidio would mostly add free-text NAMES, which also need a name model.
- **The eval for misses** (`evals/pii_eval.py`, `python scripts/pii_eval.py`, evidence in `evidence/pii/01-eval-misses.md`, and a test): a labelled set per class and a list of false positives. It FOUND two real misses (`098765 43210` and `DL-1C-AB-1234`), which were fixed; now every supported class is 100% and 0 of 10 harmless strings are masked.
- **Known gap, for the slide: Indian names and street addresses are NOT masked** (recall 0 of 3 names and 0 of 1 address in the eval, shown on purpose). Why it is tolerable today: the model never needs a name to schedule a slot, drivers are identified by the token, tool results carry no driver name. Future: a small local model (or Presidio with a name model) as a second pass, with this same eval as its acceptance test.
- Retention and consent are not designed (phase two): the chat history is kept as supplied.
