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
