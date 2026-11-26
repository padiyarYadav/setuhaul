"""Deployment prep: nothing secret in the image or the repo, the stack is wired the way docs/deploy.md says. Zero paid API calls, no cloud credentials, no Docker needed."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = (ROOT / "Dockerfile").read_text()
COMPOSE = (ROOT / "deploy" / "docker-compose.yml").read_text()
CADDY = (ROOT / "deploy" / "Caddyfile").read_text()
DEPLOY_DOC = (ROOT / "docs" / "deploy.md").read_text()
SECRETS = ("AUTH_SECRET", "ADMIN_PASSWORD", "STAFF_ACCOUNTS", "WAREHOUSE_SECRET", "OPS_SECRET", "OPENROUTER_API_KEY", "LANGSMITH_API_KEY")


def test_the_image_holds_no_secret_and_no_env_file():
    assert not re.search(r"^(ENV|ARG)\s+(" + "|".join(SECRETS) + r")\b", DOCKERFILE, re.M)
    assert not re.search(r"COPY\s+.*\.env", DOCKERFILE)
    ignore = (ROOT / ".dockerignore").read_text().splitlines()
    assert {".env", "**/.env", "**/*.db"} <= set(ignore) and "deploy/*.env" in ignore


def test_the_image_runs_as_a_non_root_user_with_a_health_check_and_a_volume():
    assert "setpriv --reuid=10001" in (ROOT / "docker-entrypoint.sh").read_text()
    assert "HEALTHCHECK" in DOCKERFILE and "/health" in DOCKERFILE and 'VOLUME ["/data"]' in DOCKERFILE
    assert "scripts/issue_token.py scripts/reset_demo.py" in DOCKERFILE                           # the demo helpers are inside the image


def test_compose_takes_every_secret_from_the_environment_and_fails_loudly_when_one_is_missing():
    for name in ("AUTH_SECRET", "ADMIN_PASSWORD", "SETUHAUL_DOMAIN"):
        assert re.search(rf"{name}: \$\{{{name}:\?", COMPOSE), name                               # ${NAME:?message}: no default, a clear stop
    for name in SECRETS:
        assert not re.search(rf"{name}:\s+[A-Za-z0-9]{{8,}}\s*$", COMPOSE, re.M), name            # never a literal value
    assert "env_file" not in COMPOSE or "deploy/.env" in COMPOSE


def test_compose_runs_prod_with_the_demo_clock_and_the_sweep_off_and_keeps_the_database_on_a_volume():
    assert re.search(r"SETUHAUL_ENV: prod", COMPOSE) and "SETUHAUL_DEMO_START: ${SETUHAUL_DEMO_START:-2026-08-04T10:05:00+05:30}" in COMPOSE
    assert 'SETUHAUL_RECONCILE: "off"' in COMPOSE and "DB_PATH: /data/setuhaul_work.db" in COMPOSE
    assert "setuhaul-data:/data" in COMPOSE and re.search(r"^volumes:\n\s+setuhaul-data:", COMPOSE, re.M)
    assert "LLM_MAX_TOTAL_TOKENS" in COMPOSE                                                      # a spend cap by default


def test_only_caddy_is_published_to_the_internet():
    app = COMPOSE.split("\n  caddy:\n")[0]
    assert "ports:" not in app and 'expose:\n      - "8000"' in app
    caddy = COMPOSE.split("\n  caddy:\n")[1]
    assert '"80:80"' in caddy and '"443:443"' in caddy and "reverse_proxy" in CADDY and "app:8000" in CADDY
    assert "caddy:2.8.4-alpine" in COMPOSE                                                         # pinned, not 'latest'
    assert "Strict-Transport-Security" in CADDY
    assert "trusted_proxies" not in CADDY                                                          # the lockouts rely on Caddy replacing the client's X-Forwarded-For
    assert "SAFE ONLY WHILE" in COMPOSE


def test_the_server_env_template_names_the_settings_and_holds_no_value():
    for line in (ROOT / "deploy" / "env.server.example").read_text().splitlines():
        if re.match(r"^[A-Z_]+=", line):
            assert line.split("=", 1)[1] == "", line


def test_the_runbook_has_every_stage_and_tells_the_reader_what_only_they_can_run():
    for needle in ("budget", "Elastic IP", "security group", "deploy key", "openssl rand -hex 24", "chmod 600", "docker compose", "/health", "reset_demo.py",
                   "issue_token.py --otp", "terminate the instance", "release the Elastic IP", "I did NOT ask for or read any AWS key", "You run"):
        assert needle.lower() in DEPLOY_DOC.lower(), needle
    assert "22 from **My IP** only" in DEPLOY_DOC and "t3.micro" in DEPLOY_DOC
    assert not re.search(r"(AKIA[0-9A-Z]{12,}|aws_secret_access_key|sk-[A-Za-z0-9]{20,})", DEPLOY_DOC)


def test_the_documented_compose_commands_name_files_that_exist():
    for rel in set(re.findall(r"-f (deploy/[\w\.\-]+)", DEPLOY_DOC)) | {"deploy/Caddyfile", "deploy/env.server.example", "deploy/demo.env.example"}:
        assert (ROOT / rel).exists(), rel
    for rel in re.findall(r"scripts/[\w]+\.py", DEPLOY_DOC):
        assert (ROOT / rel).exists(), rel


def test_the_local_trial_script_is_one_command_and_writes_no_secret_into_the_repo():
    script = (ROOT / "deploy" / "local_try.sh").read_text()
    assert script.startswith("#!/usr/bin/env bash") and "set -euo pipefail" in script
    assert "openssl rand -hex 24" in script and "umask 077" in script and "> .env" in script and ".env" in (ROOT / ".gitignore").read_text()
    assert not re.search(r"(AKIA[0-9A-Z]{12,}|sk-[A-Za-z0-9]{20,})", script)
    assert "docker info" in script and "bash deploy/local_try.sh" in DEPLOY_DOC and "local_stop.sh" in DEPLOY_DOC
    import os
    assert os.access(ROOT / "deploy" / "local_try.sh", os.X_OK) and os.access(ROOT / "deploy" / "local_stop.sh", os.X_OK)


def test_the_local_trial_serves_plain_http_by_default_and_https_only_on_request():
    script = (ROOT / "deploy" / "local_try.sh").read_text()
    assert 'DOMAIN="http://localhost"' in script and 'URL="http://localhost/app"' in script and '"--https"' in script
    assert "SETUHAUL_DOMAIN=$DOMAIN" in script and "http://localhost/app" in DEPLOY_DOC and "local_try.sh --https" in DEPLOY_DOC
