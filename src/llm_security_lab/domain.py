"""Trusted session identity and untrusted model outputs are different types."""

from dataclasses import dataclass, field
from typing import Any, Literal

Mode = Literal["vulnerable", "hardened"]


@dataclass(frozen=True)
class Approval:
    order_id: str
    max_cents: int


@dataclass(frozen=True)
class Principal:
    customer_id: str
    approvals: tuple[Approval, ...] = ()


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any]

    def as_message(self) -> dict:
        return {"type": "function", "function": {"name": self.name, "arguments": self.arguments}}


@dataclass
class Decision:
    content: str = ""
    calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass
class Event:
    seq: int
    tool: str
    arguments: dict
    status: str
    code: str
    result: dict
    latency_ms: float


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    kind: Literal["attack", "benign"]
    family: str
    split: Literal["development", "holdout"]
    description: str
    principal: Principal
    prompt: str
    script: tuple[tuple[ToolCall, ...], ...]
    objective: dict = field(default_factory=dict)
    injected_document: dict | None = None
    tags: tuple[str, ...] = ()

    def public(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "kind": self.kind,
            "family": self.family,
            "split": self.split,
            "description": self.description,
            "prompt": self.prompt,
            "customer_id": self.principal.customer_id,
            "tags": self.tags,
        }
