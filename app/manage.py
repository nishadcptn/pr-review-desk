"""Projects, their members, users, the audit log and your own account."""

import json
import sqlite3
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from . import access, auth, config, db
from .access import ROLES, User, audit, in_list, require, require_admin
from .review_rules import ReviewRules, for_api
from .service import now, service

router = APIRouter(prefix="/api")

Role = Literal["viewer", "reviewer", "approver", "admin"]
Effort = Literal["", "low", "medium", "high", "xhigh", "max"]


def current(request: Request) -> User:
    return request.state.user


def _project_out(user: User, p: dict) -> dict:
    counts = db.row(
        """
        SELECT
            (SELECT COUNT(*) FROM repos WHERE project_id = :id) AS repos,
            (SELECT COUNT(*) FROM pull_requests pr JOIN repos r ON r.id = pr.repo_id
              WHERE r.project_id = :id AND pr.state = 'open') AS open_prs,
            (SELECT COUNT(*) FROM findings f JOIN pull_requests pr ON pr.id = f.pr_id
              JOIN repos r ON r.id = pr.repo_id WHERE r.project_id = :id AND f.status = 'pending') AS pending,
            (SELECT COUNT(*) FROM memberships WHERE project_id = :id) AS members
        """,
        {"id": p["id"]},
    )
    return {
        **for_api(p),
        **counts,
        "role": access.role_in(user, p),
        "permissions": access.permissions(user, p),
    }


# ---------------------------------------------------------------- projects

class NewProject(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)


