from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

import app.main as main
from app.main import app, store
from app.schemas import TaskRecord
from app.security import create_access_token, hash_password


def _account(email: str) -> TestClient:
    user_id = uuid4()
    store.create_user(
        user_id, email, hash_password("test-password-long"),
        datetime.now(timezone.utc).isoformat(),
    )
    return TestClient(
        app, headers={"Authorization": f"Bearer {create_access_token(str(user_id))}"},
    )


def _create_agent(client: TestClient, name: str) -> str:
    response = client.post("/api/v1/agents", json={
        "name": name,
        "role": "Company test role",
        "model_provider": "unconfigured",
    })
    assert response.status_code == 201
    return response.json()["id"]


def test_flagship_company_roles_are_fixed_and_owner_only(monkeypatch):
    store.clear()
    owner_email = f"founder-{uuid4().hex}@example.test"
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_OWNER_EMAIL", owner_email)
    owner = _account(owner_email)
    other = _account(f"visitor-{uuid4().hex}@example.test")

    roles = owner.get("/api/v1/company/roles")
    assert roles.status_code == 200
    assert [item["role_id"] for item in roles.json()] == [
        "coordinator", "research", "analyst", "builder", "reviewer"
    ]
    assert all(item["agent_id"] is None for item in roles.json())
    assert other.get("/api/v1/company/roles").status_code == 403


def test_flagship_company_owner_can_assign_owned_agents_to_unique_roles(monkeypatch):
    store.clear()
    owner_email = f"founder-{uuid4().hex}@example.test"
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_OWNER_EMAIL", owner_email)
    owner = _account(owner_email)
    other = _account(f"other-{uuid4().hex}@example.test")
    research_agent_id = _create_agent(owner, "Research employee")
    other_agent_id = _create_agent(other, "Not our employee")

    assigned = owner.put(
        "/api/v1/company/roles/research/assignment",
        json={"agent_id": research_agent_id},
    )
    assert assigned.status_code == 200
    assert assigned.json()["agent_id"] == research_agent_id
    assert assigned.json()["agent_name"] == "Research employee"

    roles = owner.get("/api/v1/company/roles").json()
    research = next(item for item in roles if item["role_id"] == "research")
    assert research["agent_id"] == research_agent_id

    duplicate_role = owner.put(
        "/api/v1/company/roles/analyst/assignment",
        json={"agent_id": research_agent_id},
    )
    assert duplicate_role.status_code == 409

    foreign_agent = owner.put(
        "/api/v1/company/roles/builder/assignment",
        json={"agent_id": other_agent_id},
    )
    assert foreign_agent.status_code == 404

    removed = owner.delete("/api/v1/company/roles/research/assignment")
    assert removed.status_code == 200
    assert removed.json() == {"removed": True, "role_id": "research"}


def test_flagship_company_routes_are_disabled_without_owner_configuration(monkeypatch):
    store.clear()
    monkeypatch.delenv("AI_AGENT_WORLD_COMPANY_OWNER_EMAIL", raising=False)
    account = _account(f"account-{uuid4().hex}@example.test")
    response = account.get("/api/v1/company/roles")
    assert response.status_code == 503

