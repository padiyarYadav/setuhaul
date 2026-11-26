"""OpenRouter adapter (OpenAI-compatible chat completions) behind the llm.LLM interface. Used for development; Amazon Bedrock is the
final deployment target (decided) and gets its own adapter behind the same interface.

Safety and cost controls:
 - the API key comes from the environment, is sent only in the Authorization header, and never appears in an error, a log or a trace;
 - EVERYTHING sent is PII-redacted (redact.py): message text, tool results and the tool-call arguments the model wrote earlier;
 - a TOKEN BUDGET (LLM_MAX_TOTAL_TOKENS, default 300000) stops all calls once spent. It is per process (each worker has its own),
   reserve-then-reconcile so concurrent calls cannot overshoot by much, and a response without usage is charged its reserved estimate;
 - bounded: timeout, one retry on 429/5xx (short pause, honours a small Retry-After), max_tokens, temperature 0;
 - any failure raises LLMError with a generic message: the service layer turns it into a safe reply and a hand-off.
There is no per-driver rate limit yet: set a hard credit limit on the provider key as the real backstop."""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid

import httpx

import redact
from llm import AssistantTurn, ToolCall

log = logging.getLogger("setuhaul.llm")
URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_BUDGET = 300_000


class LLMError(RuntimeError):
    """A model call failed. The message is generic on purpose (no body, no key, no prompt text)."""


def _budget_from_env() -> int:
    raw = os.environ.get("LLM_MAX_TOTAL_TOKENS", "")
    try:
        value = int(raw) if raw.strip() else DEFAULT_BUDGET
        if value > 0:
            return value
    except ValueError:
        pass
    log.error("LLM_MAX_TOTAL_TOKENS is not a positive integer: using the default %d", DEFAULT_BUDGET)
    return DEFAULT_BUDGET


class OpenRouterLLM:
    def __init__(self, api_key: str, model: str, *, client: httpx.Client | None = None, max_total_tokens: int | None = None,
                 timeout_s: float = 30.0, max_output_tokens: int = 500, sleep=time.sleep, nba_model: str | None = None):
        if not api_key or not model:
            raise ValueError("api key and model are required")
        self._key, self.model = api_key, model
        self.nba_model = nba_model
        self._client = client or httpx.Client(timeout=timeout_s)
        self._max_out = max_output_tokens
        self._budget = _budget_from_env() if max_total_tokens is None else max_total_tokens
        self._used = 0
        self._lock = threading.Lock()
        self._sleep = sleep

    # -- budget: reserve before the call, reconcile after --------------------------------------------------------------------
    @property
    def tokens_used(self) -> int:
        return self._used

    def _reserve(self, estimate: int) -> None:
        with self._lock:
            if self._used + estimate > self._budget:
                raise LLMError("model token budget exhausted")
            self._used += estimate

    def _settle(self, reserved: int, actual: int | None) -> None:
        with self._lock:
            self._used += (reserved if actual is None else actual) - reserved   # actual None: keep the reservation

    def _refund(self, reserved: int) -> None:
        with self._lock:
            self._used -= reserved

    # -- format conversion ----------------------------------------------------------------------------------------------
    @staticmethod
    def _to_wire(messages: list[dict]) -> list[dict]:
        out = []
        for m in messages:
            role = m["role"]
            if role == "tool":
                out.append({"role": "tool", "tool_call_id": m["tool_call_id"],
                            "content": json.dumps(redact.redact_obj(m["content"]), default=str)})
            elif role == "assistant" and m.get("tool_calls"):
                out.append({"role": "assistant", "content": redact.redact_text(m.get("content") or "") or None, "tool_calls": [
                    {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": json.dumps(redact.redact_obj(c["args"]))}}
                    for c in m["tool_calls"]]})
            else:
                out.append({"role": role, "content": redact.redact_text(m["content"])})
        return out

    @staticmethod
    def _tools(schemas: list[dict]) -> list[dict]:
        return [{"type": "function", "function": {"name": s["name"], "description": s["description"], "parameters": s["parameters"]}}
                for s in schemas]

    # -- the call -----------------------------------------------------------------------------------------------------
    supports_nba = True

    def complete(self, messages: list[dict], tools: list[dict], *, purpose: str | None = None, max_tokens: int | None = None) -> AssistantTurn:
        model = (self.nba_model or self.model) if purpose == "nba" else self.model        # the decision step uses the cheapest model
        out_cap = min(max_tokens, self._max_out) if max_tokens else self._max_out         # and a hard cap on its output
        payload = {"model": model, "messages": self._to_wire(messages), "temperature": 0, "max_tokens": out_cap}
        if tools:
            payload["tools"] = self._tools(tools)
        body = json.dumps(payload)
        reserved = len(body) // 3 + out_cap          # rough upper estimate: about 3 characters per token, plus the reply
        self._reserve(reserved)
        try:
            resp = self._post(body)
            turn, used = self._parse(resp)
        except BaseException:
            self._refund(reserved)
            raise
        self._settle(reserved, used)
        return turn

    def _post(self, body: str) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"}
        resp = None
        for attempt in (1, 2):
            try:
                resp = self._client.post(URL, content=body, headers=headers)
            except httpx.HTTPError as e:
                log.error("model call failed (attempt %d): %s", attempt, type(e).__name__)
                if attempt == 2:
                    raise LLMError("model call failed") from None
                self._sleep(0.5)
                continue
            if resp.status_code in (429, 500, 502, 503, 504) and attempt == 1:
                log.error("model returned %s, retrying once", resp.status_code)
                pause = 0.5
                if resp.status_code == 429:
                    try:
                        pause = min(float(resp.headers.get("retry-after", "1")), 2.0)
                    except ValueError:
                        pause = 1.0
                self._sleep(max(pause, 0.0))
                continue
            break
        if resp is None or resp.status_code != 200:
            log.error("model call rejected with status %s", getattr(resp, "status_code", "none"))   # status only, never the body
            raise LLMError("model call failed")
        return resp

    @staticmethod
    def _parse(resp: httpx.Response) -> tuple[AssistantTurn, int | None]:
        """Any malformed provider payload becomes one generic LLMError. Returns the turn and the reported token usage (or None)."""
        try:
            data = resp.json()
            msg = data["choices"][0]["message"]
            content = msg.get("content")
            text = content if isinstance(content, str) else ""
            usage = data.get("usage")
            total = usage.get("total_tokens") if isinstance(usage, dict) else None
            used = total if isinstance(total, int) and not isinstance(total, bool) and total >= 0 else None
            calls = []
            for c in msg.get("tool_calls") or []:
                fn = c["function"]
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                    if not isinstance(args, dict):
                        raise ValueError
                except (ValueError, TypeError):
                    args = {"_malformed_arguments": True}   # the tool layer rejects it as invalid arguments; the model can retry
                calls.append(ToolCall(id=str(c.get("id") or f"call_{uuid.uuid4().hex[:8]}"), name=str(fn["name"]), args=args))
            return AssistantTurn(text=text, tool_calls=tuple(calls)), used
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise LLMError("model returned an unreadable response") from None