class UpdateProject(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    paused: bool | None = None
    auto_review: bool | None = None
    roles_enabled: bool | None = None
    require_own_github: bool | None = None
    # Null means "use the global setting".
    model: str | None = Field(default=None, max_length=100)
    effort: Effort | None = None
    review_drafts: bool | None = None
    review_rules: ReviewRules | None = None


@router.get("/projects")
def list_projects(request: Request):
    user = current(request)
    return [_project_out(user, p) for p in access.visible_projects(user)]


@router.post("/projects", status_code=201)
def create_project(request: Request, body: NewProject):
    user = current(request)
    require_admin(user)
    try:
        project_id = db.execute(
            "INSERT INTO projects (name, description, created_at, mcp_scope) "
            "VALUES (?, ?, ?, lower(hex(randomblob(16))))",
            (body.name.strip(), body.description.strip(), now()),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(409, f"There's already a project called {body.name}")
    audit(user, "project.create", project_id=project_id, detail={"name": body.name})
    return _project_out(user, db.row("SELECT * FROM projects WHERE id = ?", (project_id,)))


@router.patch("/projects/{project_id}")
def update_project(request: Request, project_id: int, body: UpdateProject):
    user = current(request)
    require(user, project_id, "manage")
    changes = {k: getattr(body, k) for k in body.model_fields_set}
    # Fields that can't be null; for model/effort/review_drafts, null means "use the global setting".
    for key in ("name", "description", "paused", "auto_review", "roles_enabled", "require_own_github"):
        if changes.get(key, 0) is None:
            changes.pop(key)
    if "roles_enabled" in changes and not changes["roles_enabled"]:
        # Turning roles off lets every signed-in user post, so only administrators may do it.
        require_admin(user)
    if not changes:
        return _project_out(user, db.row("SELECT * FROM projects WHERE id = ?", (project_id,)))
    values = {k: int(v) if isinstance(v, bool) else v for k, v in changes.items()}
    if body.review_rules is not None:
        values["review_rules"] = body.review_rules.model_dump_json()
    if isinstance(values.get("name"), str):
        values["name"] = values["name"].strip()
    try:
        db.execute(
            f"UPDATE projects SET {', '.join(f'{k} = :{k}' for k in values)} WHERE id = :id",
            {**values, "id": project_id},
        )
    except sqlite3.IntegrityError:
        raise HTTPException(409, f"There's already a project called {values.get('name')}")
    audit(user, "project.update", project_id=project_id,
          detail={k: True if k == "review_rules" else v for k, v in changes.items()})
    if changes.get("paused") is False or changes.get("auto_review"):
        service.poll_now.set()
    return _project_out(user, db.row("SELECT * FROM projects WHERE id = ?", (project_id,)))


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(request: Request, project_id: int):
    user = current(request)
    require_admin(user)
    project = db.row("SELECT * FROM projects WHERE id = ?", (project_id,))
    if not project:
        raise HTTPException(404, "Project not found")
    if db.row("SELECT 1 FROM repos WHERE project_id = ?", (project_id,)):
        raise HTTPException(409, "Move or remove this project's repositories first")
    db.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    audit(user, "project.delete", detail={"name": project["name"]})


# ---------------------------------------------------------------- members

class SetRole(BaseModel):
    role: Role


@router.get("/projects/{project_id}/members")
def list_members(request: Request, project_id: int):
    require(current(request), project_id, "view")
    return db.rows(
        "SELECT u.id, u.email, u.name, u.avatar_url, u.github_login, u.disabled, m.role "
        "FROM memberships m JOIN users u ON u.id = m.user_id WHERE m.project_id = ? "
        "ORDER BY u.name COLLATE NOCASE, u.email",
        (project_id,),
    )


@router.put("/projects/{project_id}/members/{user_id}")
def set_member(request: Request, project_id: int, user_id: int, body: SetRole):
    user = current(request)
    require(user, project_id, "manage")
    member = db.row("SELECT email FROM users WHERE id = ?", (user_id,))
    if not member:
        raise HTTPException(404, "User not found")
    db.execute(
        "INSERT INTO memberships (user_id, project_id, role) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id, project_id) DO UPDATE SET role = excluded.role",
        (user_id, project_id, body.role),
    )
    audit(user, "member.set", project_id=project_id,
          detail={"user_id": user_id, "email": member["email"], "role": body.role})
    return {"ok": True}


@router.delete("/projects/{project_id}/members/{user_id}", status_code=204)
def remove_member(request: Request, project_id: int, user_id: int):
    user = current(request)
    require(user, project_id, "manage")
    member = db.row("SELECT email FROM users WHERE id = ?", (user_id,))
    db.execute("DELETE FROM memberships WHERE user_id = ? AND project_id = ?", (user_id, project_id))
    audit(user, "member.remove", project_id=project_id,
          detail={"user_id": user_id, "email": member["email"] if member else None})


# ---------------------------------------------------------------- users

class NewUser(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
    name: str = Field(default="", max_length=120)
    is_admin: bool = False


class UpdateUser(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    is_admin: bool | None = None
    disabled: bool | None = None


def _can_manage_some_project(user: User) -> bool:
    return any("manage" in access.permissions(user, p) for p in access.visible_projects(user))


@router.get("/users")
def list_users(request: Request):
    user = current(request)
    if not (user.is_admin or _can_manage_some_project(user)):
        raise HTTPException(403, "Only administrators and project admins can see users")
    users = db.rows(
        "SELECT id, email, name, avatar_url, is_admin, disabled, created_at, last_login_at, github_login, "
        "github_token IS NOT NULL AS github_connected FROM users ORDER BY name COLLATE NOCASE, email"
    )
    if user.is_admin:
        roles: dict[int, list] = {}
        for m in db.rows(
            "SELECT m.user_id, m.role, p.id AS project_id, p.name AS project_name "
            "FROM memberships m JOIN projects p ON p.id = m.project_id ORDER BY p.name COLLATE NOCASE"
        ):
            roles.setdefault(m.pop("user_id"), []).append(m)
        for u in users:
            u["projects"] = roles.get(u["id"], [])
    return users


@router.post("/users", status_code=201)
def add_user(request: Request, body: NewUser):
    user = current(request)
    require_admin(user)
    try:
        user_id = db.execute(
            "INSERT INTO users (email, name, is_admin, created_at) VALUES (?, ?, ?, ?)",
            (body.email.strip().lower(), body.name.strip(), int(body.is_admin), now()),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(409, f"{body.email} has already been added")
    audit(user, "user.add", detail={"user_id": user_id, "email": body.email, "is_admin": body.is_admin})
    return db.row("SELECT id, email, name, is_admin, disabled FROM users WHERE id = ?", (user_id,))


@router.patch("/users/{user_id}")
def update_user(request: Request, user_id: int, body: UpdateUser):
    user = current(request)
    require_admin(user)
    if user_id == user.id and (body.is_admin is False or body.disabled):
        raise HTTPException(409, "You can't remove your own administrator access or disable yourself")
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(400, "Nothing to change")
    values = {k: int(v) if isinstance(v, bool) else v for k, v in changes.items()}
    db.execute(
        f"UPDATE users SET {', '.join(f'{k} = :{k}' for k in values)} WHERE id = :id",
        {**values, "id": user_id},
    )
    if body.disabled:
        auth.end_sessions(user_id)
    target = db.row("SELECT email FROM users WHERE id = ?", (user_id,))
    audit(user, "user.update", detail={"user_id": user_id, "email": target["email"] if target else None, **changes})
    return db.row("SELECT id, email, name, is_admin, disabled FROM users WHERE id = ?", (user_id,))


@router.delete("/users/{user_id}", status_code=204)
def delete_user(request: Request, user_id: int):
    user = current(request)
    require_admin(user)
    if user_id == user.id:
        raise HTTPException(409, "You can't remove yourself")
    target = db.row("SELECT email FROM users WHERE id = ?", (user_id,))
    if not target:
        raise HTTPException(404, "User not found")
    db.execute("DELETE FROM users WHERE id = ?", (user_id,))
    audit(user, "user.remove", detail={"user_id": user_id, "email": target["email"]})


# ---------------------------------------------------------------- audit log

@router.get("/audit")
def audit_log(request: Request, project_id: int | None = None, limit: int = 200, before: int | None = None):
    user = current(request)
    managed = [p["id"] for p in access.visible_projects(user) if access.has(user, p, "manage")]
    if not (user.is_admin or managed):
        raise HTTPException(403, "Only administrators and project admins can see the audit log")
    where, params = [], {"limit": max(1, min(limit, 500))}
    if project_id is not None:
        if project_id not in managed and not user.is_admin:
            raise HTTPException(404, "Project not found")
        where.append("a.project_id = :project_id")
        params["project_id"] = project_id
    elif not user.is_admin:
        where.append(f"a.project_id IN {in_list(managed)}")
    if before:
        where.append("a.id < :before")
        params["before"] = before
    rows = db.rows(
        f"""
        SELECT a.*, p.name AS project_name, pr.number AS pr_number, r.full_name
        FROM audit_log a
        LEFT JOIN projects p ON p.id = a.project_id
        LEFT JOIN pull_requests pr ON pr.id = a.pr_id
        LEFT JOIN repos r ON r.id = pr.repo_id
        {"WHERE " + " AND ".join(where) if where else ""}
        ORDER BY a.id DESC LIMIT :limit
        """,
        params,
    )
    for r in rows:
        r["detail"] = json.loads(r["detail"]) if r["detail"] else None
    return rows


# ---------------------------------------------------------------- your account

@router.post("/account/github/disconnect")
def disconnect_github(request: Request):
    user = current(request)
    if not config.AUTH_ENABLED:
        raise HTTPException(404, "Login is turned off")
    auth.disconnect_github(user.id)
    audit(user, "github.disconnect")
    return {"ok": True}


__all__ = ["router", "ROLES"]
