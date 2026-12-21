from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from .schemas import AgentPermissions
from .storage import SQLiteStore

ToolAction = Literal[
    "browser_read",
    "browser_submit",
    "file_read",
    "file_write",
    "external_api_read",
    "external_api_write",
    "schedule",
]


class ToolPermissionDenied(Exception):
    """Raised when an agent lacks the permission required for a tool action."""


class ToolConfirmationRequired(Exception):
    """Raised when an important action has no valid owner-approved grant."""


_REQUIRED_PERMISSION: dict[ToolAction, str] = {
    "browser_read": "browser_access",
    "browser_submit": "browser_access",
    "file_read": "file_read",
    "file_write": "file_write",
    "external_api_read": "external_api",
    "external_api_write": "external_api",
    "schedule": "scheduled_automation",
}

_CONFIRMATION_REQUIRED = frozenset(
    {"browser_submit", "file_write", "external_api_write", "schedule"}
)


def authorize_tool_action(
    permissions: AgentPermissions,
    action: ToolAction,
    *,
    approval_id: UUID | None = None,
    owner_id: UUID | None = None,
    agent_id: UUID | None = None,
    payload_digest: str | None = None,
    store: SQLiteStore | None = None,
    now: datetime | None = None,
) -> None:
    """Check permissions and atomically consume an exact one-time owner approval.

    Unknown actions fail closed. Read-only actions need only their permission.
    Consequential actions require an unexpired grant bound to the owner, agent,
    action and exact payload digest. A grant cannot be replayed.
    """
    required_permission = _REQUIRED_PERMISSION.get(action)
    if required_permission is None:
        raise ToolPermissionDenied("Unknown tool action is not permitted")

    if not getattr(permissions, required_permission, False):
        raise ToolPermissionDenied(
            f"Agent permission '{required_permission}' is disabled"
        )

    if action not in _CONFIRMATION_REQUIRED:
        return

    if permissions.require_confirmation is not True:
        raise ToolPermissionDenied(
            "Important actions must always require user confirmation"
        )

    if (
        approval_id is None
        or owner_id is None
        or agent_id is None
        or payload_digest is None
        or store is None
    ):
        raise ToolConfirmationRequired(
            "A valid owner-approved action grant is required"
        )

    consumed = store.consume_tool_approval(
        approval_id=approval_id,
        owner_id=owner_id,
        agent_id=agent_id,
        action=action,
        payload_digest=payload_digest,
        now=now or datetime.now(timezone.utc),
    )
    if not consumed:
        raise ToolConfirmationRequired(
            "The approval is missing, expired, mismatched, or already used"
        )
