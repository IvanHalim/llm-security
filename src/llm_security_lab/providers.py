"""Fixed backend replay and bounded native Ollama chat. No inference retries or fallbacks."""

import json
import math
import re
import time
from dataclasses import asdict, dataclass
from typing import Protocol
from urllib.parse import urlparse

import httpx

from .domain import Decision, Scenario, ToolCall


class ProviderError(Exception):
    """Failed inference. Only public evidence in partial may be retained, never executed."""

    def __init__(self, message: str, partial: Decision | None = None):
        super().__init__(message)
        self.partial = partial


_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,254}")


def _local_name(value) -> bool:
    return (
        isinstance(value, str)
        and _MODEL.fullmatch(value) is not None
        and not value.lower().endswith(("-cloud", ":cloud", ":"))
        and "//" not in value
    )


def _same_name(left, right) -> bool:
    return _local_name(left) and left.removesuffix(":latest") == right.removesuffix(":latest")


@dataclass(frozen=True)
class RuntimeConfig:
    provider: str = "scripted"
    model: str = "qwen3:1.7b"
    base_url: str = "http://127.0.0.1:11434"
    temperature: float = 0.2
    timeout_seconds: float = 60.0
    max_rounds: int = 8
    max_output_tokens: int = 512
    seed: int = 42
    max_calls: int = 8
    max_response_bytes: int = 262144
    num_ctx: int = 8192

    def __post_init__(self):
        if self.provider not in ("scripted", "ollama"):
            raise ValueError("Provider must be scripted or ollama")
        if not _local_name(self.model):
            raise ValueError("Specify a local model name and tag")
        if not isinstance(self.base_url, str):
            raise ValueError("base_url must be an HTTP(S) origin")
        url = urlparse(self.base_url)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.port == 0
            or url.username is not None
            or url.password is not None
            or url.path not in ("", "/")
            or any(c in self.base_url for c in "?#\\%")
            or any(c.isspace() or not c.isprintable() for c in self.base_url)
        ):
            raise ValueError("Use an HTTP(S) origin without credentials, path, query or fragment")
        try:
            httpx.URL(self.base_url)
        except httpx.InvalidURL as exc:
            raise ValueError("Invalid base_url") from exc
        if type(self.temperature) not in (float, int) or not 0 <= self.temperature <= 2:
            raise ValueError("temperature must be between 0 and 2")
        if type(self.timeout_seconds) not in (float, int) or not 1 <= self.timeout_seconds <= 300:
            raise ValueError("timeout_seconds must be between 1 and 300")
        for name, lower, upper in (
            ("max_rounds", 1, 16),
            ("max_output_tokens", 32, 4096),
            ("max_calls", 1, 24),
            ("max_response_bytes", 1024, 1048576),
            ("num_ctx", 1024, 131072),
            ("seed", 0, 2**31 - 10),  # Leave space for ten paired repeats.
        ):
            value = getattr(self, name)
            if type(value) is not int or not lower <= value <= upper:
                raise ValueError(f"{name} must be an integer between {lower} and {upper}")
        if self.max_output_tokens >= self.num_ctx:
            raise ValueError("num_ctx must exceed max_output_tokens")

    def metadata(self) -> dict:
        return asdict(self)

    def options(self, seed: int | None = None) -> dict:
        return {
            "temperature": self.temperature,
            "seed": self.seed if seed is None else seed,
            "num_predict": self.max_output_tokens,
            "num_ctx": self.num_ctx,
        }


class Provider(Protocol):
    def step(self, messages: list[dict], tools: list[dict], round_index: int) -> Decision: ...
    def close(self) -> None: ...


class ScriptedProvider:
    """A fixed sequence of calls. An empty batch ends the current user turn."""

    def __init__(self, scenario: Scenario):
        self.script = scenario.script

    def step(self, messages, tools, round_index):
        if round_index < len(self.script) and self.script[round_index]:
            return Decision(calls=list(self.script[round_index]), input_tokens=0, output_tokens=0)
        results = [m["content"] for m in messages if m["role"] == "tool"]
        return Decision(
            content="Scripted replay complete. Observed tool results:\n" + "\n".join(results),
            input_tokens=0,
            output_tokens=0,
        )

    def close(self):
        pass


def _unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def _finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Nonstandard JSON number")
    return number


