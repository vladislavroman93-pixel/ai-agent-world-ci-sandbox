from datetime import datetime, timezone
from uuid import uuid4
import time

from fastapi.testclient import TestClient

from app.main import app, runtime, store
from app.security import create_access_token, hash_password


def authenticated_client(email: str) -> tuple[TestClient, str]:
    user_id = uuid4()
    store.create_user(
        user_id,
        email,
        hash_password("test-password-long"),
        datetime.now(timezone.utc).isoformat(),
    )
    client = TestClient(app)
    client.headers.update({"Authorization": f"Bearer {create_access_token(str(user_id))}"})
    return client, str(user_id)


def test_agent_conversation_persists_user_and_assistant_messages(monkeypatch) -> None:
    client, _ = authenticated_client(f"conversation-{uuid4().hex}@example.com")
    created_agent = client.post(
        "/api/v1/agents",
        json={
            "name": "Conversation employee",
            "model_provider": "ollama",
            "model_name": "test-model",
        },
    )
    assert created_agent.status_code == 201
    agent_id = created_agent.json()["id"]

    prompts: list[str] = []

    async def fake_generate(model: str, prompt: str, credential: str | None = None) -> str:
        assert "CURRENT USER MESSAGE:" in prompt
        prompts.append(prompt)
        return f"Reply {len(prompts)}. I can continue our conversation."

    monkeypatch.setattr(runtime.ollama, "generate", fake_generate)

    created = client.post(
        f"/api/v1/agents/{agent_id}/conversations",
        json={"title": "Planning"},
    )
    assert created.status_code == 201
    conversation_id = created.json()["id"]

    sent = client.post(
        f"/api/v1/conversations/{conversation_id}/messages",
        json={"content": "Help me plan the next task."},
    )
    assert sent.status_code == 202
    task_id = sent.json()["id"]
    latest = sent.json()
    for _ in range(100):
        latest = client.get(f"/api/v1/tasks/{task_id}").json()
        if latest["status"] != "running":
            break
        time.sleep(0.02)
    assert latest["status"] == "completed"

    messages = client.get(f"/api/v1/conversations/{conversation_id}/messages")
    assert messages.status_code == 200
    assert [item["role"] for item in messages.json()] == ["user", "assistant"]
    assert messages.json()[0]["content"] == "Help me plan the next task."
    assert messages.json()[0]["task_id"] == task_id
    assert messages.json()[1]["content"] == "Reply 1. I can continue our conversation."
    assert messages.json()[1]["task_id"] == task_id

    second = client.post(
        f"/api/v1/conversations/{conversation_id}/messages",
        json={"content": "Please remember the plan we just discussed."},
    )
    assert second.status_code == 202
    second_id = second.json()["id"]
    latest = second.json()
    for _ in range(100):
        latest = client.get(f"/api/v1/tasks/{second_id}").json()
        if latest["status"] != "running":
            break
        time.sleep(0.02)
    assert latest["status"] == "completed"
    assert "USER: Help me plan the next task." in prompts[1]
    assert "ASSISTANT: Reply 1. I can continue our conversation." in prompts[1]
    messages = client.get(f"/api/v1/conversations/{conversation_id}/messages")
    assert [item["role"] for item in messages.json()] == ["user", "assistant", "user", "assistant"]


def test_conversation_is_not_visible_to_another_owner() -> None:
    owner_client, _ = authenticated_client(f"owner-{uuid4().hex}@example.com")
    created_agent = owner_client.post(
        "/api/v1/agents",
        json={"name": "Private employee"},
    )
    assert created_agent.status_code == 201
    conversation = owner_client.post(
        f"/api/v1/agents/{created_agent.json()['id']}/conversations",
        json={"title": "Private"},
    )
    assert conversation.status_code == 201

    other_client, _ = authenticated_client(f"other-{uuid4().hex}@example.com")
    response = other_client.get(
        f"/api/v1/conversations/{conversation.json()['id']}/messages"
    )
    assert response.status_code == 404


def test_conversation_message_rejects_stopped_or_unconfigured_agent() -> None:
    client, _ = authenticated_client(f"blocked-{uuid4().hex}@example.com")
    created_agent = client.post(
        "/api/v1/agents",
        json={"name": "Unconfigured employee"},
    )
    assert created_agent.status_code == 201
    conversation = client.post(
        f"/api/v1/agents/{created_agent.json()['id']}/conversations",
        json={"title": "Setup required"},
    )
    assert conversation.status_code == 201

    response = client.post(
        f"/api/v1/conversations/{conversation.json()['id']}/messages",
        json={"content": "Are you ready?"},
    )
    assert response.status_code == 409



def test_conversation_history_limit_returns_newest_messages(tmp_path) -> None:
    from app.conversations import AgentConversation, AgentConversationMessage, ConversationStore

    owner_id = uuid4()
    agent_id = uuid4()
    conversation_store = ConversationStore(str(tmp_path / "conversations.db"))
    conversation = conversation_store.create(
        AgentConversation(owner_id=owner_id, agent_id=agent_id, title="History")
    )
    for index in range(5):
        conversation_store.add_message(
            AgentConversationMessage(
                conversation_id=conversation.id,
                owner_id=owner_id,
                role="user",
                content=f"Message {index}",
            )
        )

    latest = conversation_store.list_messages(conversation.id, owner_id, limit=2)
    assert [item.content for item in latest] == ["Message 3", "Message 4"]


def test_interrupted_conversation_task_gets_one_recovery_reply(tmp_path) -> None:
    from app.conversations import AgentConversation, AgentConversationMessage, ConversationStore

    owner_id = uuid4()
    agent_id = uuid4()
    task_id = uuid4()
    conversation_store = ConversationStore(str(tmp_path / "recovery.db"))
    conversation = conversation_store.create(
        AgentConversation(owner_id=owner_id, agent_id=agent_id, title="Interrupted work")
    )
    conversation_store.add_message(
        AgentConversationMessage(
            conversation_id=conversation.id,
            owner_id=owner_id,
            role="user",
            content="Please complete this task.",
            task_id=task_id,
        )
    )

    assert conversation_store.recover_interrupted_task(
        task_id, owner_id, "The backend restarted before this task could finish."
    )
    assert not conversation_store.recover_interrupted_task(
        task_id, owner_id, "A duplicate recovery must not be added."
    )

    messages = conversation_store.list_messages(conversation.id, owner_id)
    assert [message.role for message in messages] == ["user", "assistant"]
    assert messages[-1].task_id == task_id
    assert "backend restarted" in messages[-1].content
