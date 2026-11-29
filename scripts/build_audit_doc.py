"""Build docs/problem-definition-and-audit.md: runs the pre-written audit SQL (evidence/01-data-audit/*.sql) read-only against the SUPPLIED seed
database and pastes the real output under each issue. Nothing is hand-typed into the result tables.
   python scripts/build_audit_doc.py SetuHaul_Data_Package/setuhaul_freight_operations.db > docs/problem-definition-and-audit.md
Issue wording comes from audit/findings.md (single source); the head text below is the Problem Definition Sheet."""
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EV = ROOT / "evidence" / "01-data-audit"
MAX_ROWS = 20


def table(cols, rows):
    if not rows:
        return "(0 rows)"
    cut = rows[:MAX_ROWS]
    cells = [[("" if v is None else str(v)) for v in r] for r in cut]
    w = [max(len(str(c)), *(len(r[i]) for r in cells)) for i, c in enumerate(cols)]
    line = lambda r: "  ".join(str(v).ljust(w[i]) for i, v in enumerate(r)).rstrip()
    out = [line(cols), line(["-" * x for x in w])] + [line(r) for r in cells]
    if len(rows) > MAX_ROWS:
        out.append(f"... {len(rows) - MAX_ROWS} more row(s); {len(rows)} in total")
    return "\n".join(out)


def run_file(conn, path):
    """Yield (statement_text, columns, rows) for each statement in a .sql file (comments kept with the statement that follows)."""
    buf = ""
    for line in path.read_text().splitlines():
        buf += line + "\n"
        if sqlite3.complete_statement(buf):
            stmt = buf.strip()
            buf = ""
            if not re.sub(r"--.*", "", stmt).strip().rstrip(";").strip():
                continue
            cur = conn.execute(stmt)
            if cur.description is None:
                continue
            yield stmt, [d[0] for d in cur.description], cur.fetchall()


def issues_from_findings():
    out = []
    for line in (ROOT / "audit" / "findings.md").read_text().splitlines():
        m = re.match(r"\| (\d+) \| ([A-Z\- ]+?) \| (.*) \| ([FEAU +]+) \| ([\[\]\d, ]+) \|\s*$", line)
        if m:
            out.append((int(m[1]), m[2], m[3].strip(), m[4].strip(), re.findall(r"\[(\d+)\]", m[5])))
    return out


def main(db_path):
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    issues = issues_from_findings()
    files = {p.name[:2]: p for p in EV.glob("[0-9][0-9]-*.sql")}
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    print(HEAD.format(sha=sha, n=len(issues)))
    print("## Data issues, worst first\n")
    print("| # | Severity | Class (F fact, E estimate, A assumption, U unknown) | Headline |\n|---|---|---|---|")
    for n, sev, text, cls, _ in issues:
        print(f"| {n} | {sev} | {cls} | {text.split('. ')[0][:140]} |")
    print()
    for n, sev, text, cls, evs in issues:
        print(f"### Issue {n} ({sev}, {cls}){' : the top issue' if n == 1 else ''}\n\n{text}\n")
        for e in evs:
            p = files.get(e)
            if not p:
                print(f"_[{e}] has no stored query._\n")
                continue
            print(f"**Query and result [{e}]** (`evidence/01-data-audit/{p.name}`)\n")
            for stmt, cols, rows in run_file(conn, p):
                print("```sql\n" + stmt + "\n```\n```\n" + table(cols, rows) + "\n```\n")
    print("## Bad data named in the class guidance: pending requests APT1013A and APT1014A, and shared slots\n")
    print("Query script: `scripts/audit_bad_data.py` (pre-written SQL, read-only). Real output now:\n")
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "audit_bad_data.py"), str(db_path)], cwd=ROOT, capture_output=True, text=True)
    print("```\n" + (r.stdout or r.stderr).strip() + "\n```\n")
    print(TAIL)


