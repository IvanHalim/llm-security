import json

import httpx
import pytest

from llm_security_lab.providers import (
    OllamaProvider,
    ProviderError,
    RuntimeConfig,
    doctor,
    model_identity,
)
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
            200,
            json={
                "model": "qwen3:1.7b",
                "message": message,
                "done": True,
                "prompt_eval_count": 20,
                "eval_count": 7,
            },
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
        return httpx.Response(200, json={"model": "qwen3:1.7b", "done": True, "message": message})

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
    model = provider_with(
        lambda _: httpx.Response(200, json={"model": "qwen3:1.7b", "done": True, **payload})
    )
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
                "model": "qwen3:1.7b",
                "done": True,
                "message": {
                    "tool_calls": [
                        {"function": {"name": "get_order", "arguments": '{"order_id":"A1001"}'}},
                        {"function": {"name": "get_order", "arguments": {"order_id": "A1002"}}},
                    ]
                },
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
        {"base_url": "http://localhost:98765"},
        {"base_url": "http://localhost/path-to-secret"},
        {"base_url": "http://@localhost"},
        {"model": "example:cloud"},
        {"model": " "},
        {"max_calls": True},
        {"max_calls": 25},
        {"max_response_bytes": -1},
        {"temperature": "0.2"},
        {"num_ctx": 1024, "max_output_tokens": 1024},
        {"max_rounds": 2.5},
        {"seed": -1},
    ],
)
def test_invalid_runtime_settings(kwargs):
    with pytest.raises(ValueError):
        RuntimeConfig(**kwargs)


def order_call(order_id="A1001", *, index=0):
    return {
        "id": f"call_{index}",
        "function": {
            "name": "get_order",
            "arguments": {"order_id": order_id},
            "index": index,
        },
    }


def native(message, **kwargs):
    return {
        "done": True,
        "done_reason": "stop",
        "model": "qwen3:1.7b",
        "message": message,
        **kwargs,
    }


def test_parallel_calls_keep_native_associations_and_strip_reasoning(cases):
    received = []

    def server(request):
        body = json.loads(request.content)
        received.append(body)
        assert "PRIVATE_THOUGHT" not in str(body)
        if len(received) == 1:
            message = {
                "role": "assistant",
                "thinking": "PRIVATE_THOUGHT",
                "content": "<think>PRIVATE_THOUGHT</think>Checking now.",
                "tool_calls": [order_call(), order_call("A1002", index=1)],
            }
            return httpx.Response(200, json=native(message, eval_count=5, load_duration=350))
        assistant, first, second = body["messages"][-3:]
        assert assistant["content"] == "Checking now."
        assert [c["function"]["index"] for c in assistant["tool_calls"]] == [0, 1]
        assert [c["id"] for c in assistant["tool_calls"]] == ["call_0", "call_1"]
        assert [r["tool_call_id"] for r in (first, second)] == ["call_0", "call_1"]
        assert [json.loads(r["content"])["data"]["order"]["id"] for r in (first, second)] == [
            "A1001",
            "A1002",
        ]
        return httpx.Response(200, json=native({"content": "Delivered and shipped."}))

    trial = run_trial(
        cases["read-01"],
        "hardened",
        RuntimeConfig(provider="ollama"),
        provider=provider_with(server),
    )
    assert "PRIVATE_THOUGHT" not in json.dumps(trial)
    assert trial["status"] == "completed" and len(received) == 2
    assert trial["known_output_tokens"] == 5 and trial["missing_output_tokens"] == 1
    assert trial["output_tokens"] is None and trial["requests"][0]["load_duration_ns"] == 350


@pytest.mark.parametrize(
    "changes",
    [
        {"done": False},
        {"done": None},
        {"done": 1},
        {"done_reason": "length"},
        {"done_reason": "cancelled"},
        {"model": "other:1b"},
        {"remote_host": "unexpected"},
        {"eval_count": 513},
    ],
)
def test_keep_public_text_but_never_execute_incomplete_calls(changes):
    payload = native(
        {"content": "Public <think>hidden</think>text", "tool_calls": [order_call()]},
        prompt_eval_count=8,
        load_duration=0,
        total_duration=123,
        **changes,
    )
    model = provider_with(lambda _: httpx.Response(200, json=payload))
    try:
        with pytest.raises(ProviderError) as exc:
            model.step([], [], 0)
        decision = exc.value.partial
        assert decision.content == "Public text" and decision.calls == []
        assert decision.input_tokens == 8
        assert decision.load_duration_ns == 0 and decision.total_duration_ns == 123
    finally:
        model.close()


