"""The web UI: served with a strict content-security-policy, copied into the image, and never inserting data as HTML. Zero paid API calls."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "fresh" / "vol.db"))
    import api
    with TestClient(api.app) as c:
        yield c


def test_page_is_served_with_a_strict_policy(client):
    r = client.get("/app")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    csp = r.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "'unsafe-inline'" not in csp and "frame-ancestors 'none'" in csp
    assert r.headers["cache-control"] == "no-store" and r.headers["x-content-type-options"] == "nosniff"


def test_static_files_are_served_and_no_inline_script_is_needed(client):
    assert client.get("/app/static/app.js").status_code == 200
    assert client.get("/app/static/styles.css").status_code == 200
    html = client.get("/app").text
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html), "an inline script would be blocked by the policy"
    assert " onclick=" not in html


def test_the_ui_never_puts_data_into_html():
    js = (ROOT / "ui" / "static" / "app.js").read_text()
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert banned not in js, banned


def test_the_ui_only_calls_routes_that_exist(client):
    js = (ROOT / "ui" / "static" / "app.js").read_text()
    paths = set(re.findall(r'"(/(?:auth|chat|warehouse|ops)[^"]*)"', js))
    assert {"/chat", "/auth/login", "/auth/staff-login", "/warehouse/requests", "/ops/handoffs"} <= paths
    for p in paths:
        # every route answers (401/403/422 are fine: it exists); a 404 or 405 means the UI points at nothing
        r = client.post(p, json={}) if p in ("/chat", "/auth/login", "/auth/request-code", "/auth/staff-login", "/auth/operator-login", "/ops/reconcile", "/ops/ladder") else client.get(p.rstrip("/"))
        assert r.status_code not in (404, 405), p


def test_the_image_copies_the_ui():
    assert "COPY ui ./ui" in (ROOT / "Dockerfile").read_text()


def test_no_inline_style_attributes_and_every_named_style_has_a_class():
    js = (ROOT / "ui" / "static" / "app.js").read_text()
    css = (ROOT / "ui" / "static" / "styles.css").read_text()
    assert ".setAttribute(\"style\"" not in js and "style=" not in (ROOT / "ui" / "index.html").read_text()
    table = re.search(r"var STY = \{(.*?)\};", js, re.S).group(1)
    for cls in re.findall(r':\s*"([a-z0-9]+)"', table):
        assert f".{cls}" in css, cls
    used = set(re.findall(r'style: "([^"]+)"', js))
    mapped = set(re.findall(r'"([^"]+)":\s*"[a-z0-9]+"', table))
    assert used <= mapped, used - mapped


def test_ui_sends_no_identity_and_ops_gets_no_action_buttons():
    js = (ROOT / "ui" / "static" / "app.js").read_text()
    assert "driver_id" not in js.split("function showOps")[0].split("function showChat")[1]      # nothing identity-like is sent from the chat
    assert 'var canAct = S.role === "warehouse"' in js and 'h("span", { class: "muted small" }, "Read-only")' in js


def test_the_screen_draws_from_structured_fields_not_from_model_text():
    js = (ROOT / "ui" / "static" / "app.js").read_text()
    assert "parseReply" not in js and "classify" not in js and "r.hold" in js and "r.options" in js
