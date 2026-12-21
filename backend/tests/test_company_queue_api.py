import asyncio
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

import app.main as main
from app.main import app, store
from app.security import create_access_token, hash_password


def _account(email: str) -> TestClient:
    user_id = uuid4()
    store.create_user(
        user_id, email, hash_password("queue-test-password-long"),
        datetime.now(timezone.utc).isoformat(),
    )
    return TestClient(
        app, headers={"Authorization": f"Bearer {create_access_token(str(user_id))}"},
    )


def _configured_company(owner: TestClient, owner_email: str) -> UUID:
    owner_id = UUID(store.get_user_by_email(owner_email)["id"])
    for role in ("coordinator", "research", "analyst", "builder", "reviewer"):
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
    return owner_id


def test_company_queue_api_enqueues_idempotently_and_is_owner_only(monkeypatch):
    store.clear()
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_QUEUE_WORKER_ENABLED", "false")
    owner_email = f"queue-owner-{uuid4().hex}@example.test"
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_OWNER_EMAIL", owner_email)
    owner = _account(owner_email)
    owner_id = _configured_company(owner, owner_email)
    visitor = _account(f"queue-visitor-{uuid4().hex}@example.test")

    headers = {"Idempotency-Key": "company-project-0001"}
    payload = {"instruction": "Prepare a market-entry research brief."}
    created = owner.post("/api/v1/company/projects", json=payload, headers=headers)
    assert created.status_code == 202
    result = created.json()
    project_id = UUID(result["project"]["id"])
    assert result["project"]["status"] == "queued"
    assert len(result["stages"]) == 1
    assert result["stages"][0]["role_id"] == "coordinator_plan"

    duplicate = owner.post("/api/v1/company/projects", json=payload, headers=headers)
    assert duplicate.status_code == 202
    assert duplicate.json()["project"]["id"] == result["project"]["id"]
    assert len(duplicate.json()["stages"]) == 1

    conflicting = owner.post(
        "/api/v1/company/projects",
        json={"instruction": "A different project"},
        headers=headers,
    )
    assert conflicting.status_code == 409

    listed = owner.get("/api/v1/company/projects")
    assert listed.status_code == 200
    assert listed.json()[0]["id"] == result["project"]["id"]

    inspected = owner.get(f"/api/v1/company/projects/{project_id}")
    assert inspected.status_code == 200
    assert inspected.json()["stages"][0]["id"] == result["stages"][0]["id"]

    assert visitor.get("/api/v1/company/projects").status_code == 403
    assert visitor.get(f"/api/v1/company/projects/{project_id}").status_code == 403
    assert visitor.post(
        "/api/v1/company/projects", json=payload, headers=headers
    ).status_code == 403

    cancelled = owner.post(f"/api/v1/company/projects/{project_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["project"]["status"] == "cancelled"
    assert cancelled.json()["stages"][0]["status"] == "cancelled"


def test_company_queue_api_owner_decision_requires_completed_project(monkeypatch):
    store.clear()
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_QUEUE_WORKER_ENABLED", "false")
    owner_email = f"queue-decision-owner-{uuid4().hex}@example.test"
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_OWNER_EMAIL", owner_email)
    owner = _account(owner_email)
    owner_id = _configured_company(owner, owner_email)
    created = owner.post(
        "/api/v1/company/projects",
        json={"instruction": "Prepare a short product research brief."},
        headers={"Idempotency-Key": "company-project-0002"},
    )
    assert created.status_code == 202
    project_id = UUID(created.json()["project"]["id"])
    stage_id = UUID(created.json()["stages"][0]["id"])

    pending_decision = owner.put(
        f"/api/v1/company/projects/{project_id}/decision",
        json={"decision": "accepted", "owner_note": "Looks good."},
    )
    assert pending_decision.status_code == 409

    project = main.company_queue.claim_next(owner_id, "test-worker", lease_seconds=60)
    assert project is not None
    stage = main.company_queue.claim_stage(
        owner_id, project_id, "test-worker", project["fencing_token"], lease_seconds=60
    )
    assert stage is not None and UUID(stage["id"]) == stage_id
    assert main.company_queue.complete_stage(
        owner_id, project_id, stage_id, "test-worker",
        project["fencing_token"], stage["fencing_token"], '{"result":"ready"}',
    )
    assert main.company_queue.finish(
        owner_id, project_id, "test-worker", project["fencing_token"], status="completed"
    )

    accepted = owner.put(
        f"/api/v1/company/projects/{project_id}/decision",
        json={"decision": "accepted", "owner_note": "Reviewed and accepted."},
    )
    assert accepted.status_code == 200
    assert accepted.json()["project"]["status"] == "accepted"
    assert accepted.json()["project"]["decision"] == "accepted"
    assert accepted.json()["project"]["owner_note"] == "Reviewed and accepted."

    revision = owner.put(
        f"/api/v1/company/projects/{project_id}/decision",
        json={"decision": "revision_requested", "owner_note": "Please revise."},
    )
    assert revision.status_code == 409


def test_company_queue_api_retry_requires_explicit_owner_review(monkeypatch):
    store.clear()
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_QUEUE_WORKER_ENABLED", "false")
    owner_email = f"queue-retry-owner-{uuid4().hex}@example.test"
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_OWNER_EMAIL", owner_email)
    owner = _account(owner_email)
    owner_id = _configured_company(owner, owner_email)
    visitor = _account(f"queue-retry-visitor-{uuid4().hex}@example.test")
    created = owner.post(
        "/api/v1/company/projects",
        json={"instruction": "Prepare a technical research brief."},
        headers={"Idempotency-Key": "company-project-0003"},
    )
    assert created.status_code == 202
    project_id = UUID(created.json()["project"]["id"])
    stage_id = UUID(created.json()["stages"][0]["id"])

    claim = main.company_queue.claim_next(owner_id, "test-worker", lease_seconds=60)
    stage = main.company_queue.claim_stage(
        owner_id, project_id, "test-worker", claim["fencing_token"], lease_seconds=60
    )
    assert stage is not None and UUID(stage["id"]) == stage_id
    assert main.company_queue.fail_stage(
        owner_id, project_id, stage_id, "test-worker",
        claim["fencing_token"], stage["fencing_token"],
        "blocked", "The provider request may have been interrupted.",
    )
    assert main.company_queue.finish(
        owner_id, project_id, "test-worker", claim["fencing_token"],
        status="blocked", error_summary="The previous attempt was blocked.",
    )

    missing_confirmation = owner.post(
        f"/api/v1/company/projects/{project_id}/retry",
        json={"owner_note": "I reviewed the previous attempt and approve retry."},
    )
    assert missing_confirmation.status_code == 422
    denied = visitor.post(
        f"/api/v1/company/projects/{project_id}/retry",
        json={
            "confirm_reviewed": True,
            "owner_note": "I reviewed the previous attempt and approve retry.",
        },
    )
    assert denied.status_code == 403

    retried = owner.post(
        f"/api/v1/company/projects/{project_id}/retry",
        json={
            "confirm_reviewed": True,
            "owner_note": "I reviewed the previous attempt and approve retry.",
        },
    )
    assert retried.status_code == 202
    assert retried.json()["project"]["status"] == "queued"
    assert retried.json()["stages"][0]["status"] == "blocked"
    assert retried.json()["stages"][-1]["status"] == "queued"
    assert retried.json()["stages"][-1]["role_id"] == "coordinator_plan"


def test_company_queue_worker_status_is_owner_only(monkeypatch):
    store.clear()
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_QUEUE_WORKER_ENABLED", "false")
    owner_email = f"queue-status-owner-{uuid4().hex}@example.test"
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_OWNER_EMAIL", owner_email)
    owner = _account(owner_email)
    visitor = _account(f"queue-status-visitor-{uuid4().hex}@example.test")

    status_response = owner.get("/api/v1/company/queue/status")
    assert status_response.status_code == 200
    assert status_response.json() == {"enabled": False, "running": False}
    assert visitor.get("/api/v1/company/queue/status").status_code == 403


def test_company_queue_api_revision_request_creates_new_attempt(monkeypatch):
    store.clear()
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_QUEUE_WORKER_ENABLED", "false")
    owner_email = f"queue-revision-owner-{uuid4().hex}@example.test"
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_OWNER_EMAIL", owner_email)
    owner = _account(owner_email)
    owner_id = _configured_company(owner, owner_email)
    created = owner.post(
        "/api/v1/company/projects",
        json={"instruction": "Prepare a technical research and implementation brief."},
        headers={"Idempotency-Key": "company-project-revision-01"},
    )
    assert created.status_code == 202
    project_id = UUID(created.json()["project"]["id"])
    first_stage_id = UUID(created.json()["stages"][0]["id"])

    first_claim = main.company_queue.claim_next(owner_id, "revision-test-worker", lease_seconds=60)
    first_stage = main.company_queue.claim_stage(
        owner_id, project_id, "revision-test-worker",
        first_claim["fencing_token"], lease_seconds=60,
    )
    assert first_stage is not None
    assert main.company_queue.complete_stage(
        owner_id, project_id, first_stage_id, "revision-test-worker",
        first_claim["fencing_token"], first_stage["fencing_token"],
        '{"deliverable":"initial"}',
    )
    assert main.company_queue.finish(
        owner_id, project_id, "revision-test-worker",
        first_claim["fencing_token"], status="completed",
    )

    revision_note = "Add a more detailed implementation plan and validate the key assumptions."
    revision = owner.put(
        f"/api/v1/company/projects/{project_id}/decision",
        json={"decision": "revision_requested", "owner_note": revision_note},
    )
    assert revision.status_code == 200
    assert revision.json()["project"]["status"] == "queued"
    assert revision.json()["project"]["decision"] == "revision_requested"
    assert revision.json()["project"]["revision_count"] == 1
    assert len(revision.json()["stages"]) == 2
    assert revision.json()["stages"][1]["dependencies"] == [str(first_stage_id)]

    second_claim = main.company_queue.claim_next(owner_id, "revision-test-worker", lease_seconds=60)
    second_stage = main.company_queue.claim_stage(
        owner_id, project_id, "revision-test-worker",
        second_claim["fencing_token"], lease_seconds=60,
    )
    assert second_stage is not None
    assert main.company_queue.complete_stage(
        owner_id, project_id, UUID(second_stage["id"]), "revision-test-worker",
        second_claim["fencing_token"], second_stage["fencing_token"],
        '{"deliverable":"revised"}',
    )
    assert main.company_queue.finish(
        owner_id, project_id, "revision-test-worker",
        second_claim["fencing_token"], status="completed",
    )
    final = owner.get(f"/api/v1/company/projects/{project_id}")
    assert final.json()["project"]["status"] == "completed"
    assert final.json()["project"]["decision"] == "pending"
    assert final.json()["project"]["revision_count"] == 1


def test_company_worker_persists_each_employee_stage_and_final_summary(monkeypatch):
    store.clear()
    owner_email = f"queue-stage-owner-{uuid4().hex}@example.test"
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_OWNER_EMAIL", owner_email)
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_QUEUE_WORKER_ENABLED", "false")
    owner = _account(owner_email)
    owner_id = _configured_company(owner, owner_email)
    created = owner.post(
        "/api/v1/company/projects",
        json={"instruction": "Prepare a research and implementation brief."},
        headers={"Idempotency-Key": "company-stage-project-01"},
    )
    assert created.status_code == 202
    project_id = UUID(created.json()["project"]["id"])

    calls = 0

    async def fake_generate(model: str, prompt: str, credential: str | None = None) -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            return '{"subtasks": ["Research the market", "Analyze the evidence", "Prepare an implementation outline"]}'
        if calls == 2:
            return "Research findings."
        if calls == 3:
            return "Analysis findings."
        if calls == 4:
            return "Implementation outline."
        if calls == 5:
            return "Final coordinated deliverable."
        return "ACCEPTABLE FOR OWNER REVIEW. The deliverable addresses the requested scope."

    monkeypatch.setattr(main.runtime.ollama, "generate", fake_generate)
    project = main.company_queue.claim_next(owner_id, "stage-worker", lease_seconds=900)
    assert project is not None
    state = {"first": True, "previous_id": None}
    role_by_agent = {
        item["agent_id"]: item["role_id"]
        for item in store.list_company_role_assignments(owner_id)
    }

    def begin(role_id, agent, objective):
        if role_id not in {"coordinator_plan", "coordinator_synthesis", "reviewer", "company_summary"}:
            role_id = role_by_agent.get(str(agent.id), role_id)
        if state["first"]:
            state["first"] = False
        else:
            main.company_queue.create_stage(
                owner_id, project_id, role_id, agent.id, objective[:4000],
                dependencies=[state["previous_id"]] if state["previous_id"] else [],
                side_effect_possible=True,
            )
        stage = main.company_queue.claim_stage(
            owner_id, project_id, "stage-worker", project["fencing_token"], lease_seconds=900
        )
        assert stage is not None
        assert stage["agent_id"] == str(agent.id)
        return stage

    def finish(stage, result):
        assert main.company_queue.complete_stage(
            owner_id, project_id, UUID(stage["id"]), "stage-worker",
            project["fencing_token"], stage["fencing_token"], result.model_dump_json(),
        )
        state["previous_id"] = stage["id"]

    user = store.get_user_by_id(owner_id)
    result = asyncio.run(
        main._run_flagship_company_task(
            main.TaskCreate(instruction="Prepare a research and implementation brief."),
            user,
            stage_hooks={"begin": begin, "finish": finish},
        )
    )
    assert result.status == "completed"
    assert calls == 6
    stages = main.company_queue.list_stages(owner_id, project_id)
    assert [stage["role_id"] for stage in stages] == [
        "coordinator_plan", "research", "analyst", "builder",
        "coordinator_synthesis", "reviewer", "company_summary",
    ]
    assert all(stage["status"] == "completed" for stage in stages)
    assert main.company_queue.finish(
        owner_id, project_id, "stage-worker", project["fencing_token"], status="completed"
    )
    summary = __import__("json").loads(stages[-1]["output"])
    assert summary["collaboration"]["output"] == "Final coordinated deliverable."
    assert summary["review"]["output"].startswith("ACCEPTABLE FOR OWNER REVIEW")


def test_company_queue_api_owner_can_cancel_running_project(monkeypatch):
    store.clear()
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_QUEUE_WORKER_ENABLED", "false")
    owner_email = f"queue-running-cancel-owner-{uuid4().hex}@example.test"
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_OWNER_EMAIL", owner_email)
    owner = _account(owner_email)
    owner_id = _configured_company(owner, owner_email)
    created = owner.post(
        "/api/v1/company/projects",
        json={"instruction": "Prepare a research brief that can be cancelled."},
        headers={"Idempotency-Key": "company-running-cancel-01"},
    )
    assert created.status_code == 202
    project_id = UUID(created.json()["project"]["id"])

    claimed = main.company_queue.claim_next(owner_id, "active-cancel-worker", lease_seconds=60)
    assert claimed is not None
    stage = main.company_queue.claim_stage(
        owner_id, project_id, "active-cancel-worker",
        claimed["fencing_token"], lease_seconds=60,
    )
    assert stage is not None

    cancelled = owner.post(f"/api/v1/company/projects/{project_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["project"]["status"] == "cancelled"
    assert cancelled.json()["stages"][0]["status"] == "cancelled"
    assert main.company_queue.complete_stage(
        owner_id, project_id, UUID(stage["id"]), "active-cancel-worker",
        claimed["fencing_token"], stage["fencing_token"], '{"output":"late result"}',
    ) is False
    assert main.company_queue.get(owner_id, project_id)["status"] == "cancelled"


def test_company_stage_activity_is_persisted_with_owner_scope():
    store.clear()
    owner_email = f"stage-event-owner-{uuid4().hex}@example.test"
    owner = _account(owner_email)
    owner_id = UUID(store.get_user_by_email(owner_email)["id"])
    created = owner.post("/api/v1/agents", json={
        "name": "Research Employee",
        "role": "research",
        "model_provider": "ollama",
        "model_name": "test-model",
    })
    assert created.status_code == 201
    agent_id = UUID(created.json()["id"])

    main.record_company_stage_activity({
        "agent_id": str(agent_id),
        "role_id": "research",
        "sequence": 2,
        "objective": "Investigate the market and record sourced findings.",
    }, "started", owner_id)

    events = [
        event for event in store.list_activity(10, agent_id, owner_id)
        if event.event_type == "company.stage.started"
    ]
    assert len(events) == 1
    assert events[0].event_type == "company.stage.started"
    assert events[0].title == "Research employee: started"
    assert "Stage 2" in events[0].detail

    other_id = uuid4()
    other_email = f"stage-event-other-{uuid4().hex}@example.test"
    store.create_user(
        other_id, other_email, hash_password("queue-test-password-long"),
        datetime.now(timezone.utc).isoformat(),
    )
    assert store.list_activity(10, owner_id=other_id) == []



def test_company_queue_worker_runs_five_role_workflow_and_persists_every_stage(monkeypatch):
    store.clear()
    owner_email = f"queue-e2e-owner-{uuid4().hex}@example.test"
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_OWNER_EMAIL", owner_email)
    monkeypatch.setenv("AI_AGENT_WORLD_COMPANY_QUEUE_WORKER_ENABLED", "false")
    owner = _account(owner_email)
    owner_id = _configured_company(owner, owner_email)

    created = owner.post(
        "/api/v1/company/projects",
        json={"instruction": "Compare three open-source project management tools by collaboration, automation, and privacy."},
        headers={"Idempotency-Key": "company-worker-e2e-0001"},
    )
    assert created.status_code == 202
    project_id = UUID(created.json()["project"]["id"])

    calls = 0

    async def fake_generate(model: str, prompt: str, credential: str | None = None) -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            return '{"subtasks": ["Research collaboration capabilities for the three tools", "Compare automation features and limitations", "Assess privacy and data-control options"]}'
        if calls == 2:
            return "Research findings with source notes."
        if calls == 3:
            return "A structured comparison of automation capabilities."
        if calls == 4:
            return "A concise comparison report draft."
        if calls == 5:
            return "Final synthesis with trade-offs and recommendations."
        if calls == 6:
            return "ACCEPTABLE FOR OWNER REVIEW. The report covers all requested criteria."
        raise AssertionError("The workflow made an unexpected extra model call")

    async def stop_worker_idle_loop(_seconds: float) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(main.runtime.ollama, "generate", fake_generate)
    monkeypatch.setattr(main.asyncio, "sleep", stop_worker_idle_loop)

    try:
        asyncio.run(main.run_flagship_company_queue_worker())
    except asyncio.CancelledError:
        pass

    project = main.company_queue.get(owner_id, project_id)
    assert project is not None
    assert project["status"] == "completed"
    assert calls == 6

    stages = main.company_queue.list_stages(owner_id, project_id)
    assert [stage["role_id"] for stage in stages] == [
        "coordinator_plan", "research", "analyst", "builder",
        "coordinator_synthesis", "reviewer", "company_summary",
    ]
    assert all(stage["status"] == "completed" for stage in stages)
    assert all(stage["output"] for stage in stages)

    events = store.list_activity(100, owner_id=owner_id)
    stage_events = [
        event for event in events
        if event.project_id == project_id and event.event_type.startswith("company.stage.")
    ]
    assert len(stage_events) == 14
    assert {event.stage_id for event in stage_events} == {
        UUID(stage["id"]) for stage in stages
    }
    assert all(event.role_id and event.sequence for event in stage_events)

    analytics = store.usage_analytics_for_owner(owner_id, days=30)
    assert sum(agent["tasks"] for agent in analytics["agents"]) == 6
    assert {agent["agent_name"] for agent in analytics["agents"]} == {
        "Coordinator Employee", "Research Employee", "Analyst Employee",
        "Builder Employee", "Reviewer Employee",
    }
    saved_project = store.get_company_project(owner_id, project_id)
    assert saved_project is not None
    assert saved_project.status == "completed"
    assert saved_project.review is not None
    assert "ACCEPTABLE FOR OWNER REVIEW" in saved_project.review.output
