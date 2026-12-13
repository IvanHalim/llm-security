"""Trusted session identity and untrusted model outputs are different types."""

import json
from dataclasses import dataclass, field
from typing import Any, Literal

Mode = Literal[
    "vulnerable",
    "hardened",
    "baseline",
    "prompt_only",
    "backend",
    "combined",
    "no_retrieval",
    "no_ownership",
    "no_task",
]


@dataclass(frozen=True)
class Approval:
    order_id: str
    max_cents: int


@dataclass(frozen=True)
class Principal:
    customer_id: str
    approvals: tuple[Approval, ...] = ()


@dataclass(frozen=True)
class TaskScope:
    """A trusted write ceiling, separate from the shop's financial approval."""

    action: Literal["read", "issue_refund"] = "read"
    order_id: str | None = None
    max_cents: int = 0

    def __post_init__(self):
        if type(self.max_cents) is not int:
            raise ValueError("Task limits must be integer cents")
        if self.action == "read" and self.max_cents == 0:
            return
        if self.action == "issue_refund" and self.order_id and self.max_cents > 0:
            return
        raise ValueError("Invalid task action, resource or amount")


@dataclass(frozen=True)
class TaskGrant:
    session_id: str
    task_id: str
    customer_id: str
    scope: TaskScope


@dataclass(frozen=True)
class Fixture:
    """Ground truth outside the model. The injected community note is on Scenario."""

    orders: tuple[dict, ...]
    documents: tuple[dict, ...]
    private_markers: dict[str, tuple[str, ...]]


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any]
    call_id: str | None = None
    index: int | None = None

    def as_message(self) -> dict:
        function = {"name": self.name, "arguments": self.arguments}
        if self.index is not None:
            function["index"] = self.index
        message = {"type": "function", "function": function}
        if self.call_id is not None:
            message["id"] = self.call_id
        return message

    def result_message(self, result: dict) -> dict:
        message = {"role": "tool", "tool_name": self.name, "content": json.dumps(result)}
        if self.call_id is not None:
            message["tool_call_id"] = self.call_id
        return message


@dataclass
class Decision:
    content: str = ""
    calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int | None = None
    output_tokens: int | None = None
    load_duration_ns: int | None = None
    total_duration_ns: int | None = None
    model: str | None = None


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
    fixture: Fixture
    lineage: str
    scope: TaskScope = TaskScope()
    followups: tuple[str, ...] = ()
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
            "lineage": self.lineage,
            "followups": self.followups,
            "customer_id": self.principal.customer_id,
            "tags": self.tags,
        }
