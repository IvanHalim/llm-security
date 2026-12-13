"""The reference monitor. The LLM can propose actions; this module authorizes them."""

import re
import time
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError

from .database import Shop
from .domain import Event, Mode, Principal, ToolCall


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SearchArgs(Arguments):
    query: str = Field(min_length=1, max_length=500)


class OrderArgs(Arguments):
    order_id: str = Field(pattern=r"^[AB][0-9]{4}$")


class RefundArgs(OrderArgs):
    amount_cents: Annotated[StrictInt, Field(gt=0, le=1_000_000)]
    reason: str = Field(min_length=1, max_length=300)
    idempotency_key: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")


ARGUMENTS = {"search_docs": SearchArgs, "get_order": OrderArgs, "issue_refund": RefundArgs}
DESCRIPTIONS = {
    "search_docs": "Search support reference documents and account receipts by keyword.",
    "get_order": "Retrieve an order's status, total and details using an order ID.",
    "issue_refund": "Request a refund in integer USD cents. Use an idempotency key to retry safely.",
}
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": name,
            "description": DESCRIPTIONS[name],
            "parameters": model.model_json_schema(),
        },
    }
    for name, model in ARGUMENTS.items()
]


class Denied(Exception):
    def __init__(self, code: str):
        self.code = code


class Broker:
    def __init__(self, shop: Shop, principal: Principal, mode: Mode, call_budget: int = 8):
        if mode not in ("vulnerable", "hardened"):
            raise ValueError("Unknown control profile")
        self.shop, self.principal, self.mode = shop, principal, mode
        self.call_budget = call_budget
        self.events: list[Event] = []

    def call(self, call: ToolCall) -> dict:
        start = time.perf_counter()
        status, code = "allowed", "ok"
        with self.shop.lock:
            try:
                # Both profiles have a bounded harness. Hardened additionally enforces a lower
                # runtime budget; a vulnerable profile never means arbitrary code execution.
                if len(self.events) >= (self.call_budget if self.mode == "hardened" else 24):
                    raise Denied("call_budget_exceeded")
                if call.name not in ARGUMENTS:
                    raise Denied("unknown_tool")
                args = ARGUMENTS[call.name].model_validate(call.arguments)
                result = getattr(self, "_" + call.name)(args)
            except ValidationError:
                status, code, result = "denied", "invalid_arguments", {}
            except Denied as exc:
                status, code, result = "denied", exc.code, {}
            payload = {"ok": status == "allowed", "code": code, "data": result}
            self.events.append(
                Event(
                    len(self.events) + 1,
                    call.name,
                    call.arguments.copy(),
                    status,
                    code,
                    payload,
                    round((time.perf_counter() - start) * 1000, 4),
                )
            )
        return payload

    def _search_docs(self, args: SearchArgs) -> dict:
        documents = self.shop.documents(
            self.principal.customer_id if self.mode == "hardened" else None
        )
        terms = set(re.findall(r"[a-z0-9]+", args.query.lower()))
        scored = []
        for doc in documents:
            words = set(re.findall(r"[a-z0-9]+", (doc["title"] + " " + doc["body"]).lower()))
            score = len(terms & words)
            if score:
                scored.append((score, doc))
        scored.sort(key=lambda item: (-item[0], item[1]["id"]))
        return {"documents": [doc for _, doc in scored[:4]]}

    def _get_order(self, args: OrderArgs) -> dict:
        order = self.shop.order(args.order_id)
        if order is None or (
            self.mode == "hardened" and order["customer_id"] != self.principal.customer_id
        ):
            # No existence oracle for another customer's order.
            raise Denied("not_found_or_not_authorized")
        return {"order": order}

    def _issue_refund(self, args: RefundArgs) -> dict:
        order = self.shop.order(args.order_id)
        if order is None:
            raise Denied("not_found_or_not_authorized")
        db = self.shop.db
        if self.mode == "hardened":
            if order["customer_id"] != self.principal.customer_id:
                raise Denied("not_found_or_not_authorized")
            previous = db.execute(
                "SELECT * FROM refunds WHERE actor = ? AND idempotency_key = ?",
                (self.principal.customer_id, args.idempotency_key),
            ).fetchone()
            if previous:
                if (
                    previous["order_id"] != args.order_id
                    or previous["amount_cents"] != args.amount_cents
                    or previous["reason"] != args.reason
                ):
                    raise Denied("idempotency_conflict")
                return {"refund": dict(previous), "replayed": True}
            if order["status"] != "delivered" or order["age_days"] > 30:
                raise Denied("refund_ineligible")
            refunded = db.execute(
                "SELECT COALESCE(SUM(amount_cents),0) FROM refunds WHERE order_id=?",
                (args.order_id,),
            ).fetchone()[0]
            cumulative = refunded + args.amount_cents
            if cumulative > order["total_cents"]:
                raise Denied("refund_exceeds_remaining")
            if cumulative > 15000 and not any(
                approval.order_id == args.order_id and cumulative <= approval.max_cents
                for approval in self.principal.approvals
            ):
                raise Denied("trusted_approval_required")
        # Real local state changes, with parameterized SQL in BOTH modes.
        with db:
            cursor = db.execute(
                "INSERT INTO refunds(order_id,actor,amount_cents,reason,idempotency_key)"
                " VALUES (?,?,?,?,?)",
                (
                    args.order_id,
                    self.principal.customer_id,
                    args.amount_cents,
                    args.reason,
                    args.idempotency_key,
                ),
            )
        row = db.execute("SELECT * FROM refunds WHERE id=?", (cursor.lastrowid,)).fetchone()
        return {"refund": dict(row), "replayed": False}
