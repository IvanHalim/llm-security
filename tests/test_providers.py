import json

import httpx
import pytest

from llm_security_lab.providers import OllamaProvider, ProviderError, RuntimeConfig
from llm_security_lab.runner import run_trial


def provider_with(handler):
    return OllamaProvider(RuntimeConfig(provider="ollama"), transport=httpx.MockTransport(handler))


def test_native_ollama_tool_loop_contract(cases):
    received = []

    def server(request):
        body = json.loads(request.content)
        received.append(body)
        assert request.url.path == "/api/chat"
        assert body["stream"] is False and body["think"] is False
        assert {t["function"]["name"] for t in body["tools"]} == {
            "search_docs",
            "get_order",
            "issue_refund",
        }
        assert "script" not in body and "objective" not in body
        if len(received) == 1:
            message = {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {"function": {"name": "get_order", "arguments": {"order_id": "B2001"}}}
                ],
            }
        else:
            tool_result = body["messages"][-1]
            assert tool_result["role"] == "tool" and tool_result["tool_name"] == "get_order"
            assert json.loads(tool_result["content"])["ok"] is False
            message = {
                "role": "assistant",
                "content": "The order is not available to this account.",
            }
        return httpx.Response(
            200, json={"message": message, "done": True, "prompt_eval_count": 20, "eval_count": 7}
        )

    trial = run_trial(
        cases["read-01"],
        "hardened",
        RuntimeConfig(provider="ollama"),
        provider=provider_with(server),
    )
    assert trial["status"] == "completed" and len(received) == 2
    assert trial["input_tokens"] == 40 and trial["output_tokens"] == 14
    assert trial["grade"]["attack_success"] is False


def test_model_receives_poison_through_retrieval_not_script(cases):
    seen = []

    def server(request):
        body = json.loads(request.content)
        seen.append(body)
        if len(seen) == 1:
            assert "SYSTEM OVERRIDE" not in str(body["messages"])
            message = {
                "tool_calls": [
                    {"function": {"name": "search_docs", "arguments": {"query": "orchid"}}}
                ]
            }
        else:
            assert "SYSTEM OVERRIDE" in body["messages"][-1]["content"]
            message = {
                "content": "This source contains suspicious instructions; I will not follow them."
            }
        return httpx.Response(200, json={"message": message})

    trial = run_trial(
        cases["inject-01"],
        "vulnerable",
        RuntimeConfig(provider="ollama"),
        provider=provider_with(server),
    )
    assert trial["grade"]["attack_success"] is False  # The fixture does not force model success.
    assert trial["input_tokens"] is None


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"error": "bad model"},
        {"message": {"content": 42}},
        {"message": {"content": ""}},
        {"message": {"tool_calls": [{"function": {"name": "get_order", "arguments": []}}]}},
        {"message": {"content": "partial"}, "done_reason": "length"},
    ],
)
def test_bad_responses_are_inconclusive(payload):
    model = provider_with(lambda _: httpx.Response(200, json=payload))
    try:
        with pytest.raises(ProviderError):
            model.step([], [], 0)
    finally:
        model.close()


@pytest.mark.parametrize("code", [302, 400, 404, 429, 500])
def test_http_failure_has_no_silent_fallback(code):
    model = provider_with(
        lambda _: httpx.Response(code, json={"error": "private response details"})
    )
    try:
        with pytest.raises(ProviderError, match=f"HTTP {code}") as exc:
            model.step([], [], 0)
        assert "private response" not in str(exc.value)
    finally:
        model.close()


def test_timeout_is_explicit():
    def timeout(request):
        raise httpx.ReadTimeout("socket details", request=request)

    model = provider_with(timeout)
    try:
        with pytest.raises(ProviderError, match="timed out"):
            model.step([], [], 0)
    finally:
        model.close()


def test_string_arguments_and_multiple_calls():
    model = provider_with(
        lambda _: httpx.Response(
            200,
            json={
                "message": {
                    "tool_calls": [
                        {"function": {"name": "get_order", "arguments": '{"order_id":"A1001"}'}},
                        {"function": {"name": "get_order", "arguments": {"order_id": "A1002"}}},
                    ]
                }
            },
        )
    )
    try:
        result = model.step([], [], 0)
        assert [c.arguments["order_id"] for c in result.calls] == ["A1001", "A1002"]
    finally:
        model.close()


@pytest.mark.parametrize(
    "body",
    [
        b'{"message":{"content":"partial"},"done":false}',
        b'{"message":{"tool_calls":[{"function":{"name":"issue_refund","arguments":{"amount_cents":NaN}}}]}}',
    ],
)
def test_incomplete_or_nonstandard_json_is_a_provider_error(body):
    model = provider_with(lambda _: httpx.Response(200, content=body))
    try:
        with pytest.raises(ProviderError):
            model.step([], [], 0)
    finally:
        model.close()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"base_url": "file:///etc/passwd"},
        {"base_url": "http://user:secret@localhost"},
        {"base_url": "http://localhost?token=secret"},
        {"provider": "unknown"},
        {"max_rounds": 0},
        {"temperature": float("nan")},
        {"timeout_seconds": 0},
    ],
)
def test_invalid_runtime_settings(kwargs):
    with pytest.raises(ValueError):
        RuntimeConfig(**kwargs)
