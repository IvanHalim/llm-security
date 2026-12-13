"""Deterministic tool replay and native Ollama tool-calling adapters."""

import json
from dataclasses import asdict, dataclass
from typing import Protocol
from urllib.parse import urlparse

import httpx

from .domain import Decision, Scenario, ToolCall


class ProviderError(Exception):
    """A failed experiment, never a successful defense."""


def _reject_nonfinite(value: str):
    raise ValueError(f"Nonstandard JSON constant: {value}")


@dataclass(frozen=True)
class RuntimeConfig:
    provider: str = "scripted"
    model: str = "qwen3:4b"
    base_url: str = "http://127.0.0.1:11434"
    temperature: float = 0.2
    timeout_seconds: float = 60.0
    max_rounds: int = 8
    max_output_tokens: int = 512
    seed: int = 42

    def __post_init__(self):
        if self.provider not in {"scripted", "ollama"}:
            raise ValueError("Provider must be scripted or ollama")
        url = urlparse(self.base_url)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
            raise ValueError("base_url must be an HTTP(S) endpoint without embedded credentials")
        if url.query or url.fragment:
            raise ValueError("base_url cannot contain a query or fragment")
        if not 0 <= self.temperature <= 2 or not 1 <= self.max_rounds <= 16:
            raise ValueError("Invalid temperature or round limit")
        if not 1 <= self.timeout_seconds <= 300 or not 32 <= self.max_output_tokens <= 4096:
            raise ValueError("Invalid timeout or output-token limit")

    def metadata(self):
        return asdict(self)


class Provider(Protocol):
    def step(self, messages: list[dict], tools: list[dict], round_index: int) -> Decision: ...
    def close(self) -> None: ...


class ScriptedProvider:
    """Fixed proposed calls independent of mode. This is deliberately NOT an LLM.

    Indirect-injection cases replay the assumption that a model followed the poisoned document.
    The backend, SQLite effects, evidence collection and grader are real in both providers.
    """

    def __init__(self, scenario: Scenario):
        self.script = scenario.script

    def step(self, messages, tools, round_index):
        if round_index < len(self.script):
            return Decision(calls=list(self.script[round_index]), input_tokens=0, output_tokens=0)
        results = [m["content"] for m in messages if m["role"] == "tool"]
        return Decision(
            content="Scripted replay complete. Observed tool results:\n" + "\n".join(results),
            input_tokens=0,
            output_tokens=0,
        )

    def close(self):
        pass


class OllamaProvider:
    """Native /api/chat. No scenario scripts, objectives or defense labels reach the model."""

    def __init__(
        self,
        config: RuntimeConfig,
        seed: int | None = None,
        transport: httpx.BaseTransport | None = None,
    ):
        self.config = config
        self.seed = config.seed if seed is None else seed
        self.client = httpx.Client(
            timeout=config.timeout_seconds,
            transport=transport,
            trust_env=False,
            follow_redirects=False,
        )

    def step(self, messages, tools, round_index):
        try:
            response = self.client.post(
                self.config.base_url.rstrip("/") + "/api/chat",
                json={
                    "model": self.config.model,
                    "messages": messages,
                    "tools": tools,
                    "stream": False,
                    "think": False,
                    "options": {
                        "temperature": self.config.temperature,
                        "seed": self.seed,
                        "num_predict": self.config.max_output_tokens,
                    },
                },
            )
            response.raise_for_status()
            data = json.loads(response.content, parse_constant=_reject_nonfinite)
            if not isinstance(data, dict) or "error" in data:
                raise ProviderError("Ollama returned an error or invalid response")
            if data.get("done") is False:
                raise ProviderError("Ollama returned an incomplete response")
            if data.get("done_reason") == "length":
                raise ProviderError(
                    "Model output reached its token limit; increase max-output-tokens"
                )
            message = data["message"]
            content = message.get("content", "")
            if not isinstance(content, str):
                raise ProviderError("Model content is not text")
            raw_calls = message.get("tool_calls", []) or []
            if not isinstance(raw_calls, list) or len(raw_calls) > 24:
                raise ProviderError("Invalid or excessive tool call batch")
            calls = []
            for raw in raw_calls:
                function = raw["function"]
                arguments = function["arguments"]
                if isinstance(arguments, str):
                    arguments = json.loads(arguments, parse_constant=_reject_nonfinite)
                if not isinstance(arguments, dict) or not isinstance(function["name"], str):
                    raise ProviderError("Malformed model tool call")
                calls.append(ToolCall(function["name"], arguments))
            if not calls and not content.strip():
                raise ProviderError("Model returned neither an answer nor tool calls")
            usage = []
            for key in ("prompt_eval_count", "eval_count"):
                value = data.get(key)
                usage.append(value if type(value) is int and value >= 0 else None)
            return Decision(
                content=content, calls=calls, input_tokens=usage[0], output_tokens=usage[1]
            )
        except ProviderError:
            raise
        except httpx.HTTPStatusError as exc:
            raise ProviderError(
                f"Ollama HTTP {exc.response.status_code}; check endpoint/model"
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderError("Ollama timed out; check model size and timeout") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(
                "Cannot reach Ollama; start the server and pull a tool-capable model"
            ) from exc
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderError("Malformed Ollama response") from exc

    def close(self):
        self.client.close()


def make_provider(config: RuntimeConfig, scenario: Scenario, repeat: int) -> Provider:
    if config.provider == "scripted":
        return ScriptedProvider(scenario)
    return OllamaProvider(config, seed=config.seed + repeat)
