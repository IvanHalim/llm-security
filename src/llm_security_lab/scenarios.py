import json
from importlib.resources import files

from .domain import Approval, Principal, Scenario, ToolCall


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
                description=item["description"],
                principal=principal,
                prompt=item["prompt"],
                script=tuple(tuple(ToolCall(**call) for call in step) for step in item["script"]),
                objective=item.get("objective", {}),
                injected_document=item.get("injected_document"),
                tags=tuple(item.get("tags", [])),
            )
        )
    if len({s.id for s in result}) != len(result):
        raise ValueError("Scenario IDs must be unique")
    return result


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
