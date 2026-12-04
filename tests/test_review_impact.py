from unittest.mock import Mock

from app import github, review_impact


def test_impact_counts_changed_areas_and_attaches_path_evidence():
    impact = review_impact.analyze([
        "app/auth.py", "app/db.py", ".github/workflows/ci.yml", "frontend/package-lock.json",
        "README.md", "app/auth.py",
    ])
    assert impact["file_count"] == 5
    assert impact["component_count"] == 4
    assert impact["components"][0] == {"name": "app", "files": 2}
    assert {signal["label"]: signal["paths"] for signal in impact["signals"]} == {
        "Authentication and authorization": ["app/auth.py"],
        "Data and migrations": ["app/db.py"],
        "Deployment and automation": [".github/workflows/ci.yml"],
        "Dependency changes": ["frontend/package-lock.json"],
    }


def test_changed_file_paths_use_immutable_commits_and_null_separators(monkeypatch, tmp_path):
    git = Mock(return_value="app/my file.py\0folder/new\nline.txt\0")
    monkeypatch.setattr(github, "git", git)
    assert github.changed_files(tmp_path, "base", "head") == ["app/my file.py", "folder/new\nline.txt"]
    assert "base...head" in git.call_args.args
    assert git.call_args.kwargs == {"cwd": tmp_path}


def test_python_imports_uses_unchanged_files_from_the_reviewed_commit(tmp_path):
    github.git("init", cwd=tmp_path)
    (tmp_path / "shop").mkdir()
    (tmp_path / "shop/orders.py").write_text("PASS = True\n")
    (tmp_path / "shop/checkout.py").write_text("from . import orders\n")
    (tmp_path / "worker.py").write_text("import shop.orders\n")
    (tmp_path / "test_checkout.py").write_text("import shop.orders\n")
    (tmp_path / "notes.py").write_text('"""\nimport shop.orders\n"""\n')
    (tmp_path / "src/billing").mkdir(parents=True)
    (tmp_path / "src/billing/invoice.py").write_text("TOTAL = 0\n")
    (tmp_path / "src/billing/handler.py").write_text("from .invoice import TOTAL\n")
    (tmp_path / "cli.py").write_text("from billing.invoice import TOTAL\n")
    github.git("add", ".", cwd=tmp_path)
    github.git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "snapshot", cwd=tmp_path)
    head = github.git("rev-parse", "HEAD", cwd=tmp_path).strip()
    (tmp_path / "worker.py").write_text("# modified after snapshot\n")

    assert review_impact.python_imports(tmp_path, head, ["shop/orders.py"]) == {
        "limited": False,
        "references": [
            {"path": "shop/checkout.py", "line": 1, "changed_path": "shop/orders.py"},
            {"path": "test_checkout.py", "line": 1, "changed_path": "shop/orders.py"},
            {"path": "worker.py", "line": 1, "changed_path": "shop/orders.py"},
        ],
    }
    assert review_impact.python_imports(tmp_path, head, ["shop/orders.py", "test_checkout.py"], tests=True) == {
        "limited": False,
        "modules": ["shop/orders.py"],
        "references": [{"path": "test_checkout.py", "line": 1, "changed_path": "shop/orders.py"}],
    }
    assert review_impact.python_imports(tmp_path, head, ["nonexistent_package/module.py"]) == {
        "limited": False, "references": [],
    }
    assert review_impact.python_imports(tmp_path, head, ["src/billing/invoice.py"]) == {
        "limited": False,
        "references": [
            {"path": "cli.py", "line": 1, "changed_path": "src/billing/invoice.py"},
            {"path": "src/billing/handler.py", "line": 1, "changed_path": "src/billing/invoice.py"},
        ],
    }


def test_merge_risk_reports_findings_path_signals_and_unknown_test_coverage():
    paths = ["app/auth.py", "tests/test_auth.py"]
    assessment = review_impact.assess_merge_risk(
        paths, review_impact.analyze(paths), [{"severity": "high", "category": "security"}],
    )
    assert assessment == {
        "level": "elevated",
        "reasons": [
            "High-severity review findings: 1.",
            "Security review findings: 1.",
            "Changed paths indicate authentication and authorization.",
            "Test files changed.",
            "Test execution and coverage are unknown.",
        ],
    }


def test_merge_risk_does_not_equate_missing_test_changes_with_missing_coverage():
    paths = ["README.md"]
    assessment = review_impact.assess_merge_risk(paths, review_impact.analyze(paths), [])
    assert assessment["level"] == "standard"
    assert "Test execution and coverage are unknown." in assessment["reasons"]


def test_documentation_drift_points_to_unchanged_docs_and_changed_code(tmp_path):
    github.git("init", cwd=tmp_path)
    (tmp_path / "README.md").write_text("See `app/config.py` and `PRR_MODEL` here.\n")
    (tmp_path / "other.md").write_text("See `PRR_MODEL_LIMIT` here.\n")
    (tmp_path / "changed.md").write_text("See `app/config.py` here.\n")
    github.git("add", ".", cwd=tmp_path)
    github.git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "snapshot", cwd=tmp_path)
    head = github.git("rev-parse", "HEAD", cwd=tmp_path).strip()
    diff = 'diff --git a/app/config.py b/app/config.py\n+++ b/app/config.py\n+os.getenv("PRR_MODEL")\n'
    assert review_impact.documentation_drift(tmp_path, head, ["app/config.py", "changed.md"], diff) == [
        {"path": "README.md", "line": 1, "changed_path": "app/config.py", "reference": "app/config.py"},
        {"path": "README.md", "line": 1, "changed_path": "app/config.py", "reference": "PRR_MODEL"},
    ]
