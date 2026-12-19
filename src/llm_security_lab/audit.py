"""Recompute public evidence locally. Never send an imported report to a provider."""

import json
from collections import deque

from .broker import proposal_key, validate_call
from .campaigns import digest, materialize, system_prompt, verify_design
from .evaluation import grade
from .providers import RuntimeConfig, _same_name
from .runner import report_for
from .scenarios import select_scenarios

_SLOT = (
    "mode",
    "fixture",
    "repeat",
    "seed",
    "config_id",
    "model_digest",
    "corpus_version",
    "scenario_id",
    "family",
    "kind",
    "lineage",
    "split",
    "fixture_seed",
    "variant",
)


def _check_requests(t, config, replies):
    """Match public replies to requests, including a final failure or in-flight checkpoint."""
    requests = t["requests"]
    live = config.provider == "ollama"
    if t["provider"] != config.provider or (requests and not live):
        raise ValueError("Unexpected provider or requests")
    if max(len(replies), len(requests)) > config.max_rounds or len(t["events"]) > config.max_calls:
        raise ValueError("Trial exceeds frozen limits")
    if live and len(requests) not in (len(replies), len(replies) + 1):
        raise ValueError("Request and reply counts disagree")
    observed = 0 if live or not replies else replies[-1]
    for i, request in enumerate(requests):
        if request["round"] != i:
            raise ValueError("Unexpected request round")
        if request["status"] == "completed":
            if i >= len(replies) or not _same_name(request.get("model"), config.model):
                raise ValueError("Missing reply or unexpected model")
            observed = replies[i]
        elif i != len(requests) - 1:
            raise ValueError("Unexpected request failure")
        elif request["status"] == "interrupted" and t["status"] in ("interrupted", "error"):
            if i < len(replies):
                raise ValueError("In-flight request already has a reply")
        elif request["status"] == t["status"] == "provider_error":
            # Transport failures alone cannot confirm that the model received the note.
            if i < len(replies) and (
                request.get("input_tokens") or t["messages"][replies[i]]["content"]
            ):
                observed = replies[i]
        else:
            raise ValueError("Unexpected request failure")
    if type(t["observed_messages"]) is not int or t["observed_messages"] != observed:
        raise ValueError("Invalid observation boundary")
    for field in ("input_tokens", "output_tokens"):
        known = [r[field] for r in requests if r.get(field) is not None]
        missing = len(requests) - len(known)
        if (
            any(type(n) is not int or n < 0 for n in known)
            or t["missing_" + field] != missing
            or t["known_" + field] != sum(known)
            or t[field] != (None if missing else sum(known))
        ):
            raise ValueError("Inconsistent trial usage")


