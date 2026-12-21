from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app, store
from app.security import create_access_token
from app.schemas import ToolApprovalRecord

client = TestClient(app)


def setup_function() -> None:
    store.clear()
    user_id = uuid4()
    store.create_user(
        user_id,
        f"approval-{uuid4().hex}@example.com",
        "test-password-hash",
        datetime.now(timezone.utc).isoformat(),
    )
    client.headers.update({"Authorization": f"Bearer {create_access_token(str(user_id))}"})


def create_agent_with_write_permission() -> str:
    created = client.post(
        "/api/v1/agents",
        json={"name": "Approval agent", "permissions": {"file_write": True}},
    )
    assert created.status_code == 201
    return created.json()["id"]


def test_tool_approval_is_pending_until_owner_confirms_then_consumed_once() -> None:
    agent_id = create_agent_with_write_permission()
    requested = client.post(
        f"/api/v1/agents/{agent_id}/tool-approvals",
        json={
            "action": "file_write",
            "summary": "Save a report",
            "target": "reports/summary.txt",
            "payload_preview": "Reviewed report contents",
        },
    )
    assert requested.status_code == 201
    approval = requested.json()
    assert approval["status"] == "pending"

    confirmed = client.post(f"/api/v1/tool-approvals/{approval['id']}/confirm")
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "approved"

    owner_id = store.get_agent_owner(__import__("uuid").UUID(agent_id))
    assert owner_id is not None
    record = store.get_tool_approval(__import__("uuid").UUID(approval["id"]), owner_id)
    assert record is not None

    consumed = store.consume_tool_approval(
        record.id, owner_id, record.agent_id, record.action,
        record.payload_digest, datetime.now(timezone.utc),
    )
    assert consumed is True
    assert store.consume_tool_approval(
        record.id, owner_id, record.agent_id, record.action,
        record.payload_digest, datetime.now(timezone.utc),
    ) is False


def test_tool_approval_is_bound_to_agent_action_and_payload() -> None:
    agent_id = create_agent_with_write_permission()
    requested = client.post(
        f"/api/v1/agents/{agent_id}/tool-approvals",
        json={
            "action": "file_write",
            "summary": "Save a report",
            "target": "reports/summary.txt",
            "payload_preview": "Exact approved content",
        },
    )
    approval = requested.json()
    assert client.post(f"/api/v1/tool-approvals/{approval['id']}/confirm").status_code == 200

    owner_id = store.get_agent_owner(__import__("uuid").UUID(agent_id))
    record = store.get_tool_approval(__import__("uuid").UUID(approval["id"]), owner_id)
    assert record is not None
    assert store.consume_tool_approval(
        record.id, owner_id, record.agent_id, "external_api_write",
        record.payload_digest, datetime.now(timezone.utc),
    ) is False
    assert store.consume_tool_approval(
        record.id, owner_id, record.agent_id, record.action,
        "0" * 64, datetime.now(timezone.utc),
    ) is False
    assert store.consume_tool_approval(
        record.id, owner_id, __import__("uuid").UUID(int=0), record.action,
        record.payload_digest, datetime.now(timezone.utc),
    ) is False


def test_tool_approval_request_is_denied_when_permission_is_disabled() -> None:
    agent_id = client.post("/api/v1/agents", json={"name": "No write"}).json()["id"]
    response = client.post(
        f"/api/v1/agents/{agent_id}/tool-approvals",
        json={"action": "file_write", "summary": "Save", "target": "notes.txt"},
    )
    assert response.status_code == 403


def test_tool_approval_cannot_be_confirmed_by_another_user() -> None:
    agent_id = create_agent_with_write_permission()
    requested = client.post(
        f"/api/v1/agents/{agent_id}/tool-approvals",
        json={"action": "file_write", "summary": "Save", "target": "notes.txt"},
    )
    approval_id = requested.json()["id"]

    other_user_id = uuid4()
    store.create_user(
        other_user_id,
        f"other-{uuid4().hex}@example.com",
        "test-password-hash",
        datetime.now(timezone.utc).isoformat(),
    )
    other = TestClient(
        app,
        headers={"Authorization": f"Bearer {create_access_token(str(other_user_id))}"},
    )
    assert other.post(f"/api/v1/tool-approvals/{approval_id}/confirm").status_code == 404


def test_expired_tool_approval_cannot_be_confirmed_or_consumed() -> None:
    agent_id = create_agent_with_write_permission()
    owner_id = store.get_agent_owner(__import__("uuid").UUID(agent_id))
    now = datetime.now(timezone.utc)
    item = ToolApprovalRecord(
        agent_id=__import__("uuid").UUID(agent_id),
        owner_id=owner_id,
        action="file_write",
        summary="Expired approval",
        target="notes.txt",
        payload_digest="a" * 64,
        created_at=now - timedelta(minutes=10),
        expires_at=now - timedelta(minutes=5),
    )
    store.save_tool_approval(item)
    assert store.confirm_tool_approval(item.id, owner_id, now) is None
    assert store.consume_tool_approval(
        item.id, owner_id, item.agent_id, item.action, item.payload_digest, now,
    ) is False
