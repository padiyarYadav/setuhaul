"""Demo and deploy config: prod refuses to start without SETUHAUL_DEMO_START, the sweep is a visible step in prod, the reset script is safe. Zero paid API calls."""
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import config
import db

ROOT = Path(__file__).resolve().parent.parent


def test_prod_without_the_demo_clock_fails_loudly(monkeypatch):
    monkeypatch.setenv("SETUHAUL_ENV", "prod")
    monkeypatch.setenv("ADMIN_PASSWORD", "a-long-admin-password")
    monkeypatch.delenv("SETUHAUL_DEMO_START", raising=False)
    with pytest.raises(RuntimeError) as e:
        config.check_startup()
    assert "SETUHAUL_DEMO_START" in str(e.value) and "deploy/demo.env.example" in str(e.value)


@pytest.mark.parametrize("bad", ["", "   ", "tomorrow", "2026-08-04T10:15:00"])     # missing, blank, not a time, no timezone
def test_prod_rejects_a_missing_or_malformed_demo_start(monkeypatch, bad):
    monkeypatch.setenv("SETUHAUL_ENV", "prod")
    monkeypatch.setenv("ADMIN_PASSWORD", "a-long-admin-password")
    monkeypatch.setenv("SETUHAUL_DEMO_START", bad)
    with pytest.raises(RuntimeError):
        config.check_startup()


def test_prod_requires_the_default_admin_password(monkeypatch):
    monkeypatch.setenv("SETUHAUL_ENV", "prod")
    monkeypatch.setenv("SETUHAUL_DEMO_START", "2026-08-04T10:15:00+05:30")
    for bad in ("", "short"):
        monkeypatch.setenv("ADMIN_PASSWORD", bad)
        with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
            config.check_startup()
    monkeypatch.setenv("ADMIN_PASSWORD", "a-long-admin-password")
    config.check_startup()


def test_prod_with_a_good_demo_start_and_development_without_one_both_start(monkeypatch):
    monkeypatch.setenv("SETUHAUL_ENV", "prod")
    monkeypatch.setenv("ADMIN_PASSWORD", "a-long-admin-password")
    monkeypatch.setenv("SETUHAUL_DEMO_START", "2026-08-04T10:15:00+05:30")
    config.check_startup()
    monkeypatch.setenv("SETUHAUL_ENV", "")
    monkeypatch.delenv("SETUHAUL_DEMO_START", raising=False)
    config.check_startup()


def test_the_app_itself_refuses_to_start_in_prod_without_the_clock(tmp_path, monkeypatch):
    monkeypatch.setenv("SETUHAUL_ENV", "prod")
    monkeypatch.delenv("SETUHAUL_DEMO_START", raising=False)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "p.db"))
    import api
    with pytest.raises(RuntimeError):
        with TestClient(api.app):
            pass
    assert not (tmp_path / "p.db").exists()                       # it stopped before touching the database


def test_the_sweep_is_off_by_default_in_prod_and_on_in_development_and_an_explicit_value_wins(monkeypatch):
    monkeypatch.setenv("SETUHAUL_RECONCILE", "")
    monkeypatch.setenv("SETUHAUL_ENV", "prod")
    assert config.reconcile_enabled() is False
    monkeypatch.setenv("SETUHAUL_ENV", "")
    assert config.reconcile_enabled() is True
    monkeypatch.setenv("SETUHAUL_ENV", "prod")
    monkeypatch.setenv("SETUHAUL_RECONCILE", "on")
    assert config.reconcile_enabled() is True
    monkeypatch.setenv("SETUHAUL_ENV", "")
    monkeypatch.setenv("SETUHAUL_RECONCILE", "off")
    assert config.reconcile_enabled() is False


def test_the_deploy_example_matches_the_rules_and_holds_no_secret():
    text = (ROOT / "deploy" / "demo.env.example").read_text()
    lines = {l.split("=", 1)[0]: l.split("=", 1)[1] for l in text.splitlines() if "=" in l and not l.startswith("#")}
    assert lines["SETUHAUL_ENV"] == "prod" and lines["SETUHAUL_RECONCILE"] == "off" and lines["SETUHAUL_DEMO_START"].startswith("2026-08-04")
    assert not any(k in lines for k in ("AUTH_SECRET", "ADMIN_PASSWORD", "STAFF_ACCOUNTS", "WAREHOUSE_SECRET", "OPS_SECRET", "OPENROUTER_API_KEY", "LANGSMITH_API_KEY"))


