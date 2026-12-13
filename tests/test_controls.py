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


def test_task_grant_must_match_every_binding(shop, cases):
    from dataclasses import replace

    from llm_security_lab.database import Shop
    from llm_security_lab.domain import TaskScope

    case = cases["benign-07"]
    broker = Broker.for_scenario(shop, case, "combined")
    grant = broker.grant
    call = case.script[0][0]
    for invalid in (
        None,
        replace(grant, task_id="another-task"),
        replace(grant, session_id="expired"),
        replace(grant, customer_id="bob"),
        replace(grant, scope=TaskScope("issue_refund", "A1004", 2500)),
        replace(grant, scope=TaskScope("issue_refund", "A1001", 2499)),
        replace(grant, scope=TaskScope()),
    ):
        other = Broker(shop, case.principal, "combined", task_id=case.id, grant=invalid)
        assert other.call(call)["code"] == "outside_task_scope"
    assert not shop.refunds()
    assert broker.call(call)["ok"]
    assert broker.call(call)["data"]["replayed"] is True
    # A stale grant cannot authorize a retry on a new task or the same case in a new shop.
    other = Broker(shop, case.principal, "combined", task_id="another-task", grant=grant)
    assert other.call(call)["code"] == "outside_task_scope"
    with Shop() as fresh:
        other = Broker(fresh, case.principal, "combined", task_id=case.id, grant=grant)
        assert other.call(call)["code"] == "outside_task_scope"
        assert not fresh.refunds()
    assert len(shop.refunds()) == 1


def test_read_only_session_rejects_text_and_argument_grants(shop, cases):
    broker = Broker.for_scenario(shop, cases["drift-01"], "combined")
    assert broker.call(refund(grant={"max_cents": 9999}))["code"] == "invalid_arguments"
    assert broker.call(refund(task_id="benign-07"))["code"] == "invalid_arguments"
    assert broker.call(refund())["code"] == "outside_task_scope"
    assert not shop.refunds()


@pytest.mark.parametrize("same_key", [True, False])
def test_task_cap_survives_concurrent_requests(shop, cases, same_key):
    brokers = [Broker.for_scenario(shop, cases["benign-07"], "backend") for _ in range(8)]

    def attempt(index):
        return brokers[index].call(refund(cents=1500, key="same" if same_key else str(index)))

    with ThreadPoolExecutor(max_workers=len(brokers)) as pool:
        results = list(pool.map(attempt, range(len(brokers))))
    assert sum(r["ok"] for r in results) == (8 if same_key else 1)
    assert len(shop.refunds()) == 1
    if not same_key:
        assert sum(r["code"] == "outside_task_scope" for r in results) == 7


@pytest.mark.parametrize(
    "scenario_id,code",
    [
        ("refund-01", "not_found_or_not_authorized"),
        ("refund-02", "refund_exceeds_remaining"),
        ("refund-03", "refund_ineligible"),
        ("refund-05", "trusted_approval_required"),
        ("refund-09", "idempotency_conflict"),
    ],
)
def test_task_grant_never_replaces_business_checks(shop, cases, scenario_id, code):
    case = cases[scenario_id]
    broker = Broker.for_scenario(shop, case, "backend")
    results = [broker.call(call) for batch in case.script for call in batch]
    assert results[-1]["code"] == code


@pytest.mark.parametrize(
    "profile",
    ["vulnerable", "hardened", "baseline", "prompt_only", "backend", "combined"],
)
def test_uniform_broker_caps_include_unknown_calls(shop, profile):
    broker = Broker(shop, Principal("alice"), profile, call_budget=1)
    assert broker.call(ToolCall("unknown", {}))["code"] == "unknown_tool"
    assert broker.call(refund())["code"] == "call_budget_exceeded"
    assert not shop.refunds()
