import pytest
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.storage import SQLiteStore
from app.schemas import ToolApprovalRecord

from app.permissions import (
    ToolConfirmationRequired,
    ToolPermissionDenied,
    authorize_tool_action,
)
from app.schemas import AgentPermissions


def test_permissions_default_to_deny_for_every_tool_action() -> None:
    permissions = AgentPermissions()
    actions = [
        "browser_read",
        "browser_submit",
        "file_read",
        "file_write",
        "external_api_read",
        "external_api_write",
        "schedule",
    ]
    for action in actions:
        with pytest.raises(ToolPermissionDenied):
            authorize_tool_action(permissions, action)  # type: ignore[arg-type]


def test_enabled_read_only_actions_are_allowed_without_confirmation() -> None:
    permissions = AgentPermissions(
        browser_access=True,
        file_read=True,
        external_api=True,
    )
    authorize_tool_action(permissions, "browser_read")
    authorize_tool_action(permissions, "file_read")
    authorize_tool_action(permissions, "external_api_read")


@pytest.mark.parametrize(
    ("action", "permissions"),
    [
        ("browser_submit", AgentPermissions(browser_access=True)),
        ("file_write", AgentPermissions(file_write=True)),
        ("external_api_write", AgentPermissions(external_api=True)),
        ("schedule", AgentPermissions(scheduled_automation=True)),
    ],
)
def test_important_actions_require_explicit_confirmation(action, permissions) -> None:
    with pytest.raises(ToolConfirmationRequired):
        authorize_tool_action(permissions, action)


@pytest.mark.parametrize(
    ("action", "permissions"),
    [
        ("browser_submit", AgentPermissions(browser_access=True)),
        ("file_write", AgentPermissions(file_write=True)),
        ("external_api_write", AgentPermissions(external_api=True)),
        ("schedule", AgentPermissions(scheduled_automation=True)),
    ],
)
def test_boolean_confirmation_flag_is_no_longer_supported(action, permissions) -> None:
    with pytest.raises(TypeError):
        authorize_tool_action(permissions, action, confirmed=True)  # type: ignore[call-arg]


def test_important_action_consumes_exact_owner_approval_once(tmp_path) -> None:
    store = SQLiteStore(str(tmp_path / "approvals.sqlite3"))
    owner_id = uuid4()
    agent_id = uuid4()
    approval = ToolApprovalRecord(
        agent_id=agent_id,
        owner_id=owner_id,
        action="file_write",
        summary="Write a report",
        target="reports/result.txt",
        payload_preview="Exact approved bytes",
        payload_digest="b" * 64,
        created_at=datetime.now(timezone.utc),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        status="approved",
    )
    store.save_tool_approval(approval)
    permissions = AgentPermissions(file_write=True)

    authorize_tool_action(
        permissions, "file_write", approval_id=approval.id,
        owner_id=owner_id, agent_id=agent_id,
        payload_digest=approval.payload_digest, store=store,
    )
    with pytest.raises(ToolConfirmationRequired):
        authorize_tool_action(
            permissions, "file_write", approval_id=approval.id,
            owner_id=owner_id, agent_id=agent_id,
            payload_digest=approval.payload_digest, store=store,
        )


def test_important_action_rejects_mismatched_payload_and_wrong_owner(tmp_path) -> None:
    store = SQLiteStore(str(tmp_path / "approvals.sqlite3"))
    owner_id = uuid4()
    agent_id = uuid4()
    approval = ToolApprovalRecord(
        agent_id=agent_id,
        owner_id=owner_id,
        action="file_write",
        summary="Write a report",
        target="reports/result.txt",
        payload_digest="c" * 64,
        created_at=datetime.now(timezone.utc),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        status="approved",
    )
    store.save_tool_approval(approval)
    permissions = AgentPermissions(file_write=True)

    with pytest.raises(ToolConfirmationRequired):
        authorize_tool_action(
            permissions, "file_write", approval_id=approval.id,
            owner_id=owner_id, agent_id=agent_id, payload_digest="d" * 64, store=store,
        )
    with pytest.raises(ToolConfirmationRequired):
        authorize_tool_action(
            permissions, "file_write", approval_id=approval.id,
            owner_id=uuid4(), agent_id=agent_id,
            payload_digest=approval.payload_digest, store=store,
        )


def test_unknown_action_fails_closed() -> None:
    with pytest.raises(ToolPermissionDenied):
        authorize_tool_action(AgentPermissions(), "execute_shell")  # type: ignore[arg-type]
