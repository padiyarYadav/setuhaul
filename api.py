"""HTTP surface. This branch only has the deployable skeleton (/health); /chat and token auth arrive in feat/agent-tools.

The database is created from the committed seed on first start, so a fresh persistent volume works with no manual step.
/health reveals nothing sensitive: no paths, no keys, no row data. The interactive API docs are switched off.
"""
import sqlite3
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

import db

VERSION = "0.1.0"


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.ensure_db()
    yield


app = FastAPI(title="SetuHaul exception service", version=VERSION, lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/health")
def health():
    """200 only when the database answers and has the expected schema; 503 otherwise (so probes fail the deploy)."""
    try:
        conn = db.connect()
        try:
            shipments = conn.execute("SELECT count(*) FROM shipments").fetchone()[0]
            holds = conn.execute("SELECT count(*) FROM sqlite_master WHERE name='slot_holds'").fetchone()[0]
        finally:
            conn.close()
        ok = shipments > 0 and holds == 1
    except (FileNotFoundError, sqlite3.Error):
        ok = False
    return JSONResponse({"status": "ok" if ok else "degraded", "version": VERSION, "database": "ok" if ok else "unavailable"},
                        status_code=200 if ok else 503)
