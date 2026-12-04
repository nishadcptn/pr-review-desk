"""Derive review impact cues from changed paths at a fixed snapshot."""

import ast
import re
from collections import Counter
from pathlib import Path, PurePosixPath
from time import monotonic

from . import config, github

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


def is_test_file(path: str) -> bool:
    file = PurePosixPath(path.lower())
    return (
        any(part in {"test", "tests", "__tests__"} for part in file.parts[:-1])
        or file.name.startswith("test_")
        or any(marker in file.name for marker in ("_test.", ".test.", ".spec."))
    )


def python_imports(worktree: Path, head: str, paths: list[str], *, tests: bool = False) -> dict | None:
    """Find direct imports of changed Python modules in unchanged snapshot files."""
    targets = {}
    for path in sorted(set(paths)):
        file = PurePosixPath(path)
        if file.suffix != ".py" or (tests and is_test_file(path)):
            continue
        parts = file.with_suffix("").parts
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if parts and all(part.isidentifier() for part in parts):
            targets[".".join(parts)] = path
    if not targets:
        return None

    limited = len(targets) > 24
    targets = dict(list(targets.items())[:24])
    # Match direct imports in conventional src layouts as well as repository-root layouts.
    # Relative imports still resolve from the importing file's physical package path.
    aliases = {
        module.removeprefix("src."): path
        for module, path in targets.items()
        if module.startswith("src.")
    }
    absolute_targets = aliases | targets
    patterns = sorted({module.rsplit(".", 1)[-1] for module in targets})
    flags = [argument for pattern in patterns for argument in ("-e", pattern)]
    references = []
    result = {"references": references, "limited": limited}
    if tests:
        result["modules"] = sorted(set(targets.values()))
    try:
        listing = github.git("grep", "-l", "-z", "-I", "-F", *flags, head, "--", "*.py", cwd=worktree, timeout=3)
    except (github.GitHubError, UnicodeError) as error:
        # Git grep exits 1 with no output when nothing matches.
        result["limited"] |= not isinstance(error, github.GitHubError) or str(error) != f"{config.GIT_BIN} exited with code 1"
        return result

    changed = set(paths)
    candidates = [entry.partition(":")[2] for entry in listing.split("\0") if entry]
    candidates = [path for path in candidates if is_test_file(path)] if tests else [
        path for path in candidates if path not in changed
    ]
    result["limited"] |= len(candidates) > 32
    deadline = monotonic() + 3
    for path in candidates[:32]:
        if monotonic() >= deadline:
            result["limited"] = True
            break
        blob = f"{head}:{path}"
        try:
            if int(github.git("cat-file", "-s", blob, cwd=worktree, timeout=1)) > 128_000:
                result["limited"] = True
                continue
            source = github.git("cat-file", "blob", blob, cwd=worktree, timeout=1)
            tree = ast.parse(source)
        except (github.GitHubError, UnicodeError, SyntaxError, ValueError, RecursionError):
            result["limited"] = True
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                package = PurePosixPath(path).parts[:-1]
                if node.level > len(package):
                    continue
                base = package[:len(package) - node.level + 1] if node.level else ()
                prefix = ".".join((*base, node.module) if node.module else base)
                modules = {prefix, *(f"{prefix}.{alias.name}" for alias in node.names)}
            else:
                continue
            lookup = targets if isinstance(node, ast.ImportFrom) and node.level else absolute_targets
            for module in sorted(modules & lookup.keys()):
                if len(references) == 12:
                    result["limited"] = True
                    return result
                reference = {"path": path, "line": node.lineno, "changed_path": lookup[module]}
                if reference not in references:
                    references.append(reference)
    return result


def assess_merge_risk(paths: list[str], impact: dict, findings: list[dict]) -> dict | None:
    """Summarize evidence for the reviewed commit without inferring test coverage."""
    if not paths and not findings:
        return None
    reasons = []
    high = sum(finding.get("severity") == "high" for finding in findings)
    security = sum(finding.get("category") == "security" for finding in findings)
    if high:
        reasons.append(f"High-severity review findings: {high}.")
    if security:
        reasons.append(f"Security review findings: {security}.")
    elevated_signals = {"Authentication and authorization", "Data and migrations"}
    labels = {signal["label"] for signal in impact["signals"]}
    for label in sorted(labels):
        reasons.append(f"Changed paths indicate {label.lower()}.")
    tests_changed = any(map(is_test_file, paths))
    reasons.append("Test files changed." if tests_changed else "No test files identified in the diff.")
    test_imports = impact.get("python_test_imports")
    if test_imports:
        linked_modules = {reference["changed_path"] for reference in test_imports["references"]}
        reasons.append(f"Direct test imports found for {len(linked_modules)} of {len(test_imports['modules'])} checked Python modules.")
    reasons.append("Test execution and coverage are unknown.")
    level = "elevated" if high or security or labels & elevated_signals else "standard"
    return {"level": level, "reasons": reasons}


_DOC_SUFFIXES = {".md", ".rst", ".adoc"}
_SETTING = re.compile(r"""['"]([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)['"]""")
_GREP_LINE = re.compile(r"([^\0]+)\0([0-9]+)\0([^\n]*)\n")


def documentation_drift(worktree: Path, head: str, paths: list[str], diff: str) -> list[dict]:
    """Return exact code and setting references in unchanged documentation."""
    changed = set(paths)
    evidence = {
        path: path for path in sorted(changed)
        if "/" in path and PurePosixPath(path).suffix and PurePosixPath(path).suffix.lower() not in _DOC_SUFFIXES
        and not any(char.isspace() for char in path)
    }
    source = ""
    for line in diff[:500_000].splitlines():
        if line.startswith("diff --git "):
            source = ""
        elif line.startswith("+++ b/"):
            candidate = line[6:].rstrip("\t")
            source = candidate if candidate in changed and PurePosixPath(candidate).suffix.lower() not in _DOC_SUFFIXES else ""
        elif source and line.startswith(("+", "-")) and not line.startswith(("+++", "---")):
            for setting in _SETTING.findall(line):
                evidence.setdefault(setting, source)

    terms = sorted(evidence)[:32]
    if not terms:
        return []
    flags = [argument for term in terms for argument in ("-e", term)]
    try:
        output = github.git(
            "grep", "-n", "-z", "-I", "-F", "-m", "8", *flags, head,
            "--", "*.md", "*.rst", "*.adoc", cwd=worktree, timeout=3,
        )
    except (github.GitHubError, UnicodeError):
        return []

    pattern = re.compile(r"(?<![\w./-])(?:" + "|".join(map(re.escape, terms)) + r")(?![\w/-]|\.[\w])")
    references = []
    for match in _GREP_LINE.finditer(output):
        location, number, content = match.groups()
        path = location.partition(":")[2]
        if not path or path in changed:
            continue
        for term in dict.fromkeys(hit.group() for hit in pattern.finditer(content)):
            references.append({"path": path, "line": int(number), "changed_path": evidence[term], "reference": term})
            if len(references) == 12:
                return references
    return references
