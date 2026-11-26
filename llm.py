"""One interface between the agent loop and any model (OpenRouter now, Amazon Bedrock for the final deployment).
The model only converses and requests tools; it never decides capacity. FakeLLM is scripted and costs nothing."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Protocol


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass(frozen=True)
class AssistantTurn:
    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()


class LLM(Protocol):
    """`purpose='nba'` marks the next-best-action decision step: no tools, a tiny output cap, the cheapest model. An implementation that does not take these
    keywords simply has no decision step (supports_nba absent or False) and the agent then uses its default action."""
    def complete(self, messages: list[dict], tools: list[dict], *, purpose: str | None = None, max_tokens: int | None = None) -> AssistantTurn: ...


class ModelUnavailable(RuntimeError):
    """The model cannot be reached (not configured, or an outage): the code-only paths still answer (degraded.py)."""


class UnavailableLLM:
    """Stands in for the model when none is configured: every call raises ModelUnavailable, so the service falls back to the code-routed paths instead of a dead 503."""
    supports_nba = False

    def complete(self, messages, tools, **kw):
        raise ModelUnavailable("no model")


class NotConfigured(RuntimeError):
    """No real model is configured (provider adapters are added in a later slice)."""


@dataclass
class FakeLLM:
    """Scripted model for tests. Each script item is an AssistantTurn or a function(messages) -> AssistantTurn."""
    script: list
    calls: list = field(default_factory=list)   # the messages seen on each call, for assertions
    nba: list = field(default_factory=list)     # scripted next-best-action decisions (names); when empty the decision is OFFER_SLOTS so older scripts see every tool
    nba_calls: list = field(default_factory=list)
    supports_nba = True

    def complete(self, messages: list[dict], tools: list[dict], *, purpose: str | None = None, max_tokens: int | None = None) -> AssistantTurn:
        if purpose == "nba":   # the decision step has its own script and never consumes the conversation script
            self.nba_calls.append({"messages": [dict(m) for m in messages], "max_tokens": max_tokens})
            action = self.nba.pop(0) if self.nba else "OFFER_SLOTS"
            return AssistantTurn(text='{"next_best_action": "%s"}' % action)
        self.calls.append([dict(m) for m in messages])
        if not self.script:
            return AssistantTurn(text="(fake model has no more scripted turns)")
        item = self.script.pop(0)
        return item(messages) if isinstance(item, Callable) else item