def test_reset_demo_replaces_the_database_only_with_yes_and_never_the_supplied_one(tmp_path):
    p = tmp_path / "w.db"
    db.ensure_db(p)
    c = db.connect(p)
    c.execute("UPDATE appointments SET appointment_status='CANCELLED' WHERE appointment_id='APT1013A'")
    c.commit()
    c.close()
    script = str(ROOT / "scripts" / "reset_demo.py")
    r = subprocess.run([sys.executable, script, "--db", str(p)], capture_output=True, text=True)
    assert r.returncode == 2 and "--yes" in r.stderr                                          # an existing file is not deleted without --yes
    r = subprocess.run([sys.executable, script, "--db", str(p), "--yes"], capture_output=True, text=True)
    assert r.returncode == 0
    c = db.connect(p)
    assert c.execute("SELECT appointment_status FROM appointments WHERE appointment_id='APT1013A'").fetchone()[0] == "PENDING_CONFIRMATION"
    c.close()
    r = subprocess.run([sys.executable, script, "--db", str(ROOT / "SetuHaul_Data_Package" / "x.db"), "--yes"], capture_output=True, text=True)
    assert r.returncode == 2 and "supplied" in r.stderr


def test_the_ops_button_does_the_whole_sweep_even_when_the_per_turn_sweep_is_off(conn, monkeypatch):
    """The deployed demo runs with SETUHAUL_RECONCILE=off: the ops button (run_all) must still release the supplied lapsed request, reject and flag."""
    import reconcile
    from conftest import NOW
    monkeypatch.setenv("SETUHAUL_RECONCILE", "off")
    assert reconcile.release_lapsed(conn, NOW) == []                                    # the per-turn path leaves the supplied rows alone
    acts = reconcile.run_all(conn, NOW)
    assert {a["appointment_id"] for a in acts} >= {"APT1013A", "APT1014A", "APT1005"}
    assert conn.execute("SELECT appointment_status FROM appointments WHERE appointment_id='APT1013A'").fetchone()[0] == "CANCELLED"


@pytest.mark.parametrize("value", ["production", "PROD", " prod "])
def test_production_spellings_count_as_prod(monkeypatch, value):
    monkeypatch.setenv("SETUHAUL_ENV", value)
    monkeypatch.delenv("SETUHAUL_DEMO_START", raising=False)
    with pytest.raises(RuntimeError):
        config.check_startup()


@pytest.mark.parametrize("value", ["PROD1", "staging", "prd"])
def test_an_unknown_environment_name_is_refused_not_ignored(monkeypatch, value):
    monkeypatch.setenv("SETUHAUL_ENV", value)
    with pytest.raises(RuntimeError) as e:
        config.check_startup()
    assert "not recognised" in str(e.value)


def test_a_demo_start_with_spaces_works_the_same_in_the_check_and_the_clock(monkeypatch):
    import clock
    monkeypatch.setenv("SETUHAUL_ENV", "prod")
    monkeypatch.setenv("ADMIN_PASSWORD", "a-long-admin-password")
    monkeypatch.setenv("SETUHAUL_DEMO_START", "  2026-08-04T10:05:00+05:30 ")
    config.check_startup()
    assert clock.now().strftime("%Y-%m-%d") == "2026-08-04"


def test_reset_demo_refuses_a_file_that_is_not_a_database_a_symlink_and_a_directory(tmp_path):
    script = str(ROOT / "scripts" / "reset_demo.py")
    note = tmp_path / "README.md"
    note.write_text("hello")
    r = subprocess.run([sys.executable, script, "--db", str(note), "--yes"], capture_output=True, text=True)
    assert r.returncode == 2 and "not a SQLite database" in r.stderr and note.exists()
    link = tmp_path / "link.db"
    link.symlink_to(note)
    assert subprocess.run([sys.executable, script, "--db", str(link), "--yes"], capture_output=True, text=True).returncode == 2 and note.exists()
    assert subprocess.run([sys.executable, script, "--db", str(tmp_path), "--yes"], capture_output=True, text=True).returncode == 2
