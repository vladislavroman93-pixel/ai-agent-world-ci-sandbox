import time
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from app.file_sandbox import AgentSandboxManager
from app.main import app, store, runtime
import app.main as main_module
from app.security import create_access_token, hash_password

client = TestClient(app)


def setup_function():
    store.clear()
    user_id = uuid4()
    store.create_user(
        user_id,
        f"files-{uuid4().hex}@example.com",
        hash_password("test-password-long"),
        datetime.now(timezone.utc).isoformat(),
    )
    client.headers.update({"Authorization": f"Bearer {create_access_token(str(user_id))}"})


def _create_agent(name, permissions, *, configured_model=False):
    payload = {"name": name, "permissions": permissions}
    if configured_model:
        payload.update({"model_provider": "ollama", "model_name": "qwen2.5"})
    response = client.post("/api/v1/agents", json=payload)
    assert response.status_code == 201
    return response.json()


def test_owner_can_read_utf8_file_from_agent_workspace(tmp_path, monkeypatch):
    manager = AgentSandboxManager(tmp_path / "agent-files")
    monkeypatch.setattr(main_module, "sandbox_manager", manager)
    agent = _create_agent("File reader", {"file_read": True})
    owner_id = UUID(client.get("/api/v1/auth/me").json()["id"])
    with manager.open_agent(owner_id, UUID(agent["id"])) as sandbox:
        (sandbox.root / "brief.txt").write_text("Hello from the agent workspace.", encoding="utf-8")

    response = client.get(
        f"/api/v1/agents/{agent['id']}/files/read",
        params={"path": "brief.txt"},
    )
    assert response.status_code == 200
    assert response.json() == {"path": "brief.txt", "content": "Hello from the agent workspace."}
    assert any(item.event_type == "agent.file.read" for item in store.list_activity(owner_id=owner_id))


def test_file_read_is_denied_without_permission(tmp_path, monkeypatch):
    manager = AgentSandboxManager(tmp_path / "agent-files")
    monkeypatch.setattr(main_module, "sandbox_manager", manager)
    agent = _create_agent("No file reader", {})
    response = client.get(
        f"/api/v1/agents/{agent['id']}/files/read",
        params={"path": "brief.txt"},
    )
    assert response.status_code == 403
    assert any(item.event_type == "agent.file.read.denied" for item in store.list_activity())


def test_owner_approval_is_bound_to_exact_file_path_and_content(tmp_path, monkeypatch):
    manager = AgentSandboxManager(tmp_path / "agent-files")
    monkeypatch.setattr(main_module, "sandbox_manager", manager)
    agent = _create_agent("File writer", {"file_write": True})
    path = "summary.txt"
    content = "Exact approved content"

    requested = client.post(
        f"/api/v1/agents/{agent['id']}/tool-approvals",
        json={
            "action": "file_write",
            "summary": "Save a summary",
            "target": path,
            "payload_preview": content,
        },
    )
    assert requested.status_code == 201
    approval_id = requested.json()["id"]
    confirmed = client.post(f"/api/v1/tool-approvals/{approval_id}/confirm")
    assert confirmed.status_code == 200

    written = client.post(
        f"/api/v1/agents/{agent['id']}/files/write",
        json={"path": path, "content": content, "approval_id": approval_id},
    )
    assert written.status_code == 200
    assert written.json() == {"written": True, "path": path}

    owner_id = UUID(client.get("/api/v1/auth/me").json()["id"])
    with manager.open_agent(owner_id, UUID(agent["id"])) as sandbox:
        assert (sandbox.root / path).read_text(encoding="utf-8") == content
    assert any(item.event_type == "agent.file.write" for item in store.list_activity(owner_id=owner_id))


def test_file_write_rejects_content_different_from_approved_payload(tmp_path, monkeypatch):
    manager = AgentSandboxManager(tmp_path / "agent-files")
    monkeypatch.setattr(main_module, "sandbox_manager", manager)
    agent = _create_agent("Strict writer", {"file_write": True})
    requested = client.post(
        f"/api/v1/agents/{agent['id']}/tool-approvals",
        json={
            "action": "file_write",
            "summary": "Save",
            "target": "summary.txt",
            "payload_preview": "Approved version",
        },
    )
    approval_id = requested.json()["id"]
    assert client.post(f"/api/v1/tool-approvals/{approval_id}/confirm").status_code == 200

    response = client.post(
        f"/api/v1/agents/{agent['id']}/files/write",
        json={"path": "summary.txt", "content": "Changed after approval", "approval_id": approval_id},
    )
    assert response.status_code == 409
    owner_id = UUID(client.get("/api/v1/auth/me").json()["id"])
    with manager.open_agent(owner_id, UUID(agent["id"])) as sandbox:
        assert not (sandbox.root / "summary.txt").exists()


def test_agent_task_runtime_can_read_its_own_workspace(tmp_path, monkeypatch):
    manager = AgentSandboxManager(tmp_path / "agent-files")
    monkeypatch.setattr(main_module, "sandbox_manager", manager)
    agent = _create_agent(
        "Runtime file reader",
        {"file_read": True},
        configured_model=True,
    )
    owner_id = UUID(client.get("/api/v1/auth/me").json()["id"])
    with manager.open_agent(owner_id, UUID(agent["id"])) as sandbox:
        (sandbox.root / "task.txt").write_text("Runtime can read this private note.", encoding="utf-8")

    calls = []

    async def fake_generate(model, prompt, credential=None):
        calls.append(prompt)
        if len(calls) == 1:
            return '{"tool":"file_read","path":"task.txt"}'
        assert "Runtime can read this private note." in prompt
        return "I read the private note."

    monkeypatch.setattr(runtime.ollama, "generate", fake_generate)
    task = client.post(
        f"/api/v1/agents/{agent['id']}/tasks",
        json={"instruction": "Read task.txt"},
    )
    assert task.status_code == 202
    final = task.json()
    for _ in range(100):
        final = client.get(f"/api/v1/tasks/{task.json()['id']}").json()
        if final["status"] != "running":
            break
        time.sleep(0.01)
    assert final["status"] == "completed"
    assert final["output"] == "I read the private note."
    assert len(calls) == 2
    owner_id = UUID(client.get("/api/v1/auth/me").json()["id"])
    assert any(item.event_type == "agent.file.read" for item in store.list_activity(owner_id=owner_id))
