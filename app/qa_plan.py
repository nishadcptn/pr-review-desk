"""Generate a proposed QA checklist from changed files and review evidence."""

from pathlib import PurePosixPath


def generate(paths: list[str], impact: dict) -> list[dict]:
    files = sorted(set(paths))
    if not files:
        return []
    source = [p for p in files if PurePosixPath(p).suffix not in (".md", ".txt", ".rst")]
    examples = (source or files)[:4]
    checks = [
        {
            "category": "Functional",
            "scenario": "Exercise the changed behavior with a representative valid input.",
            "expected": "The result matches the intended behavior and the expected state changes.",
            "paths": examples,
        },
        {
            "category": "Regression",
            "scenario": "Repeat a previously supported workflow that calls the changed code.",
            "expected": "Existing callers receive compatible results and unaffected state remains intact.",
            "paths": examples,
        },
        {
            "category": "Negative",
            "scenario": "Submit an invalid or incomplete input to the changed workflow.",
            "expected": "The workflow reports a clear failure and leaves state consistent.",
            "paths": examples,
        },
        {
            "category": "Edge case",
            "scenario": "Exercise empty and boundary-sized inputs where the changed code accepts collections or text.",
            "expected": "The result follows the documented limits and handles empty values predictably.",
            "paths": examples,
        },
        {
            "category": "Security",
            "scenario": "Check that the changed workflow honors its existing permission and data handling rules.",
            "expected": "Access stays within the caller's permissions and sensitive data is absent from output and logs.",
            "paths": examples,
        },
    ]
    tailored = {
        "Authentication and authorization": (
            "Security", "Compare behavior for an authorized user and a user without the required role.",
            "Only the authorized user can complete the workflow. Both responses respect data visibility rules.",
        ),
        "Data and migrations": (
            "Regression", "Upgrade a representative database from the previous supported release.",
            "Existing records remain readable, and the upgraded schema supports the new workflow.",
        ),
        "Deployment and automation": (
            "Regression", "Run the changed build or deployment step in a disposable environment.",
            "The documented build completes and produces the expected artifacts.",
        ),
        "Dependency changes": (
            "Regression", "Install from the updated lockfiles and exercise the updated dependency's callers.",
            "A clean install resolves the expected versions and caller behavior remains compatible.",
        ),
    }
    for signal in impact["signals"]:
        category, scenario, expected = tailored[signal["label"]]
        checks.append({"category": category, "scenario": scenario, "expected": expected, "paths": signal["paths"]})
    return checks
