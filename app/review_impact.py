"""Derive review impact cues from changed paths at a fixed snapshot."""

from collections import Counter
from pathlib import PurePosixPath

_DEPENDENCIES = {
    "package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "uv.lock",
    "pyproject.toml", "requirements.txt", "go.mod", "go.sum", "cargo.toml", "cargo.lock",
}
_RULES = {
    "Authentication and authorization": ("auth", "access", "permissions", "session", "oauth", "rbac"),
    "Data and migrations": ("migration", "migrations", "schema", "db", "database"),
    "Deployment and automation": (".github", "docker", "dockerfile", "deploy", "deployment", "terraform", "k8s"),
}


def is_dependency_manifest(path: str) -> bool:
    filename = PurePosixPath(path).name.lower()
    return filename in _DEPENDENCIES or filename.startswith("requirements-")


def analyze(paths: list[str]) -> dict:
    unique = sorted(set(paths))
    components = Counter(path.partition("/")[0] if "/" in path else "(repository root)" for path in unique)
    signals: dict[str, list[str]] = {}
    for path in unique:
        parts = PurePosixPath(path.lower()).parts
        tokens = {segment for part in parts for segment in part.replace("-", ".").replace("_", ".").split(".")}
        tokens.update(parts)
        categories = [label for label, terms in _RULES.items() if tokens.intersection(terms)]
        if is_dependency_manifest(path):
            categories.append("Dependency changes")
        for category in categories:
            evidence = signals.setdefault(category, [])
            if len(evidence) < 4:
                evidence.append(path)

    return {
        "file_count": len(unique),
        "component_count": len(components),
        "components": [{"name": name, "files": count} for name, count in components.most_common(10)],
        "signals": [{"label": label, "paths": evidence} for label, evidence in sorted(signals.items())],
    }
