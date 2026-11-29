"""Class guidance item 9: the model never writes SQL. An AST tripwire over every module that can touch the database (root, scripts/, evals/): every execute, executemany
and executescript call must be given a constant string, an f-string that splices only question-mark lists and named constants, a concatenation of constants and named
fragments, or one of a short list of reviewed exceptions. Anything new fails here until a person reviews it and adds it on purpose. Zero paid API calls."""
import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SPLICE_OK = (r"','\.join\('\?' \* len\([\w\.]+\)\)", r"(?:sc\.)?ACTIVE_IN", r"BUSY_TIMEOUT_MS", r"SEVERITY_ORDER")
NAMES_OK = {"hs", "scope", "q"}                       # fragments assigned from constant strings in claims.py and status.py (reviewed)
REVIEWED = {("db.py", "text"), ("db.py", "stmt"), ("db.py", "seed.read_text()"),   # the committed migration and seed files, never user input
            ("scripts/audit_bad_data.py", "q"),
            ("scripts/build_audit_doc.py", "stmt"),   # reviewed: runs the committed evidence/01-data-audit/*.sql files read-only, never user input
            ("cms.py", "_COUNT[n]"), ("cms.py", "_ROWS[table]"), ("cms.py", "_GET[table]"), ("cms.py", "_UPD[table, column]"), ("cms.py", "_B_SQL[label]")}   # cms.py: statements built from fixed lists at import, looked up only by an allow-listed key       # a dict of constant queries
SQL_FILES = sorted(list(ROOT.glob("*.py")) + list((ROOT / "scripts").glob("*.py")) + list((ROOT / "evals").glob("*.py")))


def _ok(node, rel) -> bool:
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str)
    if isinstance(node, ast.JoinedStr):
        return all(isinstance(v, ast.Constant) or any(re.fullmatch(p, ast.unparse(v.value)) for p in SPLICE_OK) for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _ok(node.left, rel) and _ok(node.right, rel)
    if isinstance(node, ast.IfExp):
        return _ok(node.body, rel) and _ok(node.orelse, rel)
    if isinstance(node, ast.Name) and node.id in NAMES_OK:
        return True
    return (rel, ast.unparse(node)) in REVIEWED


def _calls():
    for p in SQL_FILES:
        rel = str(p.relative_to(ROOT))
        for n in ast.walk(ast.parse(p.read_text())):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("execute", "executemany", "executescript") and n.args:
                yield rel, n


def test_every_sql_call_gets_a_constant_or_a_reviewed_fragment():
    bad = [f"{rel}:{n.lineno}: {ast.unparse(n.args[0])[:90]}" for rel, n in _calls() if not _ok(n.args[0], rel)]
    assert not bad, "SQL built from something unreviewed: " + "; ".join(bad)


def test_the_tripwire_really_sees_the_database_calls_and_would_catch_a_bad_one():
    assert sum(1 for _ in _calls()) > 200                                     # it looks at the whole code base, not nothing
    for bad in ('f"SELECT * FROM t WHERE a={x}"', '"SELECT * FROM t WHERE a=" + user', 'q.format(1)', '"SELECT %s" % x', "build(sql)"):
        assert not _ok(ast.parse(bad).body[0].value, "x.py"), bad
    for good in ('"SELECT 1"', 'f"SELECT 1 WHERE a IN ({\',\'.join(\'?\' * len(ids))})"', 'f"UPDATE t WHERE s NOT IN ({sc.ACTIVE_IN})"'):
        assert _ok(ast.parse(good).body[0].value, "x.py"), good


def test_no_tool_accepts_sql_a_table_or_a_column_and_extra_arguments_are_refused():
    import tools
    from pydantic import ValidationError
    for s in tools.schemas():
        props = {k.lower() for k in (s.get("parameters", {}).get("properties", {}) or {})}
        assert not props & {"sql", "query", "table", "column", "where", "order_by", "driver_id"}, (s["name"], props)
    with pytest.raises(ValidationError):
        tools.HoldArgs(shipment_id="SHP1012", option_number=1, sql="drop table appointments")