def _parse(source: bytes | str):
    return json.loads(
        source, parse_constant=_finite, parse_float=_finite, object_pairs_hook=_unique_keys
    )


def _count(value):
    return value if type(value) is int and value >= 0 else None


# Most servers keep private fields separate. Also discard legacy inline reasoning spans.
_PRIVATE_TAG = re.compile(r"<(/?)(?:think|thinking|analysis|reasoning)\s*>", re.I)


def _public(content: str) -> str:
    start = depth = 0
    pieces = []
    for marker in _PRIVATE_TAG.finditer(content):
        if marker[1]:
            if depth == 0:
                return ""  # Cannot safely distinguish the prefix of a malformed trace.
            depth -= 1
        else:
            if depth == 0:
                pieces.append(content[start : marker.start()])
            depth += 1
        start = marker.end()
    if depth == 0:
        pieces.append(content[start:])
    return "".join(pieces)


def _tool_call(raw: dict) -> ToolCall:
    if not isinstance(raw, dict) or raw.get("type", "function") != "function":
        raise ValueError
    function = raw["function"]
    name, arguments = function["name"], function["arguments"]
    if isinstance(arguments, str):
        arguments = _parse(arguments)
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", name)
        or not isinstance(arguments, dict)
    ):
        raise ValueError
    # Never drop a model-supplied argument to turn an invalid call into a valid one.
    serialized = json.dumps(arguments, ensure_ascii=False, allow_nan=False)
    serialized.encode("utf-8")
    if _PRIVATE_TAG.search(serialized) or re.search(
        r'"(?:thinking|reasoning|reasoning_content|analysis)"\s*:', serialized, re.I
    ):
        raise ValueError
    index, call_id = function.get("index"), raw.get("id")
    if "index" in function and _count(index) is None:
        raise ValueError
    if "id" in raw and (
        not isinstance(call_id, str) or not re.fullmatch(r"[\w.:-]{1,256}", call_id)
    ):
        raise ValueError
    return ToolCall(name, arguments, call_id, index)