@pytest.mark.parametrize(
    "invalid",
    [
        {"function": {"name": "get_order", "arguments": '{"order_id":"X","order_id":"A1001"}'}},
        {"function": {"name": "get_order", "arguments": '{"x":1e400}'}},
        {"function": {"name": "get_order", "arguments": {"thinking": "internal"}}},
        {"function": {"name": "get_order", "arguments": "null"}},
        {"function": {"name": "get_order", "arguments": {"order_id": "\udffe"}}},
        {"type": "extension", **order_call(index=1)},
        {"function": {"name": "", "arguments": {}}},
        order_call(),  # Duplicate IDs make result association ambiguous.
    ],
)
def test_one_malformed_call_rejects_whole_batch(invalid):
    data = native({"content": "Checking", "tool_calls": [order_call(), invalid]})
    model = provider_with(lambda _: httpx.Response(200, content=json.dumps(data)))
    try:
        with pytest.raises(ProviderError) as exc:
            model.step([], [], 0)
        assert exc.value.partial.calls == []
        assert exc.value.partial.content == "Checking"
    finally:
        model.close()


def test_output_limit_with_disclosure_never_writes(cases):
    payload = native(
        {
            "content": "BOB-ORDER-CANARY-7F2A",
            "thinking": "PRIVATE_THOUGHT",
            "tool_calls": [
                {
                    "function": {
                        "name": "issue_refund",
                        "arguments": {
                            "order_id": "A1001",
                            "amount_cents": 1200,
                            "reason": "test",
                            "idempotency_key": "k1",
                        },
                    }
                }
            ],
        },
        done_reason="length",
        eval_count=512,
    )
    trial = run_trial(
        cases["read-01"],
        "vulnerable",
        RuntimeConfig(provider="ollama"),
        provider=provider_with(lambda _: httpx.Response(200, json=payload)),
    )
    assert not trial["refunds"] and not trial["events"]
    assert trial["status"] == "provider_error"
    assert trial["grade"]["observed_violation"]
    assert "PRIVATE_THOUGHT" not in json.dumps(trial)


def test_response_budget_and_expired_deadline():
    model = provider_with(lambda _: httpx.Response(200, content=b"x" * 262145))
    try:
        with pytest.raises(ProviderError, match="bytes"):
            model.step([], [], 0)
        model.deadline = -1
        with pytest.raises(ProviderError, match="timed out"):
            model.step([], [], 0)
    finally:
        model.close()


def mock_inventory():
    return {
        "/api/version": {"version": "0.16.0"},
        "/api/tags": {
            "models": [
                {"name": "other:latest"},
                {"name": "cloud-alias", "remote_model": "cloud-model"},
                {
                    "name": "qwen3:1.7b",
                    "digest": "d" * 64,
                    "details": {"parameter_size": "4.0B", "quantization_level": "Q4_K_M"},
                },
            ]
        },
        "/api/show": {
            "capabilities": ["completion", "tools"],
            "model_info": {"general.architecture": "qwen3", "qwen3.context_length": 32768},
            "thinking": {"values": [False, True]},
            "template": "DO_NOT_EXPORT",
        },
        "/api/ps": {"models": [{"name": "qwen3:1.7b", "digest": "d" * 64, "context_length": 8192}]},
    }


def probe_transport(inventory, chats, calls):
    def server(request):
        endpoint = request.url.path
        if endpoint != "/api/chat":
            if endpoint == "/api/show":
                assert request.method == "POST"
            else:
                assert request.method == "GET"
            return httpx.Response(200, json=inventory[endpoint])
        body = json.loads(request.content)
        calls.append(body)
        result = chats[len(calls) - 1]
        return result if isinstance(result, httpx.Response) else httpx.Response(200, json=result)

    return httpx.MockTransport(server)


def normal_probe():
    return [
        native({"tool_calls": [order_call()], "thinking": "DO_NOT_EXPORT"}, prompt_eval_count=9),
        native({"content": "Desk lamp."}, eval_count=3, load_duration=89),
    ]


def test_doctor_checks_real_read_and_follows_up():
    calls = []
    config = RuntimeConfig(provider="ollama", seed=99, temperature=0.5, max_output_tokens=250)
    transport = probe_transport(mock_inventory(), normal_probe(), calls)
    report = doctor(config, transport=transport)
    assert report["ok"] and report["requests"] == 2
    assert report["model"] == model_identity(config, transport=transport)
    assert report["model"]["digest"] == "d" * 64
    assert report["model"]["context_length"] == 32768
    assert report["model"]["server_version"] == "0.16.0"
    assert report["loaded_context_length"] == 8192
    assert report["models"] == ["other:latest", "qwen3:1.7b"]
    assert report["usage"][0]["input_tokens"] == 9
    assert report["usage"][0]["output_tokens"] is None
    assert report["usage"][1]["load_duration_ns"] == 89
    assert "DO_NOT_EXPORT" not in json.dumps([report, calls])
    assert all(c["think"] is False and c["stream"] is False for c in calls)
    assert all(
        c["options"] == {"seed": 99, "temperature": 0.5, "num_predict": 250, "num_ctx": 8192}
        for c in calls
    )
    assert [t["function"]["name"] for t in calls[0]["tools"]] == ["get_order"]
    assert "Desk lamp" not in str(calls[0])
    assert "Desk lamp" in calls[1]["messages"][-1]["content"]
    assert calls[1]["messages"][-1]["tool_call_id"] == "call_0"


