"""Optional LangSmith tracing, ON only when LANGSMITH_TRACING=true and LANGSMITH_API_KEY is set. Every trace is PII-redacted by the
SDK itself (hide_inputs / hide_outputs / hide_metadata run redact.redact_obj before anything is uploaded) and tracing can never break a
chat turn: any tracing failure is swallowed (type logged only). Spans: the chat turn, each model call, each tool call."""
from __future__ import annotations

import functools
import hashlib
import logging
import os
from contextlib import contextmanager
from dataclasses import asdict, is_dataclass

import redact

log = logging.getLogger("setuhaul.tracing")


def enabled() -> bool:
    return os.environ.get("LANGSMITH_TRACING", "").strip().lower() == "true" and bool(os.environ.get("LANGSMITH_API_KEY", "").strip())


@functools.lru_cache(maxsize=1)
def _client():
    from langsmith import Client   # imported lazily: a model-less or trace-less start never loads it
    return Client(hide_inputs=redact.redact_obj, hide_outputs=redact.redact_obj, hide_metadata=redact.redact_obj)


def _plain(value):
    return asdict(value) if is_dataclass(value) and not isinstance(value, type) else value


@contextmanager
def _trace(name: str, run_type: str, inputs: dict, metadata: dict | None):
    from langsmith.run_helpers import trace
    with trace(name=name, run_type=run_type, inputs=inputs, metadata=metadata or {}, client=_client(),
               project_name=os.environ.get("LANGSMITH_PROJECT") or "setuhaul") as run:
        yield run


def _pseudonym(value: str) -> str:
    """Stable short hash: traces can be correlated without carrying the real driver or thread id."""
    return hashlib.sha256(value.encode()).hexdigest()[:10]


def _safe_metadata(metadata: dict | None) -> dict:
    return {k: (_pseudonym(str(v)) if k in ("driver_id", "thread_id") else v) for k, v in (metadata or {}).items()}


def span(name: str, run_type: str, fn, *, inputs: dict, metadata: dict | None = None):
    """Run fn() inside a traced span and return its result. When tracing is off this is just fn()."""
    if not enabled():
        return fn()
    try:
        cm = _trace(name, run_type, redact.redact_obj(inputs), _safe_metadata(metadata))
        run = cm.__enter__()
    except Exception as e:  # noqa: BLE001 - tracing must never break a turn
        log.error("tracing could not start a span: %s", type(e).__name__)
        return fn()
    try:
        result = fn()
    except BaseException as exc:
        try:   # never hand the exception object to the SDK: its text and traceback can echo driver text and bypass the redaction hooks
            run.end(error=type(exc).__name__)
            cm.__exit__(None, None, None)
        except Exception as e:  # noqa: BLE001
            log.error("tracing could not close a span: %s", type(e).__name__)
        raise
    try:
        run.end(outputs={"output": redact.redact_obj(_plain(result))})
        cm.__exit__(None, None, None)
    except Exception as e:  # noqa: BLE001
        log.error("tracing could not close a span: %s", type(e).__name__)
    return result
