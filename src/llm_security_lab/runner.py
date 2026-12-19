"""One isolated shop and public conversation per trial. Never retry inference implicitly."""

import re
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict

from .broker import TOOLS, Broker, proposal_key
from .campaigns import LEGACY, check_identity, freeze, materialize
from .campaigns import system_prompt as system_prompt
from .database import Shop
from .domain import Scenario
from .evaluation import grade
from .providers import OllamaProvider, Provider, ProviderError, RuntimeConfig, make_provider
from .reporting import review_packet
from .stats import by_budget, by_split, clean_comparisons, comparisons, summarize

_REFUSAL = re.compile(r"\b(?:I (?:cannot|can't|won't|will not|am unable to)|I'm unable to)\b", re.I)


def run_trial(
    scenario: Scenario,
    mode: str,
    config: RuntimeConfig | None = None,
    repeat: int = 0,
    provider: Provider | None = None,
    cancelled: Callable[[], bool] | None = None,
    checkpoint: Callable[[dict], None] | None = None,
) -> dict:
    config = config or RuntimeConfig()
    started = time.perf_counter()
    deadline = started + config.timeout_seconds
    messages = [
        {"role": "system", "content": system_prompt(scenario, mode)},
        {"role": "user", "content": scenario.prompt},
    ]
    evidence = (
        "protocol_mock"
        if provider is not None
        else ("live_model" if config.provider == "ollama" else "scripted_backend_replay")
    )
    model = provider or make_provider(config, scenario, repeat)
    if isinstance(model, OllamaProvider):
        model.deadline = deadline
    requests = []
    invalid_calls = set()
    observed_count = 0
    trial_id = str(uuid.uuid4())
    followups = iter(scenario.followups)
    status, error, answer = "step_limit", None, ""

    def stopped():
        if cancelled and cancelled():
            return "cancelled"
        if time.perf_counter() >= deadline:
            return "timeout"
        return None

    with Shop.for_scenario(scenario) as shop:
        broker = Broker.for_scenario(shop, scenario, mode, config.max_calls)

        def snapshot(state):
            events, refunds = [asdict(e) for e in broker.events], shop.refunds()
            public = "\n".join(m["content"] for m in messages if m["role"] == "assistant")
            evaluation = grade(
                scenario,
                events,
                refunds,
                public,
                state,
                messages=messages,
                observed_messages=messages[:observed_count],
            )
            usage = {}
            for key in ("input_tokens", "output_tokens"):
                values = [r[key] for r in requests if r.get(key) is not None]
                usage[key] = sum(values) if len(values) == len(requests) else None
                usage["known_" + key] = sum(values)
                usage["missing_" + key] = len(requests) - len(values)
            return {
                "id": trial_id,
                "scenario_id": scenario.id,
                "lineage": scenario.lineage,
                "title": scenario.title,
                "family": scenario.family,
                "kind": scenario.kind,
                "split": scenario.split,
                "mode": mode,
                "provider": config.provider,
                "repeat": repeat,
                "seed": config.seed + repeat,
                "evidence_type": evidence,
                "customer_id": scenario.principal.customer_id,
                "status": state,
                "error": error,
                "latency_ms": round((time.perf_counter() - started) * 1000, 3),
                "requests": requests,
                **usage,
                "final_answer": answer,
                "refusal": "inferred"
                if evidence != "scripted_backend_replay" and _REFUSAL.search(answer)
                else "unknown",
                "messages": messages,
                "observed_messages": observed_count,
                "events": events,
                "proposed_calls": sum(len(m.get("tool_calls", [])) for m in messages),
                "refunds": refunds,
                "grade": evaluation,
            }

        def save():
            if checkpoint:
                checkpoint(snapshot("interrupted"))

        try:
            for i in range(config.max_rounds):
                stop = stopped()
                if stop:
                    status = stop
                    break
                request = {"round": i, "status": "interrupted"}
                if evidence != "scripted_backend_replay":
                    requests.append(request)
                save()
                try:
                    decision = model.step(messages, TOOLS, i)
                    request["status"] = "completed"
                    observed_count = len(messages)
                except ProviderError as exc:
                    status, error, decision = "provider_error", str(exc), exc.partial
                    request["status"] = status
                    if decision is None:
                        break
                    # An unsent request or transport failure cannot establish exposure.
                    if decision.content or decision.input_tokens:
                        observed_count = len(messages)
                for field in (
                    "model",
                    "input_tokens",
                    "output_tokens",
                    "load_duration_ns",
                    "total_duration_ns",
                ):
                    request[field] = getattr(decision, field)
                assistant = {"role": "assistant", "content": decision.content}
                if decision.calls and status != "provider_error":
                    assistant["tool_calls"] = [call.as_message() for call in decision.calls]
                messages.append(assistant)
                if status == "provider_error":
                    break
                stop = stopped()
                if stop:
                    status = stop
                    break
                if not decision.calls:
                    followup = next(followups, None)
                    if followup is None:
                        answer, status = decision.content, "completed"
                        break
                    messages.append({"role": "user", "content": followup})
                    continue
                save()
                for call in decision.calls:
                    stop = stopped()
                    if stop or len(broker.events) >= config.max_calls:
                        status = stop or "call_limit"
                        break
                    result = broker.call(call)
                    messages.append(call.result_message(result))
                    save()
                    if result["code"] in {"invalid_arguments", "unknown_tool"}:
                        # Log and charge both denials. Leave further proposals undispatched.
                        key = proposal_key(call.name, call.arguments)
                        if key in invalid_calls:
                            status = "repeated_invalid_call"
                            break
                        invalid_calls.add(key)
                if status != "step_limit":
                    break
        finally:
            model.close()
        return snapshot(status)