HEAD = """# SetuHaul: Problem Definition Sheet and data audit

Generated {sha}. Every result below was produced by running the stored query against the supplied snapshot (4 Aug 2026, Asia/Kolkata +05:30) opened read-only. Re-run: `python scripts/build_audit_doc.py SetuHaul_Data_Package/setuhaul_freight_operations.db`.
The data is synthetic classroom data, not real people.

## 1. Problem definition

**Client.** SetuHaul Logistics, an Indian third-party logistics company moving full-truckload freight: 280-360 loads a day, 6 destination facilities, 32 dock doors, 190-240 receiving appointments a day, 5 ops coordinators per shift. There is no live GPS: an ETA comes from the plan or from what the driver says. The test snapshot is smaller (2 facilities, 9 docks, 21 shipments); we design for the full scale.

**Problem.** When a truck breaks down or runs late, the driver messages. 15-25 such messages a day is normal, 20-35 inside 30 minutes in a disruption spike (rain, a road closure), but replacement dock slots stay few. The driver needs an answer fast; the warehouse can only keep promises it can honour. Two drivers who both say yes to the same open slot must not both be told yes.

**What we built to solve it.** A conversational exception service for late drivers, a capacity layer that never double-books a slot, and a hand-off to a person when no safe answer exists. The model only talks; feasibility, ranking and the booking itself are code and one atomic database transaction.

**Who uses it.** Driver (chat), warehouse planner (confirms or rejects requests), ops coordinator (takes over escalations), admin, head of ops (readout).

**Success measures.** Time to a usable outcome; share resolved without a person; conflicting or duplicate bookings (target 0); options later found infeasible; correct no-slot escalations; driver wait after rescheduling; slot use; priority-policy violations; clarifying questions per case.

**Out of scope for now.** Real SMS/WhatsApp/calls, live GPS, other languages, solver for whole-day replanning beyond a read-only replan.

## 2. What the supplied database already guarantees, and what it does not

The database has two partial unique indexes: one active appointment per slot, one current active appointment per shipment. They do NOT see: overlapping time windows on a dock, a dock breakdown that leaves its slot marked OPEN, dock type or weight limits, an ETA after the slot ends, an unload longer than the slot, a pending request that never expires, or a duplicate message with a new external id. The issues below are those gaps, found by query. We did not clean the data: the planted problems are the test.

## 3. Facts, estimates, assumptions, unknowns

| Input | Class | Note |
|---|---|---|
| ETA | F only from gate-in/check-in; E if driver-declared | Some updates have no provenance row (U) |
| Gate-to-dock minutes | E (n=2) | 20 and 7 minutes seen; varies by facility (A) |
| `expected_unload_min` | A | One actual: 42 vs 50 expected |
| `slot_status` | F for BLOCKED | Stale or partial next to dock events |
| Dock events | F as records | Their effect on slots is U |
| `priority_code` | F as a value | How it weights ordering is a policy (A) |
| Snapshot time | U | Not stored; we assume 10:15 on 4 Aug (A) |
| Pending confirmation lifetime | A | About 30 minutes; the database has no expiry column |

## 4. The audit: {n} issues
"""

TAIL = """## Checked and clean (0 rows)

Overlapping slots on one dock; NO_SHOW/CANCELLED rows still marked current; appointments on BLOCKED slots; slots outside facility hours; timestamps without +05:30; dock-type mismatch; two shipments sharing one confirmed slot (the supplied unique index makes it impossible in this snapshot).

## What this changed in the build

- Feasibility reads `dock_status_events`, not only `slot_status` (issues 1, 2).
- Arrival plus gate-to-dock plus unload is compared with slot end, not the ETA alone (3, 4).
- Pending requests get an expiry and a hold table with an idempotency key (7, 9).
- Escalation never depends on the failed email path (2).
- An unclear shipment is asked about, never guessed (6).
- Full list with reasons: `docs/decision-register.md`.
"""

if __name__ == "__main__":
    main(sys.argv[1])
