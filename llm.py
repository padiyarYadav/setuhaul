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
    def complete(self, messages: list[dict], tools: list[dict]) -> AssistantTurn: ...


class NotConfigured(RuntimeError):
    """No real model is configured (provider adapters are added in a later slice)."""


@dataclass
class FakeLLM:
    """Scripted model for tests. Each script item is an AssistantTurn or a function(messages) -> AssistantTurn."""
    script: list
    calls: list = field(default_factory=list)   # the messages seen on each call, for assertions

    def complete(self, messages: list[dict], tools: list[dict]) -> AssistantTurn:
        self.calls.append([dict(m) for m in messages])
        if not self.script:
            return AssistantTurn(text="(fake model has no more scripted turns)")
        item = self.script.pop(0)
        return item(messages) if isinstance(item, Callable) else item