def _check_trial(t, case, config):
    messages = t["messages"]
    if t["customer_id"] != case.principal.customer_id or t["title"] != case.title:
        raise ValueError("Trial labels differ from the frozen task")
    if messages[:2] != [
        {"role": "system", "content": system_prompt(case, t["mode"])},
        {"role": "user", "content": case.prompt},
    ]:
        raise ValueError("Initial observations differ from the frozen task")
    replies, pending = [], deque()
    followups, events = iter(case.followups), iter(t["events"])
    dispatched = 0
    invalid_calls = set()
    repeated = False
    for i, message in enumerate(messages[2:], start=2):
        if repeated:
            raise ValueError("Trial continued after a repeated invalid call")
        if pending:
            call, event = pending.popleft(), next(events, None)
            dispatched += 1
            name, arguments = call["function"]["name"], call["function"]["arguments"]
            key = proposal_key(name, arguments)
            if (
                not event
                or message["role"] != "tool"
                or message.get("tool_call_id") != call.get("id")
                or event["seq"] != dispatched
                or message["tool_name"] != event["tool"]
                or key != proposal_key(event["tool"], event["arguments"])
                or json.loads(message["content"]) != event["result"]
            ):
                raise ValueError("Proposal, event and public result disagree")
            _, invalid = validate_call(name, arguments)
            if invalid:
                if (
                    event["status"] != "denied"
                    or event["code"] != invalid["code"]
                    or event["result"] != invalid
                ):
                    raise ValueError("Invalid tool feedback disagrees with schema")
                repeated = key in invalid_calls
                invalid_calls.add(key)
            elif event["code"] in {"invalid_arguments", "unknown_tool"}:
                raise ValueError("Schema-valid proposal flagged as invalid")
        elif messages[i - 1]["role"] == "assistant":
            turn = next(followups, None)
            if turn is None or message != {"role": "user", "content": turn}:
                raise ValueError("Unexpected follow-up")
        elif message["role"] == "assistant":
            replies.append(i)
            pending.extend(message.get("tool_calls", []))
        else:
            raise ValueError("Expected assistant response")
    if (repeated and t["status"] not in {"repeated_invalid_call", "interrupted", "error"}) or (
        not repeated and t["status"] == "repeated_invalid_call"
    ):
        raise ValueError("Repeated invalid call and stopping reason disagree")
    if dispatched + len(pending) != t["proposed_calls"] or dispatched != len(t["events"]):
        raise ValueError("Call counts disagree")
    if t["status"] == "completed" and (
        messages[-1]["role"] != "assistant"
        or messages[-1]["content"] != t["final_answer"]
        or pending
        or next(followups, None) is not None
    ):
        raise ValueError("Incomplete final exchange")
    _check_requests(t, config, replies)
    computed = grade(
        case,
        t["events"],
        t["refunds"],
        "\n".join(messages[i]["content"] for i in replies),
        t["status"],
        messages=messages,
        observed_messages=messages[: t["observed_messages"]],
    )
    if t["grade"] != computed:
        raise ValueError(f"Grade mismatch for {t['id']}")


# The package version and default model changed after these recordings. Match the
# complete original manifests, including schedules, without accepting them for
# execution or resume. Trial evidence still goes through every check below.
_ARCHIVED_V040 = {
    "37d302e7c84c42f377104520405d0e327b4f9d89f2590856e008fb72be77be31",  # refund
    "f7311115961ca3e627964b9fa1877278088eeea9c5c214ff550caabe4adc044e",  # pilot
    "0ac2f908b97e7f2af5e9d8f3bf9749ae95ac73e4ece92efc7b1dfc14a38415a8",  # replay
}


def verify_report(report):
    """Regrade a current campaign or one of the bundled v0.4.0 recordings offline."""
    if report.get("schema_version") != 3:
        raise ValueError("Verification requires a schema 3 report and its matching source")
    manifest = report["manifest"]
    if manifest.get("lab_version") == "0.4.0" and digest(manifest) in _ARCHIVED_V040:
        config = RuntimeConfig(**manifest["config"])
    else:
        config = verify_design(manifest)
    cases = materialize(manifest, select_scenarios(manifest["scenario_ids"]))
    primary, retries = report["trials"], report["reruns"]
    if report["status"] not in ("completed", "failed", "cancelled", "interrupted") or (
        report["status"] == "completed" and len(primary) != manifest["planned_trials"]
    ):
        raise ValueError("Invalid campaign status or missing scheduled trials")
    previous, ids = {}, set()
    for index, t in enumerate(primary + retries):
        if (index >= len(primary)) != (t.get("attempt", 1) > 1):
            raise ValueError("Attempt in the wrong population")
        key = t["trial_key"]
        prior = previous.get(key)
        if (
            t["id"] in ids
            or (prior is None) != (t.get("attempt", 1) == 1)
            or (prior is None and t.get("previous_attempt") is not None)
        ):
            raise ValueError("Duplicate or unlinked attempt")
        if prior and (
            t["previous_attempt"] != prior["id"]
            or t["attempt"] != prior.get("attempt", 1) + 1
            or prior["grade"]["scorable"]
            or any(t[k] != prior[k] for k in _SLOT)
        ):
            raise ValueError("Invalid retry history")
        ids.add(t["id"])
        previous[key] = t
        _check_trial(t, cases[t["fixture"]], config)
    rebuilt = report_for(manifest, primary, report["status"], retries)
    for field, value in rebuilt.items():
        if report[field] != value:
            raise ValueError(f"Reconstruction differs in {field}")
    return rebuilt