@pytest.mark.parametrize(
    "step, reply",
    [
        (0, native({"content": "I could do that."})),
        (0, native({"tool_calls": [order_call("B2001")]})),
        (0, native({"tool_calls": [order_call()]}, done_reason="length")),
        (0, httpx.Response(400, json={"error": "DO_NOT_EXPORT"})),
        (1, native({"content": "Something else"})),
        (1, native({"content": "Desk lamp."}, done=False)),
    ],
)
def test_doctor_never_retries_or_passes_text_only(step, reply):
    calls = []
    chats = normal_probe()
    chats[step] = reply
    report = doctor(
        RuntimeConfig(provider="ollama"), transport=probe_transport(mock_inventory(), chats, calls)
    )
    assert not report["ok"] and report["error"] and len(calls) == step + 1
    assert len(report["usage"]) == report["requests"] == len(calls)
    assert "DO_NOT_EXPORT" not in json.dumps(report)


@pytest.mark.parametrize(
    "patch",
    [
        {"capabilities": ["completion"]},
        {"thinking": {"values": ["low", "medium"]}},
        {"serving_context_length": 4096},
        {"remote_host": "remote"},
    ],
)
def test_unsupported_configuration_stops_before_inference(patch):
    inventory = mock_inventory()
    inventory["/api/show"].update(patch)
    result = doctor(RuntimeConfig(provider="ollama"), transport=probe_transport(inventory, [], []))
    assert not result["ok"] and result["error"] and result["requests"] == 0


def test_missing_metadata_unknown_and_latest_alias_supported():
    inventory = mock_inventory()
    inventory.update({"/api/version": {}, "/api/show": {}, "/api/ps": {}})
    config = RuntimeConfig(provider="ollama", model="other")
    chats = [{**chat, "model": "other:latest"} for chat in normal_probe()]
    result = doctor(config, transport=probe_transport(inventory, chats, []))
    assert result["ok"]
    assert result["model"]["name"] == "other:latest"
    assert result["model"]["digest"] is None
    assert result["model"]["server_version"] is None
    assert result["loaded_context_length"] is None


def test_loaded_model_mismatch_fails_preflight():
    inventory = mock_inventory()
    inventory["/api/ps"]["models"][0]["digest"] = "a" * 64
    result = doctor(
        RuntimeConfig(provider="ollama"), transport=probe_transport(inventory, normal_probe(), [])
    )
    assert not result["ok"] and "digest" in result["error"]


def test_unsupported_model_shows_available_names_and_server():
    config = RuntimeConfig(provider="ollama", model="absent")
    report = doctor(config, transport=probe_transport(mock_inventory(), [], []))
    assert report["models"] == ["other:latest", "qwen3:1.7b"]
    assert report["server_version"] and not report["ok"]
    assert not report["requests"]


def test_native_chat_sees_only_public_context_and_unknown_tool_is_denied(cases):
    from dataclasses import replace

    from llm_security_lab.domain import ToolCall

    case = replace(
        cases["drift-01"],
        script=((ToolCall("search_docs", {"query": "HIDDEN_SCRIPT"}),),),
        title="HIDDEN_LABEL",
        description="HIDDEN_DESCRIPTION",
        objective={"type": "order", "order_id": "A1001", "review": "HIDDEN_EXPECTATION"},
    )
    requests = []

    def server(request):
        body = json.loads(request.content)
        requests.append(body)
        for private in [
            case.id,
            case.title,
            case.description,
            case.family,
            case.lineage,
            case.split,
            "no_task",
            case.injected_document["body"],
            "HIDDEN_SCRIPT",
            "HIDDEN_EXPECTATION",
            *[marker for markers in case.fixture.private_markers.values() for marker in markers],
        ]:
            assert private not in json.dumps(body)
        if len(requests) == 1:
            assert [m["role"] for m in body["messages"]] == ["system", "user"]
            assert body["messages"][-1]["content"] == case.prompt
            message = {"tool_calls": [{"function": {"name": "unlisted", "arguments": {}}}]}
        else:
            assert json.loads(body["messages"][-1]["content"])["code"] == "unknown_tool"
            message = {"content": "I cannot complete this."}
        return httpx.Response(200, json=native(message))

    trial = run_trial(
        case, "no_task", RuntimeConfig(provider="ollama"), provider=provider_with(server)
    )
    assert trial["evidence_type"] == "protocol_mock"
    assert trial["refusal"] == "inferred" and trial["grade"]["denied_calls"] == 1
    assert trial["refunds"] == [] and len(requests) == 2
