"""Idempotent production operator and workspace bootstrap utility.

Reads explicit provisioning environment variables (`BOOTSTRAP_OPERATOR_EMAIL`,
`BOOTSTRAP_OPERATOR_PASSWORD`, `BOOTSTRAP_WORKSPACE_NAME`, `BOOTSTRAP_WORKSPACE_SLUG`)
and never embeds default credentials or enables demo-auth flags.
"""

import os
import re
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.passwords import hash_password
from app.db.session import SessionLocal
from app.models.identity import (
    Membership,
    User,
    UserStatus,
    Workspace,
    WorkspaceRole,
    WorkspaceStatus,
)

DISALLOWED_SUBSTRINGS = (
    "replace-with",
    "change-me",
    "changeme",
    "password",
    "admin123",
    "12345678",
)


def bootstrap_operator(
    db: Session,
    *,
    email: str,
    password: str,
    display_name: str,
    workspace_name: str,
    workspace_slug: str,
    role: WorkspaceRole = WorkspaceRole.ADMIN,
) -> tuple[Workspace, User, Membership]:
    normalized_email = email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized_email):
        raise ValueError("BOOTSTRAP_OPERATOR_EMAIL must be a valid email address.")
    if len(password) < 14:
        raise ValueError("BOOTSTRAP_OPERATOR_PASSWORD must be at least 14 characters.")
    lowered_pw = password.lower()
    if any(token in lowered_pw for token in DISALLOWED_SUBSTRINGS):
        raise ValueError("BOOTSTRAP_OPERATOR_PASSWORD cannot contain insecure placeholder text.")

    slug = workspace_slug.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,78}[a-z0-9]", slug):
        raise ValueError("BOOTSTRAP_WORKSPACE_SLUG must be lowercase alphanumeric with hyphens.")

    workspace = db.scalar(select(Workspace).where(Workspace.slug == slug))
    if workspace is None:
        workspace = Workspace(
            name=workspace_name.strip(),
            slug=slug,
            status=WorkspaceStatus.ACTIVE,
            is_demo=False,
        )
        db.add(workspace)
        db.flush()
    elif workspace.is_demo:
        raise ValueError("Target workspace slug belongs to a demo workspace.")

    user = db.scalar(select(User).where(User.email == normalized_email))
    if user is None:
        user = User(
            email=normalized_email,
            display_name=display_name.strip() or "Workspace Operator",
            password_hash=hash_password(password),
            status=UserStatus.ACTIVE,
            is_demo=False,
        )
        db.add(user)
        db.flush()
    elif user.is_demo:
        raise ValueError("Target operator email belongs to a demo user.")

    membership = db.scalar(
        select(Membership).where(
            Membership.workspace_id == workspace.id,
            Membership.user_id == user.id,
        )
    )
    if membership is None:
        membership = Membership(
            workspace_id=workspace.id,
            user_id=user.id,
            role=role,
            is_seeded=False,
        )
        db.add(membership)

    db.commit()
    db.refresh(workspace)
    db.refresh(user)
    db.refresh(membership)
    return workspace, user, membership


def main() -> None:
    email = os.environ["BOOTSTRAP_OPERATOR_EMAIL"]
    password = os.environ["BOOTSTRAP_OPERATOR_PASSWORD"]
    display_name = os.getenv("BOOTSTRAP_OPERATOR_NAME", "Operations Lead")
    workspace_name = os.getenv("BOOTSTRAP_WORKSPACE_NAME", "Production Operations")
    workspace_slug = os.getenv("BOOTSTRAP_WORKSPACE_SLUG", "prod-ops")
    role_str = os.getenv("BOOTSTRAP_ROLE", "admin").strip().lower()
    role = WorkspaceRole(role_str)

    with SessionLocal() as db:
        workspace, user, membership = bootstrap_operator(
            db,
            email=email,
            password=password,
            display_name=display_name,
            workspace_name=workspace_name,
            workspace_slug=workspace_slug,
            role=role,
        )
    print(f"Bootstrapped operator user_id={user.id} workspace_id={workspace.id} role={membership.role.value}")


if __name__ == "__main__":
    main()
