FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    DB_PATH=/data/setuhaul.db PORT=8000

WORKDIR /app
# hashed lock file: every dependency (including transitive ones) is pinned and verified
COPY requirements.lock .
RUN pip install --require-hashes -r requirements.lock

COPY api.py auth.py clock.py db.py scheduler.py capacity.py console.py ratelimit.py eta.py case_state.py guardrails.py llm.py llm_openrouter.py priority.py redact.py tracing.py chat_store.py tools.py agent.py service.py ui_state.py status.py config.py trips.py nba.py claims.py reconcile.py ladder.py solver.py degraded.py fleet.py cms.py ./
COPY sql ./sql
COPY ui ./ui
COPY data/setuhaul_schema_and_seed.sql ./data/setuhaul_schema_and_seed.sql
# the helper scripts the demo needs INSIDE the container: a driver's login code, a reset of the demo data, and making a staff login
COPY scripts/issue_token.py scripts/reset_demo.py scripts/make_staff_user.py ./scripts/
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

# The entrypoint starts as root only to fix ownership of the mounted volume (Fly/Render/Railway volumes are
# usually root-owned), then drops to the unprivileged `app` user before starting the server.
RUN useradd --create-home --uid 10001 app && mkdir -p /data && chown app /data \
    && chmod 0755 /usr/local/bin/docker-entrypoint.sh
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT','8000'),timeout=4)" || exit 1

ENTRYPOINT ["docker-entrypoint.sh"]
# exec: uvicorn becomes PID 1 and receives SIGTERM for a clean shutdown
CMD ["sh", "-c", "exec uvicorn api:app --host 0.0.0.0 --port ${PORT}"]
