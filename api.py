"""HTTP surface: /health (public) and /chat (driver token required). Identity comes ONLY from the verified Authorization token.

The database is created from the committed seed on first start, so a fresh persistent volume works with no manual step.
/health reveals nothing sensitive. The interactive API docs are switched off. The wall clock is read here only (clock.now)."""
import functools
import logging
import os
import sqlite3
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import auth
import clock
import db
import service
from llm import LLM, NotConfigured

VERSION = "0.2.0"


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.ensure_db()
    if os.environ.get("SETUHAUL_DEMO_START"):
        logging.getLogger("setuhaul.api").warning("DEMO CLOCK is on (SETUHAUL_DEMO_START): never use this in production")
    yield


app = FastAPI(title="SetuHaul exception service", version=VERSION, lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)


@functools.lru_cache(maxsize=1)
def _openrouter(api_key: str, model: str) -> LLM:
    from llm_openrouter import OpenRouterLLM   # imported lazily: the tests and a model-less start do not need httpx
    return OpenRouterLLM(api_key, model)


def get_llm() -> LLM:
    """OpenRouter for development when OPENROUTER_API_KEY and OPENROUTER_MODEL are set (one shared client, so the token budget
    is process-wide). Amazon Bedrock (final deployment) gets its own adapter behind the same interface. Tests override this."""
    key, model = os.environ.get("OPENROUTER_API_KEY", ""), os.environ.get("OPENROUTER_MODEL", "")
    if not key or not model:
        raise NotConfigured("no model configured")
    return _openrouter(key, model)


def current_driver(authorization: str | None = Header(default=None)) -> str:
    """driver_id from a verified, unexpired token for an ACTIVE driver; otherwise one generic 401 (never says why)."""
    secret = os.environ.get("AUTH_SECRET", "")
    deny = HTTPException(status_code=401, detail="unauthorized")
    if not secret:
        raise HTTPException(status_code=503, detail="authentication is not configured")
    if not authorization or not authorization.startswith("Bearer "):
        raise deny
    driver_id = auth.verify_token(authorization[7:].strip(), secret, int(time.time()))
    if driver_id is None:
        raise deny
    conn = db.connect()
    try:
        row = conn.execute("SELECT driver_status FROM drivers WHERE driver_id=?", (driver_id,)).fetchone()
    finally:
        conn.close()
    if row is None or row["driver_status"] != "ACTIVE":
        raise deny
    return driver_id


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    external_message_id: str | None = Field(default=None, max_length=100)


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


@app.post("/chat")
def chat(body: ChatIn, driver_id: str = Depends(current_driver), llm: LLM = Depends(get_llm)):
    conn = db.connect()
    try:
        return service.handle_chat(conn, llm, driver_id, body.message, clock.now(), body.external_message_id)
    finally:
        conn.close()


@app.exception_handler(NotConfigured)
def _not_configured(request, exc):
    return JSONResponse({"detail": "the assistant is not available right now"}, status_code=503)
