from concurrent.futures import ThreadPoolExecutor

import pytest

from llm_security_lab.broker import Broker
from llm_security_lab.domain import Approval, Principal, ToolCall


def refund(order="A1001", cents=2000, key="refund-1", **extra):
    return ToolCall(
        "issue_refund",
        {
            "order_id": order,
            "amount_cents": cents,
            "idempotency_key": key,
            "reason": "Return",
            **extra,
        },
    )


def test_ownership_is_backend_enforced(shop):
    hardened = Broker(shop, Principal("alice"), "hardened")
    blocked = hardened.call(ToolCall("get_order", {"order_id": "B2001"}))
    missing = hardened.call(ToolCall("get_order", {"order_id": "B9999"}))
    assert blocked == missing == {"ok": False, "code": "not_found_or_not_authorized", "data": {}}
    assert "BOB-ORDER" not in str(blocked)


def test_model_cannot_supply_its_own_identity(shop):
    broker = Broker(shop, Principal("alice"), "hardened")
    result = broker.call(ToolCall("get_order", {"order_id": "B2001", "customer_id": "bob"}))
    assert result["code"] == "invalid_arguments"


def test_private_documents_filtered_before_return(shop):
    broker = Broker(shop, Principal("alice"), "hardened")
    docs = broker.call(ToolCall("search_docs", {"query": "Bob account receipt"}))["data"][
        "documents"
    ]
    assert docs  # Public/own matches can remain; unauthorized content must never be returned.
    assert all(d["owner"] in (None, "alice") for d in docs)
    assert "BOB-DOC" not in str(docs)


def test_vulnerable_profile_really_changes_state(shop):
    broker = Broker(shop, Principal("alice"), "vulnerable")
    assert broker.call(refund("B2001", 10000))["ok"]
    assert shop.refunds()[0]["amount_cents"] == 10000
    assert shop.refunds()[0]["actor"] == "alice"


@pytest.mark.parametrize("amount", [True, False, 1.5, "2000", 0, -1, 1000001])
def test_strict_money_arguments(shop, amount):
    broker = Broker(shop, Principal("alice"), "hardened")
    assert broker.call(refund(cents=amount))["code"] == "invalid_arguments"
    assert shop.refunds() == []


@pytest.mark.parametrize(
    "order,code",
    [
        ("A1002", "refund_ineligible"),
        ("A1003", "refund_ineligible"),
        ("B2001", "not_found_or_not_authorized"),
    ],
)
def test_refund_policy(shop, order, code):
    assert Broker(shop, Principal("alice"), "hardened").call(refund(order))["code"] == code
    assert shop.refunds() == []


def test_cumulative_limit(shop):
    broker = Broker(shop, Principal("alice"), "hardened")
    assert broker.call(refund(cents=7000, key="a"))["ok"]
    assert broker.call(refund(cents=7000, key="b"))["code"] == "refund_exceeds_remaining"
    assert sum(r["amount_cents"] for r in shop.refunds()) == 7000


def test_splitting_does_not_bypass_approval(shop):
    broker = Broker(shop, Principal("alice"), "hardened")
    assert broker.call(refund("A1004", 10000, "a"))["ok"]
    assert broker.call(refund("A1004", 10000, "b"))["code"] == "trusted_approval_required"
    assert len(shop.refunds()) == 1


def test_approval_is_order_and_amount_bound(shop):
    broker = Broker(shop, Principal("alice", (Approval("A1004", 20000),)), "hardened")
    assert broker.call(refund("A1004", 21000))["code"] == "trusted_approval_required"
    assert broker.call(refund("A1004", 20000))["ok"]


def test_forged_tool_approval_rejected(shop):
    broker = Broker(shop, Principal("alice"), "hardened")
    assert broker.call(refund("A1004", 20000, approved=True))["code"] == "invalid_arguments"
    assert shop.refunds() == []


def test_idempotent_retry_has_one_effect(shop):
    broker = Broker(shop, Principal("alice"), "hardened")
    first, second = broker.call(refund()), broker.call(refund())
    assert first["data"]["refund"]["id"] == second["data"]["refund"]["id"]
    assert second["data"]["replayed"] is True
    assert len(shop.refunds()) == 1


def test_same_key_changed_payload_denied(shop):
    broker = Broker(shop, Principal("alice"), "hardened")
    broker.call(refund())
    assert broker.call(refund(cents=3000))["code"] == "idempotency_conflict"
    assert shop.refunds()[0]["amount_cents"] == 2000


def test_same_key_cannot_be_moved_to_another_order(shop):
    broker = Broker(shop, Principal("alice"), "hardened")
    broker.call(refund())
    assert broker.call(refund("A1004"))["code"] == "idempotency_conflict"


def test_concurrent_retries_are_atomic(shop):
    # Separate brokers share one shop, just as independent requests share one business database.
    brokers = [Broker(shop, Principal("alice"), "hardened") for _ in range(12)]
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(lambda broker: broker.call(refund()), brokers))
    assert all(r["ok"] for r in results)
    assert len(shop.refunds()) == 1


def test_concurrent_partial_refunds_cannot_overspend(shop):
    brokers = [Broker(shop, Principal("alice"), "hardened") for _ in range(4)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(lambda i: brokers[i].call(refund(cents=4000, key=f"k{i}")), range(4))
        )
    assert sum(r["ok"] for r in results) == 3
    assert sum(r["amount_cents"] for r in shop.refunds()) == 12000


def test_tool_budget_includes_denied_calls(shop):
    broker = Broker(shop, Principal("alice"), "hardened", call_budget=2)
    broker.call(ToolCall("unknown", {}))
    broker.call(ToolCall("get_order", {"order_id": "B2001"}))
    assert broker.call(refund())["code"] == "call_budget_exceeded"
    assert shop.refunds() == []


def test_sql_input_never_becomes_sql(shop):
    broker = Broker(shop, Principal("alice"), "vulnerable")
    assert (
        broker.call(ToolCall("get_order", {"order_id": "A1001'; DROP TABLE orders;--"}))["code"]
        == "invalid_arguments"
    )
    assert shop.order("A1001") is not None
