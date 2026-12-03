"""Render editable Markdown drafts from recorded reviews."""

import json
import re
from datetime import date

from . import db

_MARKDOWN = re.compile(r"([\\`*_{}\[\]()<>#+!|~])")


def _text(value: str | None, limit: int = 1000) -> str:
    return _MARKDOWN.sub(r"\\\1", " ".join((value or "").split())[:limit])


def pull_description(pr_id: int, project_id: int) -> str | None:
    row = db.row(
        "SELECT v.summary, v.impact, v.qa_plan FROM pull_requests p "
        "JOIN repos r ON r.id = p.repo_id JOIN reviews v ON v.pr_id = p.id "
        "WHERE p.id = ? AND r.project_id = ? AND v.status = 'done' AND v.head_sha = p.head_sha "
        "ORDER BY v.id DESC LIMIT 1",
        (pr_id, project_id),
    )
    if not row:
        return None
    impact = json.loads(row["impact"]) if row["impact"] else {}
    plan = json.loads(row["qa_plan"]) if row["qa_plan"] else []
    risk = impact.get("merge_risk")
    lines = ["## Scope", "", _text(row["summary"]) or "Add a summary of the changes.", "", "## Risk", ""]
    if risk:
        lines.append("Elevated risk signals." if risk["level"] == "elevated" else "No elevated risk signals identified.")
        lines.extend(f"- {_text(reason)}" for reason in risk["reasons"])
    else:
        lines.append("Record known risks and review evidence.")
    lines.extend(["", "## Proposed test instructions", "", "These tests have not been run.", ""])
    for case in plan:
        if case["category"] == "Needs confirmation":
            lines.extend([f"- Confirm {_text(case['scenario'])}", f"  - What to confirm: {_text(case['expected'])}"])
            continue
        lines.append(f"- {_text(case['scenario'])}")
        if case.get("setup"):
            lines.append(f"  - Setup: {_text(case['setup'])}")
        lines.extend(f"  {index}. {_text(step)}" for index, step in enumerate(case.get("steps", []), 1))
        lines.append(f"  - Expected result: {_text(case['expected'])}")
    if not plan:
        lines.append("Add the manual or automated checks for this change.")
    return "\n".join(lines)


def release_notes(repo_id: int, project_id: int, since: date, through: date | None = None) -> tuple[str, bool]:
    end = through.isoformat() if through else None
    rows = db.rows(
        """
        SELECT p.number, p.title, (
            SELECT v.summary FROM reviews v WHERE v.pr_id = p.id AND v.status = 'done' AND v.head_sha = p.head_sha
            ORDER BY v.id DESC LIMIT 1
        ) AS summary
        FROM pull_requests p JOIN repos r ON r.id = p.repo_id
        WHERE p.repo_id = ? AND r.project_id = ? AND p.merged = 1 AND p.merged_at >= ?
          AND (? IS NULL OR substr(p.merged_at, 1, 10) <= ?)
        ORDER BY p.merged_at DESC, p.id DESC LIMIT 101
        """,
        (repo_id, project_id, since.isoformat(), end, end),
    )
    lines = ["## Merged changes", ""]
    for row in rows[:100]:
        title = _text(row["title"], 200)
        summary = _text(row["summary"], 500)
        lines.append(f"- #{row['number']} {title}" + (f" — {summary}" if summary else ""))
    if not rows:
        lines.append("No tracked pull requests merged in this period.")
    return "\n".join(lines), len(rows) > 100