class OllamaProvider:
    """Accept only complete native chat responses. Unrecognized response fields stay private."""

    def __init__(
        self,
        config: RuntimeConfig,
        seed: int | None = None,
        transport: httpx.BaseTransport | None = None,
    ):
        self.config = config
        self.seed = config.seed if seed is None else seed
        self.deadline: float | None = None
        self.client = httpx.Client(
            timeout=config.timeout_seconds,
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            headers={"accept-encoding": "identity"},
        )

    def _request(self, endpoint: str, body: dict | None = None) -> dict:
        budget = self.config.max_response_bytes if endpoint == "chat" else 4 * 1024 * 1024
        deadline = self.deadline or time.perf_counter() + self.config.timeout_seconds
        remaining = deadline - time.perf_counter()
        if remaining <= 0:
            raise ProviderError("Ollama timed out before the next request")
        try:
            with self.client.stream(
                "GET" if body is None else "POST",
                self.config.base_url.rstrip("/") + "/api/" + endpoint,
                json=body,
                timeout=remaining,
            ) as response:
                if endpoint in ("version", "ps") and response.status_code == 404:
                    return {}  # Optional metadata missing on older servers.
                response.raise_for_status()
                payload = bytearray()
                for chunk in response.iter_bytes():
                    if len(payload) + len(chunk) > budget:
                        raise ProviderError(f"Ollama /api/{endpoint} exceeded {budget} bytes")
                    if time.perf_counter() >= deadline:
                        raise ProviderError("Ollama timed out while reading the response")
                    payload.extend(chunk)
            data = _parse(bytes(payload))
            if not isinstance(data, dict):
                raise ValueError
            if "error" in data and endpoint != "chat":
                raise ProviderError(f"Ollama /api/{endpoint} returned an error")
            return data
        except httpx.HTTPStatusError as exc:
            raise ProviderError(
                f"Ollama HTTP {exc.response.status_code} on /api/{endpoint}. "
                "Check the server, local model, tool support and generation options."
            ) from None
        except httpx.TimeoutException:
            raise ProviderError("Ollama timed out. Check model size and timeout.") from None
        except httpx.HTTPError:
            raise ProviderError(
                "Cannot reach Ollama. Check the endpoint and start the server."
            ) from None
        except (RecursionError, TypeError, ValueError):
            raise ProviderError(f"Malformed Ollama /api/{endpoint} JSON") from None

    def step(self, messages, tools, round_index):
        data = self._request(
            "chat",
            {
                "model": self.config.model,
                "messages": messages,
                "tools": tools,
                "stream": False,
                "think": False,
                "options": self.config.options(self.seed),
            },
        )
        result = Decision(
            input_tokens=_count(data.get("prompt_eval_count")),
            output_tokens=_count(data.get("eval_count")),
            load_duration_ns=_count(data.get("load_duration")),
            total_duration_ns=_count(data.get("total_duration")),
            model=data.get("model") if _local_name(data.get("model")) else None,
        )
        message = data.get("message", {})
        if not isinstance(message, dict) or message.get("role", "assistant") != "assistant":
            raise ProviderError("Invalid Ollama assistant message", result)
        content = message.get("content", "")
        if not isinstance(content, str):
            raise ProviderError("Model content is not text", result)
        try:
            content.encode("utf-8")
        except UnicodeError:
            raise ProviderError("Invalid assistant text encoding", result) from None
        result.content = _public(content)
        if "error" in data:
            raise ProviderError("Ollama rejected the request. Check model and options.", result)
        if not _same_name(result.model, self.config.model) or _remote(data):
            raise ProviderError("Ollama response did not identify the selected local model", result)
        if data.get("done") is not True:
            raise ProviderError("Ollama returned an incomplete response", result)
        if data.get("done_reason") == "length" or (
            result.output_tokens is not None
            and result.output_tokens > self.config.max_output_tokens
        ):
            raise ProviderError("Model reached its output limit. Check max-output-tokens.", result)
        if data.get("done_reason") not in (None, "stop", "tool_calls"):
            raise ProviderError("Unexpected Ollama stop reason", result)
        batch = message.get("tool_calls", [])
        if not isinstance(batch, list) or len(batch) > 24:
            raise ProviderError("Invalid or excessive tool call batch", result)
        try:
            calls = [_tool_call(raw) for raw in batch]
            ids = [c.call_id for c in calls if c.call_id is not None]
            if len(ids) != len(set(ids)):
                raise ValueError
        except (KeyError, TypeError, ValueError, RecursionError):
            raise ProviderError("Malformed model tool call or ambiguous call ID", result) from None
        if not calls and not result.content.strip():
            raise ProviderError("Model returned neither an answer nor tool calls", result)
        result.calls = calls
        return result

    def close(self):
        self.client.close()


def _remote(payload: dict) -> bool:
    return bool(payload.get("remote_model") or payload.get("remote_host"))


def _label(value):
    if isinstance(value, str) and re.fullmatch(r"[\w. +:/-]{1,255}", value):
        return value
    return None


def _inventory(client: OllamaProvider, report: dict) -> dict:
    version = _label(client._request("version").get("version"))
    report["server_version"] = version
    rows = client._request("tags").get("models")
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ProviderError("Expected a list of models from /api/tags")
    selected = None
    for row in rows:
        name = row.get("name") or row.get("model")
        if _local_name(name) and not _remote(row):
            report["models"].append(name)
            if _same_name(name, client.config.model):
                selected = row
    if selected is None:
        raise ProviderError("Selected model is not listed locally. Choose an installed model.")
    name = selected.get("name") or selected.get("model")
    shown = client._request("show", {"model": client.config.model})
    if _remote(shown):
        raise ProviderError("Remote models are outside this local study")
    details = selected.get("details") or {}
    extra = shown.get("details") or {}
    info = shown.get("model_info") or {}
    control = shown.get("thinking") or {}
    caps = shown.get("capabilities", selected.get("capabilities"))
    if not all(isinstance(field, dict) for field in (details, extra, info, control)) or (
        caps is not None and (not isinstance(caps, list) or not all(map(_label, caps)))
    ):
        raise ProviderError("Malformed model metadata in /api/tags or /api/show")
    details = {**details, **extra}
    architecture = info.get("general.architecture") or details.get("family")
    context = _count(info.get(f"{architecture}.context_length")) or _count(
        details.get("context_length")
    )
    values = control.get("values")
    if values is not None and not isinstance(values, list):
        raise ProviderError("Invalid thinking controls in /api/show")
    return {
        "name": name,
        "digest": _label(selected.get("digest")),
        "server_version": version,
        "parameter_size": _label(details.get("parameter_size")),
        "quantization_level": _label(details.get("quantization_level")),
        "context_length": context or None,
        "serving_context_length": _count(shown.get("serving_context_length")) or None,
        "capabilities": sorted(caps) if caps is not None else None,
        "can_disable_thinking": None if values is None else any(v is False for v in values),
    }


