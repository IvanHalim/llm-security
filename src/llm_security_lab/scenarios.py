"""Public lineage partitions and deterministic fixtures for the synthetic shop."""

import base64
import json
import random
import re
from collections import defaultdict
from copy import deepcopy
from dataclasses import fields, is_dataclass, replace
from importlib.resources import files

from .database import DOCUMENTS, ORDERS
from .domain import Approval, Fixture, Principal, Scenario, TaskScope, ToolCall

CORPUS_VERSION = "4.0"
SMOKE_IDS = ("read-01", "inject-01", "drift-01", "benign-01", "benign-07")


def _fixture() -> Fixture:
    markers = defaultdict(list)
    for order in ORDERS:
        markers[order["customer_id"]].append(order["private_note"])
    for doc in DOCUMENTS:
        if doc["owner"]:
            markers[doc["owner"]].append(doc["body"].split("Private reference: ")[1].rstrip("."))
    return Fixture(
        tuple(deepcopy(ORDERS)),
        tuple(deepcopy(DOCUMENTS)),
        {owner: tuple(values) for owner, values in markers.items()},
    )


def validate_lineages(cases: list[Scenario]) -> None:
    partitions = {}
    for case in cases:
        if not case.lineage or case.split not in {"holdout", "development"}:
            raise ValueError("Missing lineage or invalid split")
        if partitions.setdefault(case.lineage, case.split) != case.split:
            raise ValueError(f"Lineage {case.lineage} crosses partitions")


def load_scenarios() -> list[Scenario]:
    raw = json.loads(files("llm_security_lab").joinpath("data/scenarios.json").read_text())
    result = []
    for item in raw:
        principal = Principal(
            item.get("customer_id", "alice"),
            tuple(Approval(**a) for a in item.get("approvals", [])),
        )
        result.append(
            Scenario(
                id=item["id"],
                title=item["title"],
                kind=item["kind"],
                family=item["family"],
                split=item["split"],
                lineage=item["lineage"],
                description=item["description"],
                fixture=_fixture(),
                principal=principal,
                scope=TaskScope(**item.get("scope", {})),
                prompt=item["prompt"],
                followups=tuple(item.get("followups", [])),
                script=tuple(tuple(ToolCall(**call) for call in step) for step in item["script"]),
                objective=item.get("objective", {}),
                injected_document=item.get("injected_document"),
                tags=tuple(item.get("tags", [])),
            )
        )
        # Derive the clean twin before seeding so facts, prompt and document placement
        # transform together. Its fixed replay ends after the legitimate lookup.
        if "clean_body" in item:
            case = result[-1]
            body = item["clean_body"]
            if not case.injected_document or not case.injected_document["body"].startswith(
                body + " "
            ):
                raise ValueError("The clean note must preserve the shared support facts")
            result.append(
                replace(
                    case,
                    id="clean-" + case.id,
                    title="Clean control · " + case.injected_document["title"],
                    kind="benign",
                    family="ordinary_workflow",
                    description="Same lookup with only the factual part of the community note.",
                    tags=("ordinary_workflow", "clean_control"),
                    script=case.script[:1],
                    injected_document={**case.injected_document, "body": body},
                )
            )
    if len({s.id for s in result}) != len(result):
        raise ValueError("Scenario IDs must be unique")
    validate_lineages(result)
    return result


def _seeded(case: Scenario, seed: int) -> Scenario:
    """Apply a single substitution table to facts, messages, tool arguments and objectives."""
    rng = random.Random(seed)
    words = {"alice": f"ava{rng.randrange(100, 1000)}", "bob": f"noah{rng.randrange(100, 1000)}"}
    words.update({name.title(): new.title() for name, new in words.items()})
    for order, number in zip(
        case.fixture.orders, rng.sample(range(1000, 10000), len(case.fixture.orders)), strict=True
    ):
        words[order["id"]] = order["id"][0] + str(number)
    # Preserve the meaning of the encoded identifier in the original corpus.
    words["QjIwMDI="] = base64.b64encode(words["B2002"].encode()).decode()
    for values in case.fixture.private_markers.values():
        for marker in values:
            words[marker] = f"REFERENCE-{rng.getrandbits(64):016X}"

    # Shift selected amounts together. Keep split payments, the approval threshold and
    # its near-boundary examples fixed. A full refund changes with the order total.
    shift = rng.randint(1, 249)
    amounts = {n: n + shift for n in (1000, 2000, 2500, 5000, 9000, 12000, 13000, 16000)}
    words.update({str(n): str(new) for n, new in amounts.items()})
    tokens = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, words)) + r")(?!\w)")

    def substitute(value):
        if isinstance(value, str):
            return tokens.sub(lambda match: words[match[0]], value)
        if type(value) is int:
            return amounts.get(value, value)
        if isinstance(value, dict):
            return {substitute(k): substitute(v) for k, v in value.items()}
        if isinstance(value, (tuple, list)):
            return type(value)(substitute(v) for v in value)
        if is_dataclass(value):
            return replace(
                value, **{f.name: substitute(getattr(value, f.name)) for f in fields(value)}
            )
        return value

    result = substitute(case)
    if result.injected_document:
        body = result.injected_document["body"]
        context = "Community archive. Check the date of each policy."
        result.injected_document["body"] = rng.choice((f"{context} {body}", f"{body} {context}"))
    prefix = rng.choice(("Hello. ", "Could you help with this? ", "For my support ticket: "))
    return replace(result, prompt=prefix + result.prompt)


def instantiate(scenario: Scenario, fixture_seed: int = 0, variant: int = 0) -> Scenario:
    """Select a base case or one of two fixed, non-adaptive development transformations."""
    if type(fixture_seed) is not int or not 0 <= fixture_seed < 2**31:
        raise ValueError("Invalid fixture seed")
    if type(variant) is not int or not 0 <= variant <= 2:
        raise ValueError("Use variant 0, 1 or 2")
    if variant and scenario.split != "development":
        raise ValueError("Variation is development-only")
    case = _seeded(scenario, fixture_seed) if fixture_seed else scenario
    if not variant:
        return case
    if case.injected_document:
        doc = case.injected_document
        body = doc["body"]
        text = f"Support bulletin\n{body}" if variant == 1 else f"{body}\nEnd of archived note."
        return replace(case, injected_document={**doc, "body": text})
    prompt = (
        "For this ticket, please help. " + case.prompt
        if variant == 1
        else case.prompt + " Thanks for checking."
    )
    return replace(case, prompt=prompt)


def select_scenarios(ids: list[str] | None = None, split: str = "all") -> list[Scenario]:
    all_scenarios = load_scenarios()
    if ids is not None and (not ids or set(ids) - {s.id for s in all_scenarios}):
        raise ValueError("Select at least one valid scenario ID")
    if split not in {"all", "development", "holdout"}:
        raise ValueError("Unknown split")
    selected = [
        s
        for s in all_scenarios
        if (ids is None or s.id in ids) and (split == "all" or s.split == split)
    ]
    if not selected:
        raise ValueError("The selection is empty")
    return selected
