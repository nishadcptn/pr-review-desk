"""Validate proposed QA scenarios against the files in the reviewed snapshot."""

CATEGORIES = ("Functional", "Regression", "Negative", "Edge case", "Security", "Needs confirmation")

CHECKS_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "category": {"type": "string", "enum": list(CATEGORIES)},
            "scenario": {"type": "string"},
            "setup": {"type": "string"},
            "steps": {"type": "array", "items": {"type": "string"}},
            "expected": {"type": "string"},
            "paths": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["category", "scenario", "setup", "steps", "expected", "paths"],
    },
}


def _text(value: object, limit: int = 500) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def validate(raw: object, paths: list[str]) -> list[dict]:
    if not paths or not isinstance(raw, list):
        return []
    changed = set(paths)
    checks = []
    seen = set()
    for item in raw[:12]:
        if not isinstance(item, dict) or item.get("category") not in CATEGORIES:
            continue
        scenario = _text(item.get("scenario"), 180)
        setup = _text(item.get("setup"))
        expected = _text(item.get("expected"))
        steps = item.get("steps")
        references = item.get("paths")
        if not isinstance(steps, list) or not isinstance(references, list):
            continue
        steps = [step for value in steps[:8] if (step := _text(value))]
        evidence = list(dict.fromkeys(path for path in references[:12] if isinstance(path, str) and path in changed))[:4]
        if not (scenario and setup and expected and steps and evidence) or scenario.casefold() in seen:
            continue
        seen.add(scenario.casefold())
        checks.append({
            "category": item["category"], "scenario": scenario, "setup": setup,
            "steps": steps, "expected": expected, "paths": evidence,
        })
        if len(checks) == 6:
            break
    return checks