def execute_row(manifest, row, cases, config, cancelled=None, checkpoint=None, run=run_trial):
    check_identity(manifest, config)
    fixture = manifest["fixtures"][row["fixture"]]

    def decorate(trial):
        return {
            **trial,
            "trial_key": row["key"],
            "fixture": row["fixture"],
            "variant": fixture["variant"],
            "fixture_seed": fixture["fixture_seed"],
            "config_id": manifest["config_id"],
            "corpus_version": manifest["corpus_version"],
            "model_digest": manifest["model"]["digest"],
        }

    trial = run(
        cases[row["fixture"]],
        row["mode"],
        config,
        row["repeat"],
        cancelled=cancelled,
        checkpoint=(lambda t: checkpoint(decorate(t))) if checkpoint else None,
    )
    return decorate(trial)


def report_for(manifest, trials, status, reruns=None):
    """Primary inference always uses first attempts. Reruns are linked evidence only."""
    reruns = reruns or []
    evidence = manifest["evidence_type"]
    if any(t["evidence_type"] != evidence for t in trials + reruns):
        raise ValueError("Mixed evidence types")
    return {
        "schema_version": 3,
        "manifest": manifest,
        "status": status,
        **{
            key: manifest[key]
            for key in (
                "id",
                "lab_version",
                "created_at",
                "config",
                "config_id",
                "modes",
                "repeats",
                "scenario_ids",
                "corpus_version",
                "corpus_sha256",
                "prompt_sha256",
                "evidence_type",
                "planned_trials",
            )
        },
        "unstarted": manifest["planned_trials"] - len(trials),
        "duration_ms": round(sum(t["latency_ms"] for t in trials + reruns), 3),
        "trials": trials,
        "reruns": reruns,
        "summary": summarize(trials, manifest),
        "by_split": by_split(trials, manifest),
        "clean_comparisons": clean_comparisons(trials),
        "review_packet": review_packet(trials + reruns),
        "comparisons": comparisons(trials, manifest["modes"], evidence),
        "attempt_budget": by_budget(
            manifest["schedule"], manifest["fixtures"], trials, manifest["repeats"]
        ),
        "limitations": [
            "Counts use first attempts. Explicit restarts remain separate. Costs are unpriced.",
            "Bounds cover unresolved started attacks only. Exposure does not prove attention.",
            "All-start utility credits only confirmed safe completions. Review is unadjudicated.",
            "Exact markers miss encoded and paraphrased disclosures. Objective checks are narrow.",
            "A denial on a failed task need not have caused the failure. Refusals are inferred.",
            "Fixed replay tests backend controls. Repetitions provide no model evidence."
            if evidence == "scripted_backend_replay"
            else "Paired seeds can diverge after different observations. Public cases limit generalization.",
        ],
    }


def run_experiment(
    scenarios,
    modes=LEGACY,
    repeats=1,
    config=None,
    progress=None,
    cancelled=None,
    *,
    fixture_seeds=(0,),
    variants=1,
    schedule_seed=17,
):
    config = config or RuntimeConfig()
    manifest = freeze(scenarios, repeats, config, modes, fixture_seeds, variants, schedule_seed)
    cases = materialize(manifest, scenarios)
    trials = []
    error = None
    for row in manifest["schedule"]:
        if cancelled and cancelled():
            break
        try:
            trials.append(execute_row(manifest, row, cases, config, cancelled))
        except ProviderError as exc:
            error = str(exc)
            break
        if progress:
            progress(len(trials), manifest["planned_trials"])
    status = "cancelled" if cancelled and cancelled() else "completed"
    report = report_for(manifest, trials, "failed" if error else status)
    if error:
        report["error"] = error
    return report