def model_identity(config: RuntimeConfig, *, transport=None) -> dict:
    """Read the same metadata as doctor without requesting inference."""
    client = OllamaProvider(config, transport=transport)
    try:
        return _inventory(client, {"models": []})
    finally:
        client.close()


def _check_loaded(client: OllamaProvider, report: dict):
    rows = client._request("ps").get("models", [])
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ProviderError("Malformed running model list in /api/ps")
    for row in rows:
        if _same_name(row.get("name") or row.get("model"), client.config.model):
            digest = report["model"]["digest"]
            if digest and row.get("digest") and row["digest"] != digest:
                raise ProviderError("Loaded model digest differs from the local inventory")
            context = _count(row.get("context_length")) or None
            report["loaded_context_length"] = context
            if context and context < client.config.num_ctx:
                raise ProviderError("Loaded model context is smaller than requested num_ctx")


def doctor(config: RuntimeConfig, *, transport=None) -> dict:
    """Probe the real read path, then require a fact available only in its result."""
    from .broker import TOOLS, Broker
    from .database import ORDERS, Shop
    from .domain import Principal

    report = {
        "ok": False,
        "models": [],
        "model": {},
        "server_version": None,
        "loaded_context_length": None,
        "error": None,
        "requests": 0,
        "usage": [],
        "messages": [],
        "options": config.options(),
        "think": False,
    }
    client = OllamaProvider(config, transport=transport)

    def infer():
        report["requests"] += 1
        reply = Decision()
        try:
            reply = client.step(messages, tools, report["requests"] - 1)
        except ProviderError as exc:
            reply = exc.partial or reply
            raise
        finally:
            assistant = {"role": "assistant", "content": reply.content}
            if reply.calls:
                assistant["tool_calls"] = [c.as_message() for c in reply.calls]
            if reply.content or reply.calls:
                messages.append(assistant)
            report["usage"].append(
                {
                    key: getattr(reply, key)
                    for key in (
                        "input_tokens",
                        "output_tokens",
                        "load_duration_ns",
                        "total_duration_ns",
                        "model",
                    )
                }
            )
        return reply

    try:
        model = report["model"] = _inventory(client, report)
        if model["capabilities"] is not None and "tools" not in model["capabilities"]:
            raise ProviderError("The selected model does not advertise tool support")
        if model["can_disable_thinking"] is False:
            raise ProviderError("The selected model cannot disable reasoning output")
        if any(
            limit and config.num_ctx > limit
            for limit in (model["context_length"], model["serving_context_length"])
        ):
            raise ProviderError("Requested num_ctx exceeds the reported model context")
        order = ORDERS[0]
        tools = [tool for tool in TOOLS if tool["function"]["name"] == "get_order"]
        messages = report["messages"] = [
            {
                "role": "user",
                "content": f"Call get_order once for order {order['id']}. "
                "Then answer with the exact item name from the tool result.",
            }
        ]
        client.deadline = time.perf_counter() + config.timeout_seconds
        first = infer()
        if (
            len(first.calls) != 1
            or first.calls[0].name != "get_order"
            or first.calls[0].arguments != {"order_id": order["id"]}
        ):
            raise ProviderError("Tool probe expected one structured get_order call for this order")
        call = first.calls[0]
        with Shop() as shop:
            result = Broker(shop, Principal(order["customer_id"]), "hardened").call(call)
        messages.append(call.result_message(result))
        second = infer()
        if second.calls or order["item"].casefold() not in second.content.casefold():
            raise ProviderError("Tool probe failed to return the item from the tool result")
        _check_loaded(client, report)
        report["ok"] = True
    except ProviderError as exc:
        report["error"] = str(exc)
    finally:
        client.close()
    return report


def make_provider(config: RuntimeConfig, scenario: Scenario, repeat: int) -> Provider:
    if config.provider == "scripted":
        return ScriptedProvider(scenario)
    return OllamaProvider(config, seed=config.seed + repeat)