def test_flagship_company_runs_coordinator_workers_and_independent_review(monkeypatch):
    store.clear()
    owner_email = f"founder-{uuid4().hex}@example.test"
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_OWNER_EMAIL", owner_email)
    owner = _account(owner_email)
    owner_id = UUID(store.get_user_by_email(owner_email)["id"])
    roles = ["coordinator", "research", "analyst", "builder", "reviewer"]
    for role in roles:
        created = owner.post("/api/v1/agents", json={
            "name": f"{role.title()} Employee",
            "role": role,
            "model_provider": "ollama",
            "model_name": "test-model",
        })
        assert created.status_code == 201
        assigned = owner.put(
            f"/api/v1/company/roles/{role}/assignment",
            json={"agent_id": created.json()["id"]},
        )
        assert assigned.status_code == 200

    calls = []
    async def fake_execute(agent, instruction, memories=None, **kwargs):
        calls.append((agent.name, instruction))
        if "independent quality reviewer" in instruction:
            output = "NEEDS REVISION: add one missing evidence source. Owner decision required."
        elif 'Return only valid JSON with this shape' in instruction:
            output = '{"subtasks": ["Research the topic", "Analyze the evidence", "Prepare the deliverable"]}'
        elif "Synthesize the workers" in instruction:
            output = "Combined company deliverable for owner review."
        else:
            output = f"Completed by {agent.name}."
        return TaskRecord(agent_id=agent.id, instruction=instruction[:2000], status="completed", output=output)
    monkeypatch.setattr(main.runtime, "execute", fake_execute)

    response = owner.post("/api/v1/company/tasks", json={"instruction": "Prepare a market-entry research brief."})
    assert response.status_code == 201
    result = response.json()
    assert result["status"] == "completed"
    assert result["review"]["output"].startswith("NEEDS REVISION")
    assert "owner" in result["review_note"].lower()
    assert len(result["collaboration"]["runs"]) == 5
    assert len(calls) == 6
    reviewer_id = UUID(result["review"]["agent_id"])
    assert store.list_tasks_for_agent(reviewer_id, 10)
    events = store.list_activity(20, None, owner_id)
    assert any(event.event_type == "company.task.completed" for event in events)
    project_id = result["id"]
    history = owner.get("/api/v1/company/tasks")
    assert history.status_code == 200
    assert len(history.json()) == 1
    assert history.json()[0]["decision"] == "pending"
    visitor = _account(f"visitor-{uuid4().hex}@example.test")
    assert visitor.get("/api/v1/company/tasks").status_code == 403
    decision = owner.put(
        f"/api/v1/company/tasks/{project_id}/decision",
        json={"decision": "revision_requested", "owner_note": "Please add one more source."},
    )
    assert decision.status_code == 200
    assert decision.json()["decision"] == "revision_requested"
    assert decision.json()["owner_note"] == "Please add one more source."
    assert owner.get("/api/v1/company/tasks").json()[0]["decision"] == "revision_requested"


def test_flagship_company_task_requires_all_roles_before_execution(monkeypatch):
    store.clear()
    owner_email = f"founder-{uuid4().hex}@example.test"
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_OWNER_EMAIL", owner_email)
    owner = _account(owner_email)
    response = owner.post("/api/v1/company/tasks", json={"instruction": "Prepare a research brief."})
    assert response.status_code == 409
    assert "coordinator" in response.json()["detail"]

def test_company_project_acceptance_is_owner_only_and_requires_completed_status(monkeypatch):
    store.clear()
    owner_email = f"founder-{uuid4().hex}@example.test"
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_OWNER_EMAIL", owner_email)
    owner = _account(owner_email)
    owner_id = UUID(store.get_user_by_email(owner_email)["id"])
    from app.schemas import CompanyTaskRecord
    project = CompanyTaskRecord(instruction="Test project", status="blocked")
    store.save_company_project(owner_id, project)
    blocked_accept = owner.put(
        f"/api/v1/company/tasks/{project.id}/decision",
        json={"decision": "accepted"},
    )
    assert blocked_accept.status_code == 409
    visitor = _account(f"visitor-{uuid4().hex}@example.test")
    denied = visitor.put(
        f"/api/v1/company/tasks/{project.id}/decision",
        json={"decision": "rejected"},
    )
    assert denied.status_code == 403
    assert owner.get("/api/v1/company/tasks").json()[0]["decision"] == "pending"


def test_company_project_store_is_scoped_to_owner():
    store.clear()
    first_owner = _account(f"owner-{uuid4().hex}@example.test")
    second_owner = _account(f"owner-{uuid4().hex}@example.test")
    first_id = UUID(store.get_user_by_email(first_owner.get("/api/v1/auth/me").json()["email"])["id"])
    from app.schemas import CompanyTaskRecord
    project = CompanyTaskRecord(instruction="Private work", status="completed")
    store.save_company_project(first_id, project)
    assert store.list_company_projects(first_id) == [project]
    second_id = UUID(store.get_user_by_email(second_owner.get("/api/v1/auth/me").json()["email"])["id"])
    assert store.list_company_projects(second_id) == []
    assert store.get_company_project(second_id, project.id) is None



def test_coordinator_plan_parser_accepts_json_inside_model_prose_and_fences():
    plan, error = main.parse_collaboration_plan_output(
        'Here is the requested plan:\n```json\n{"subtasks":["Research","Analyze","Build"]}\n```\n',
        3,
    )
    assert error == ""
    assert plan is not None
    assert plan.subtasks == ["Research", "Analyze", "Build"]


def test_coordinator_plan_parser_rejects_wrong_worker_count():
    plan, error = main.parse_collaboration_plan_output(
        '{"subtasks":["Research","Analyze"]}',
        3,
    )
    assert plan is None
    assert "different number" in error
