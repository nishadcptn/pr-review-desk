"""Who is asking, and what they may do in each project.

With login off there is one local user who can do everything. With login on, people have a
role per project, and administrators can do everything everywhere.
"""

import json
from dataclasses import dataclass, field

from fastapi import HTTPException

from . import config, db
from .service import now

ROLES = ("viewer", "reviewer", "approver", "admin")

# What each permission needs, as the lowest role that has it.
PERMISSIONS = {
    "view": "viewer",       # see PRs, findings, charts
    "triage": "reviewer",   # decline/restore findings, request a review
    "post": "approver",     # post comments to GitHub
    "approve": "approver",  # approve pull requests on GitHub
    "manage": "admin",      # project settings, repositories, members
}


@dataclass
class User:
    id: int
    email: str
    name: str
    is_admin: bool
    avatar_url: str | None = None
    github_login: str | None = None
    can_post_as_self: bool = False
    created_at: str = ""
    # project id -> role, for projects the user is a member of
    roles: dict[int, str] = field(default_factory=dict)

    @property
    def label(self) -> str:
        return self.name or self.email


LOCAL_USER = User(id=0, email="", name="You", is_admin=True)


def load_user(user_id: int) -> User | None:
    from .auth import github_token_usable  # avoid a circular import

    u = db.row("SELECT * FROM users WHERE id = ? AND disabled = 0", (user_id,))
    if not u:
        return None
    roles = {m["project_id"]: m["role"] for m in db.rows("SELECT * FROM memberships WHERE user_id = ?", (user_id,))}
    return User(
        id=u["id"],
        email=u["email"],
        name=u["name"] or "",
        is_admin=bool(u["is_admin"]),
        avatar_url=u["avatar_url"],
        github_login=u["github_login"],
        can_post_as_self=github_token_usable(u),
        created_at=u["created_at"],
        roles=roles,
    )


# ---------------------------------------------------------------- roles

def role_in(user: User, project: dict) -> str | None:
    if not config.AUTH_ENABLED or user.is_admin:
        return "admin"
    role = user.roles.get(project["id"])
    if not project["roles_enabled"]:
        # Roles turned off: every signed-in user may review and post, but only project
        # admins may change the project.
        return role if role == "admin" else "approver"
    return role


def has(user: User, project: dict, permission: str) -> bool:
    role = role_in(user, project)
    return role is not None and ROLES.index(role) >= ROLES.index(PERMISSIONS[permission])


def permissions(user: User, project: dict) -> list[str]:
    return [p for p in PERMISSIONS if has(user, project, p)]


def visible_projects(user: User) -> list[dict]:
    return [p for p in db.rows("SELECT * FROM projects ORDER BY name COLLATE NOCASE") if has(user, p, "view")]


def visible_ids(user: User) -> list[int]:
    return [p["id"] for p in visible_projects(user)]


def scope_ids(user: User, project_id: int | None) -> list[int]:
    """Project ids a list should cover: one project, or every project the user can see."""
    ids = visible_ids(user)
    if project_id is None:
        return ids
    if project_id not in ids:
        raise HTTPException(404, "Project not found")
    return [project_id]


def in_list(ids: list[int]) -> str:
    """SQL for `IN (...)` over trusted integer ids."""
    return "(" + (",".join(str(int(i)) for i in ids) or "NULL") + ")"


# ---------------------------------------------------------------- checks

def require(user: User, project_id: int, permission: str) -> dict:
    project = db.row("SELECT * FROM projects WHERE id = ?", (project_id,))
    # Hide projects you can't see at all; say no plainly for ones you can.
    if not project or not has(user, project, "view"):
        raise HTTPException(404, "Project not found")
    if not has(user, project, permission):
        needed = PERMISSIONS[permission]
        raise HTTPException(403, f"You need the {needed} role in {project['name']} to do this")
    return project


def require_admin(user: User) -> None:
    if config.AUTH_ENABLED and not user.is_admin:
        raise HTTPException(403, "Only administrators can do this")


def project_of(kind: str, item_id: int) -> int:
    sql = {
        "repo": "SELECT project_id FROM repos WHERE id = ?",
        "pr": "SELECT r.project_id FROM pull_requests p JOIN repos r ON r.id = p.repo_id WHERE p.id = ?",
        "finding": (
            "SELECT r.project_id FROM findings f JOIN pull_requests p ON p.id = f.pr_id "
            "JOIN repos r ON r.id = p.repo_id WHERE f.id = ?"
        ),
    }[kind]
    row = db.row(sql, (item_id,))
    if not row:
        raise HTTPException(404, f"{'Pull request' if kind == 'pr' else kind.capitalize()} not found")
    return row["project_id"]


# ---------------------------------------------------------------- audit log

def audit(
    user: User,
    action: str,
    *,
    project_id: int | None = None,
    pr_id: int | None = None,
    finding_id: int | None = None,
    detail: dict | None = None,
) -> None:
    db.execute(
        "INSERT INTO audit_log (at, user_id, actor, action, project_id, pr_id, finding_id, detail) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            now(), user.id or None, user.label if config.AUTH_ENABLED else "local",
            action, project_id, pr_id, finding_id, json.dumps(detail) if detail else None,
        ),
    )
