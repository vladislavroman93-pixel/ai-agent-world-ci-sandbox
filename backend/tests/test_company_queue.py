from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest

from app.company_queue import CompanyQueue, CompanyQueueConflict, CompanyQueueNotFound
from app.storage import SQLiteStore
from app.schemas import AgentRecord


def _store(tmp_path):
    store = SQLiteStore(str(tmp_path / "company-queue.sqlite3"))
    owner_id = uuid4()
    store.create_user(owner_id, f"{owner_id.hex}@example.test", "hash", datetime.now(timezone.utc).isoformat())
    return store, owner_id


def _agent_id(store, owner_id):
    agent = AgentRecord(
        name="Queue test employee",
        role="Queue test role",
        model_provider="ollama",
        model_name="local-model",
    )
    store.save_agent(agent, owner_id)
    return agent.id


def _enqueue(queue, owner_id, key="request-key-0001", now=None):
    return queue.enqueue(
        owner_id,
        "Prepare a research and implementation brief.",
        {
            "coordinator": {"agent_id": "fixed-test-agent", "provider": "ollama", "model": "local-model"},
            "research": {"agent_id": "fixed-test-agent", "provider": "ollama", "model": "local-model"},
        },
        key,
        now=now,
    )


def test_enqueue_is_durable_and_idempotent_after_store_recreation(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    created = _enqueue(queue, owner_id)
    duplicate = _enqueue(queue, owner_id)

    assert duplicate["id"] == created["id"]
    assert duplicate["status"] == "queued"

    reopened = CompanyQueue(SQLiteStore(str(tmp_path / "company-queue.sqlite3")))
    persisted = reopened.get(owner_id, UUID(created["id"]))
    assert persisted is not None
    assert persisted["instruction"] == "Prepare a research and implementation brief."
    assert persisted["role_snapshot"]["coordinator"]["provider"] == "ollama"


def test_only_one_active_project_per_owner_but_other_owner_isolated(tmp_path):
    store, owner_id = _store(tmp_path)
    other_owner = uuid4()
    store.create_user(other_owner, f"{other_owner.hex}@example.test", "hash", datetime.now(timezone.utc).isoformat())
    queue = CompanyQueue(store)

    first = _enqueue(queue, owner_id)
    with pytest.raises(CompanyQueueConflict):
        _enqueue(queue, owner_id, "request-key-0002")

    other = _enqueue(queue, other_owner, "request-key-0003")
    queue.create_stage(owner_id, UUID(first["id"]), "coordinator", _agent_id(store, owner_id), "Run the first project.")
    queue.create_stage(other_owner, UUID(other["id"]), "coordinator", _agent_id(store, other_owner), "Run the other project.")
    assert first["owner_id"] == str(owner_id)
    assert other["owner_id"] == str(other_owner)
    assert queue.get(other_owner, UUID(first["id"])) is None
    assert queue.list(other_owner) == [other]
    other_claim = queue.claim_next(other_owner, "other-company-worker", lease_seconds=30)
    first_claim = queue.claim_next(owner_id, "flagship-company-worker", lease_seconds=30)
    assert other_claim["id"] == other["id"]
    assert first_claim["id"] == first["id"]


def test_atomic_claim_allows_only_one_worker_to_claim_project(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    project = _enqueue(queue, owner_id)
    queue.create_stage(owner_id, UUID(project["id"]), "coordinator", _agent_id(store, owner_id), "Run the queued project.")

    def claim(worker):
        return queue.claim_next(owner_id, worker, lease_seconds=30)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(claim, ["worker-alpha", "worker-bravo"]))

    claimed = [item for item in results if item is not None]
    assert len(claimed) == 1
    assert claimed[0]["status"] == "running"
    assert claimed[0]["attempt"] == 1
    assert claimed[0]["fencing_token"] == 1


def test_safe_expired_lease_is_requeued_and_stale_worker_is_fenced(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    now = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
    project = _enqueue(queue, owner_id, now=now)
    stage = queue.create_stage(
        owner_id, UUID(project["id"]), "research",
        _agent_id(store, owner_id), "Collect and summarize evidence.",
    )
    first_claim = queue.claim_next(owner_id, "worker-alpha", lease_seconds=5, now=now)
    first_stage = queue.claim_stage(
        owner_id, UUID(project["id"]), "worker-alpha",
        first_claim["fencing_token"], lease_seconds=5, now=now,
    )
    assert first_stage["id"] == stage["id"]

    recovered = queue.recover_expired_leases(now + timedelta(seconds=6))
    assert recovered == {"requeued": 1, "blocked": 0}

    second_claim = queue.claim_next(owner_id, "worker-bravo", lease_seconds=30, now=now + timedelta(seconds=7))
    second_stage = queue.claim_stage(
        owner_id, UUID(project["id"]), "worker-bravo",
        second_claim["fencing_token"], lease_seconds=30, now=now + timedelta(seconds=7),
    )
    assert second_stage["attempt"] == 2

    stale_write = queue.complete_stage(
        owner_id, UUID(project["id"]), UUID(stage["id"]),
        "worker-alpha", first_claim["fencing_token"], first_stage["fencing_token"],
        "Stale output", now=now + timedelta(seconds=8),
    )
    current_write = queue.complete_stage(
        owner_id, UUID(project["id"]), UUID(stage["id"]),
        "worker-bravo", second_claim["fencing_token"], second_stage["fencing_token"],
        "Verified output", now=now + timedelta(seconds=8),
    )
    assert stale_write is False
    assert current_write is True
    assert queue.list_stages(owner_id, UUID(project["id"]))[0]["output"] == "Verified output"


def test_uncertain_external_side_effect_is_blocked_not_replayed(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    now = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
    project = _enqueue(queue, owner_id, now=now)
    project_id = UUID(project["id"])
    queue.create_stage(
        owner_id, project_id, "builder", _agent_id(store, owner_id), "Perform an external write.",
        side_effect_possible=True,
    )
    claim = queue.claim_next(owner_id, "worker-alpha", lease_seconds=5, now=now)
    queue.claim_stage(owner_id, project_id, "worker-alpha", claim["fencing_token"], 5, now)

    recovered = queue.recover_expired_leases(now + timedelta(seconds=6))
    assert recovered == {"requeued": 0, "blocked": 1}
    assert queue.get(owner_id, project_id)["status"] == "blocked"
    assert queue.list_stages(owner_id, project_id)[0]["status"] == "blocked"


def test_cancel_prevents_queued_project_from_being_claimed(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    project = _enqueue(queue, owner_id)
    project_id = UUID(project["id"])
    queue.create_stage(owner_id, project_id, "research", _agent_id(store, owner_id), "Research safely.")

    assert queue.cancel(owner_id, project_id) is True
    assert queue.get(owner_id, project_id)["status"] == "cancelled"
    assert queue.list_stages(owner_id, project_id)[0]["status"] == "cancelled"
    assert queue.claim_next(owner_id, "worker-alpha", lease_seconds=30) is None
    assert queue.cancel(owner_id, project_id) is False


def test_stage_and_project_operations_are_owner_scoped(tmp_path):
    store, owner_id = _store(tmp_path)
    other_owner = uuid4()
    store.create_user(other_owner, f"{other_owner.hex}@example.test", "hash", datetime.now(timezone.utc).isoformat())
    queue = CompanyQueue(store)
    project = _enqueue(queue, owner_id)
    project_id = UUID(project["id"])

    assert queue.get(other_owner, project_id) is None
    assert queue.list(other_owner) == []
    assert queue.cancel(other_owner, project_id) is False
    with pytest.raises(CompanyQueueNotFound):
        queue.create_stage(other_owner, project_id, "builder", uuid4(), "Not allowed.")
    with pytest.raises(CompanyQueueNotFound):
        queue.list_stages(other_owner, project_id)


def test_invalid_lease_and_unbounded_input_are_rejected(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    with pytest.raises(ValueError):
        queue.enqueue(owner_id, " ", {"coordinator": {}}, "request-key-0001")
    with pytest.raises(ValueError):
        queue.enqueue(owner_id, "valid task", {"coordinator": {}}, "short")
    with pytest.raises(ValueError):
        queue.claim_next(owner_id, "worker-alpha", lease_seconds=1)


def test_reusing_idempotency_key_for_different_request_is_rejected(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    _enqueue(queue, owner_id)
    with pytest.raises(CompanyQueueConflict):
        queue.enqueue(
            owner_id,
            "A different instruction",
            {"coordinator": {"agent_id": str(uuid4())}},
            "request-key-0001",
        )


def test_expired_worker_cannot_write_even_before_recovery_runs(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    now = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
    project = _enqueue(queue, owner_id, now=now)
    project_id = UUID(project["id"])
    stage = queue.create_stage(owner_id, project_id, "research", _agent_id(store, owner_id), "Gather evidence.")
    claim = queue.claim_next(owner_id, "worker-alpha", lease_seconds=5, now=now)
    claimed_stage = queue.claim_stage(
        owner_id, project_id, "worker-alpha", claim["fencing_token"],
        lease_seconds=5, now=now,
    )
    assert claimed_stage["id"] == stage["id"]
    assert queue.complete_stage(
        owner_id, project_id, UUID(stage["id"]), "worker-alpha",
        claim["fencing_token"], claimed_stage["fencing_token"],
        "Late result", now=now + timedelta(seconds=6),
    ) is False
    assert queue.finish(
        owner_id, project_id, "worker-alpha", claim["fencing_token"],
        now=now + timedelta(seconds=6),
    ) is False


def test_stages_run_sequentially_and_project_finishes_only_after_all_stages(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    project = _enqueue(queue, owner_id)
    project_id = UUID(project["id"])
    first = queue.create_stage(owner_id, project_id, "research", _agent_id(store, owner_id), "Collect sources.")
    second = queue.create_stage(
        owner_id, project_id, "analyst", _agent_id(store, owner_id), "Analyze sources.",
        dependencies=[first["id"]],
    )
    claim = queue.claim_next(owner_id, "worker-alpha", lease_seconds=60)
    first_claim = queue.claim_stage(owner_id, project_id, "worker-alpha", claim["fencing_token"])
    assert first_claim["id"] == first["id"]
    assert queue.claim_stage(owner_id, project_id, "worker-alpha", claim["fencing_token"]) is None
    assert queue.finish(owner_id, project_id, "worker-alpha", claim["fencing_token"]) is False

    assert queue.complete_stage(
        owner_id, project_id, UUID(first["id"]), "worker-alpha",
        claim["fencing_token"], first_claim["fencing_token"], "Sources collected.",
    ) is True
    second_claim = queue.claim_stage(owner_id, project_id, "worker-alpha", claim["fencing_token"])
    assert second_claim["id"] == second["id"]
    assert queue.complete_stage(
        owner_id, project_id, UUID(second["id"]), "worker-alpha",
        claim["fencing_token"], second_claim["fencing_token"], "Analysis completed.",
    ) is True
    assert queue.finish(owner_id, project_id, "worker-alpha", claim["fencing_token"]) is True
    assert queue.get(owner_id, project_id)["status"] == "completed"


def test_stage_cannot_depend_on_another_projects_stage(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    first_project = _enqueue(queue, owner_id)
    first_stage = queue.create_stage(
        owner_id, UUID(first_project["id"]), "research", _agent_id(store, owner_id), "Collect sources."
    )
    # A second project can be enqueued once the first is terminal.
    claim = queue.claim_next(owner_id, "worker-alpha", lease_seconds=30)
    assert claim is not None
    assert queue.finish(owner_id, UUID(first_project["id"]), "worker-alpha", claim["fencing_token"], status="failed")
    second_project = _enqueue(queue, owner_id, "request-key-0002")
    with pytest.raises(CompanyQueueConflict):
        queue.create_stage(
            owner_id, UUID(second_project["id"]), "analyst", _agent_id(store, owner_id),
            "Analyze unrelated sources.", dependencies=[first_stage["id"]],
        )


def test_stage_with_unmet_dependency_is_not_claimed(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    project = _enqueue(queue, owner_id)
    project_id = UUID(project["id"])
    prerequisite = queue.create_stage(
        owner_id, project_id, "research", _agent_id(store, owner_id), "Collect sources."
    )
    queue.create_stage(
        owner_id, project_id, "analyst", _agent_id(store, owner_id), "Analyze sources.",
        dependencies=[prerequisite["id"]],
    )
    claim = queue.claim_next(owner_id, "worker-alpha", lease_seconds=60)
    prerequisite_claim = queue.claim_stage(
        owner_id, project_id, "worker-alpha", claim["fencing_token"]
    )
    assert prerequisite_claim["id"] == prerequisite["id"]
    with store._connect() as db:
        db.execute(
            "UPDATE company_work_stages SET status = 'failed' WHERE id = ?",
            (prerequisite["id"],),
        )
    assert queue.claim_stage(
        owner_id, project_id, "worker-alpha", claim["fencing_token"]
    ) is None


def test_lease_renewal_extends_project_and_active_stage(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    now = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
    project = _enqueue(queue, owner_id, now=now)
    project_id = UUID(project["id"])
    stage = queue.create_stage(owner_id, project_id, "research", _agent_id(store, owner_id), "Gather evidence.", now=now)
    claim = queue.claim_next(owner_id, "worker-alpha", lease_seconds=5, now=now)
    stage_claim = queue.claim_stage(
        owner_id, project_id, "worker-alpha", claim["fencing_token"],
        lease_seconds=5, now=now,
    )
    renewed_at = now + timedelta(seconds=3)
    assert queue.renew_lease(
        owner_id, project_id, "worker-alpha", claim["fencing_token"],
        lease_seconds=30, now=renewed_at,
    ) is True
    assert queue.complete_stage(
        owner_id, project_id, UUID(stage["id"]), "worker-alpha",
        claim["fencing_token"], stage_claim["fencing_token"],
        "Completed after renewal.", now=now + timedelta(seconds=20),
    ) is True


def test_schema_v6_database_upgrades_to_provider_connection_schema_v13(tmp_path):
    store, _owner_id = _store(tmp_path)
    with store._connect() as db:
        db.execute("DROP TABLE company_work_stages")
        db.execute("DROP TABLE company_work_items")
        db.execute("PRAGMA user_version = 6")

    upgraded = SQLiteStore(str(tmp_path / "company-queue.sqlite3"))
    with upgraded._connect() as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row["name"] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        columns = {
            row["name"] for row in db.execute("PRAGMA table_info(company_work_items)").fetchall()
        }
    assert version == 15
    provider_columns = {row["name"] for row in db.execute("PRAGMA table_info(provider_connections)").fetchall()}
    assert "provider_id" in provider_columns
    user_columns = {row["name"] for row in db.execute("PRAGMA table_info(users)").fetchall()}
    assert "token_version" in user_columns
    assert "email_verified" in user_columns
    assert "auth_action_tokens" in tables
    assert "owner_daily_usage" in tables
    assert "revoked_access_tokens" in tables
    assert "company_work_items" in tables
    assert "company_work_stages" in tables
    assert "revision_count" in columns


def test_company_stage_cannot_use_another_owners_agent(tmp_path):
    store, owner_id = _store(tmp_path)
    other_owner = uuid4()
    store.create_user(other_owner, f"{other_owner.hex}@example.test", "hash", datetime.now(timezone.utc).isoformat())
    queue = CompanyQueue(store)
    project = _enqueue(queue, owner_id)
    foreign_agent_id = _agent_id(store, other_owner)

    with pytest.raises(CompanyQueueConflict):
        queue.create_stage(
            owner_id, UUID(project["id"]), "builder", foreign_agent_id,
            "Build the approved deliverable.",
        )


def test_retry_requires_owner_review_and_requeues_blocked_stage(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    now = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
    coordinator_id = _agent_id(store, owner_id)
    project = queue.enqueue(
        owner_id, "Prepare a research and implementation brief.",
        {"coordinator": {
            "agent_id": str(coordinator_id),
            "model_provider": "ollama",
            "model_name": "local-model",
        }},
        "retry-owner-review-0001", now=now,
    )
    project_id = UUID(project["id"])
    stage = queue.create_stage(
        owner_id, project_id, "coordinator_plan", coordinator_id,
        "Run the company workflow.", side_effect_possible=True, now=now,
    )
    claim = queue.claim_next(owner_id, "worker-alpha", lease_seconds=5, now=now)
    stage_claim = queue.claim_stage(
        owner_id, project_id, "worker-alpha", claim["fencing_token"],
        lease_seconds=5, now=now,
    )
    assert stage_claim["id"] == stage["id"]
    assert queue.recover_expired_leases(now + timedelta(seconds=6)) == {"requeued": 0, "blocked": 1}

    with pytest.raises(ValueError):
        queue.retry(owner_id, project_id, "Too short.")
    retried = queue.retry(
        owner_id, project_id,
        "I reviewed the previous attempt and confirm this retry is intentional.",
        now=now + timedelta(seconds=7),
    )
    assert retried["status"] == "queued"
    assert retried["decision"] == "pending"
    retry_stages = queue.list_stages(owner_id, project_id)
    assert retry_stages[0]["status"] == "blocked"
    assert retry_stages[-1]["status"] == "queued"
    assert retry_stages[-1]["role_id"] == "coordinator_plan"
    next_claim = queue.claim_next(owner_id, "worker-bravo", lease_seconds=30, now=now + timedelta(seconds=8))
    assert next_claim["attempt"] == 2


def test_retry_is_blocked_when_another_project_is_active(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    first = _enqueue(queue, owner_id)
    first_id = UUID(first["id"])
    queue.create_stage(owner_id, first_id, "coordinator", _agent_id(store, owner_id), "Run workflow.")
    claim = queue.claim_next(owner_id, "worker-alpha", lease_seconds=30)
    assert queue.finish(owner_id, first_id, "worker-alpha", claim["fencing_token"], status="failed")
    second = _enqueue(queue, owner_id, "request-key-0002")
    queue.create_stage(owner_id, UUID(second["id"]), "coordinator", _agent_id(store, owner_id), "Run next workflow.")

    with pytest.raises(CompanyQueueConflict):
        queue.retry(
            owner_id, first_id,
            "I reviewed the previous attempt and confirm this retry is intentional.",
        )


def test_owner_revision_creates_new_stage_and_requires_fresh_decision(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    coordinator_id = _agent_id(store, owner_id)
    project = queue.enqueue(
        owner_id,
        "Prepare a product research and implementation brief.",
        {"coordinator": {
            "agent_id": str(coordinator_id),
            "model_provider": "ollama",
            "model_name": "local-model",
        }},
        "revision-project-0001",
    )
    project_id = UUID(project["id"])
    first_stage = queue.create_stage(
        owner_id, project_id, "coordinator", coordinator_id,
        "Complete the original company workflow.",
    )
    first_claim = queue.claim_next(owner_id, "worker-alpha", lease_seconds=60)
    first_stage_claim = queue.claim_stage(
        owner_id, project_id, "worker-alpha", first_claim["fencing_token"], lease_seconds=60
    )
    assert queue.complete_stage(
        owner_id, project_id, UUID(first_stage["id"]), "worker-alpha",
        first_claim["fencing_token"], first_stage_claim["fencing_token"],
        '{"deliverable":"first version"}',
    )
    assert queue.finish(
        owner_id, project_id, "worker-alpha", first_claim["fencing_token"], status="completed"
    )

    revision_note = "Add a clearer implementation plan and verify the assumptions."
    revised = queue.decide(owner_id, project_id, "revision_requested", revision_note)
    assert revised["status"] == "queued"
    assert revised["decision"] == "revision_requested"
    assert revised["revision_count"] == 1
    stages = queue.list_stages(owner_id, project_id)
    assert len(stages) == 2
    assert stages[0]["status"] == "completed"
    assert stages[1]["status"] == "queued"
    assert stages[1]["dependencies"] == [first_stage["id"]]

    second_claim = queue.claim_next(owner_id, "worker-bravo", lease_seconds=60)
    second_stage_claim = queue.claim_stage(
        owner_id, project_id, "worker-bravo", second_claim["fencing_token"], lease_seconds=60
    )
    assert second_stage_claim["id"] == stages[1]["id"]
    assert queue.complete_stage(
        owner_id, project_id, UUID(stages[1]["id"]), "worker-bravo",
        second_claim["fencing_token"], second_stage_claim["fencing_token"],
        '{"deliverable":"revised version"}',
    )
    assert queue.finish(
        owner_id, project_id, "worker-bravo", second_claim["fencing_token"], status="completed"
    )
    final = queue.get(owner_id, project_id)
    assert final["status"] == "completed"
    assert final["decision"] == "pending"
    assert final["revision_count"] == 1


def test_company_revision_limit_is_three(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    coordinator_id = _agent_id(store, owner_id)
    project = queue.enqueue(
        owner_id,
        "Prepare a product brief.",
        {"coordinator": {
            "agent_id": str(coordinator_id),
            "model_provider": "ollama",
            "model_name": "local-model",
        }},
        "revision-limit-0001",
    )
    project_id = UUID(project["id"])
    for revision_index in range(4):
        stage = queue.create_stage(
            owner_id, project_id, "coordinator", coordinator_id,
            f"Complete company attempt {revision_index + 1}.",
        ) if revision_index == 0 else queue.list_stages(owner_id, project_id)[-1]
        claim = queue.claim_next(owner_id, "revision-worker", lease_seconds=60)
        stage_claim = queue.claim_stage(
            owner_id, project_id, "revision-worker", claim["fencing_token"], lease_seconds=60
        )
        assert queue.complete_stage(
            owner_id, project_id, UUID(stage["id"]), "revision-worker",
            claim["fencing_token"], stage_claim["fencing_token"], '{"deliverable":"version"}',
        )
        assert queue.finish(
            owner_id, project_id, "revision-worker", claim["fencing_token"], status="completed"
        )
        if revision_index < 3:
            queue.decide(
                owner_id, project_id, "revision_requested",
                f"Please apply the requested improvement number {revision_index + 1}.",
            )
    with pytest.raises(CompanyQueueConflict):
        queue.decide(
            owner_id, project_id, "revision_requested",
            "Please apply one more improvement after the three allowed revisions.",
        )


def test_manual_retry_preserves_owner_revision_context(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    coordinator_id = _agent_id(store, owner_id)
    project = queue.enqueue(
        owner_id,
        "Prepare a technical brief.",
        {"coordinator": {
            "agent_id": str(coordinator_id),
            "model_provider": "ollama",
            "model_name": "local-model",
        }},
        "revision-retry-0001",
    )
    project_id = UUID(project["id"])
    first_stage = queue.create_stage(
        owner_id, project_id, "coordinator", coordinator_id, "Complete first version."
    )
    first_claim = queue.claim_next(owner_id, "worker-one", lease_seconds=60)
    first_stage_claim = queue.claim_stage(
        owner_id, project_id, "worker-one", first_claim["fencing_token"], lease_seconds=60
    )
    assert queue.complete_stage(
        owner_id, project_id, UUID(first_stage["id"]), "worker-one",
        first_claim["fencing_token"], first_stage_claim["fencing_token"], '{"deliverable":"v1"}',
    )
    assert queue.finish(
        owner_id, project_id, "worker-one", first_claim["fencing_token"], status="completed"
    )
    note = "Please correct the implementation assumptions and add a validation plan."
    queue.decide(owner_id, project_id, "revision_requested", note)

    revision_stage = queue.list_stages(owner_id, project_id)[-1]
    revision_claim = queue.claim_next(owner_id, "worker-two", lease_seconds=60)
    revision_stage_claim = queue.claim_stage(
        owner_id, project_id, "worker-two", revision_claim["fencing_token"], lease_seconds=60
    )
    assert queue.fail_stage(
        owner_id, project_id, UUID(revision_stage["id"]), "worker-two",
        revision_claim["fencing_token"], revision_stage_claim["fencing_token"],
        "blocked", "The provider response was interrupted.",
    )
    assert queue.finish(
        owner_id, project_id, "worker-two", revision_claim["fencing_token"],
        status="blocked", error_summary="The revision attempt was blocked.",
    )
    retry_note = "I reviewed the interruption and approve retrying the same revision."
    retried = queue.retry(owner_id, project_id, retry_note)
    assert retried["decision"] == "revision_requested"
    assert retried["owner_note"] == retry_note
    assert queue.list_stages(owner_id, project_id)[-1]["objective"] == note


def test_recovery_completes_project_when_stage_result_was_already_persisted(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    now = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
    project = _enqueue(queue, owner_id, now=now)
    project_id = UUID(project["id"])
    stage = queue.create_stage(
        owner_id, project_id, "company_summary", _agent_id(store, owner_id),
        "Persist the completed company result.", side_effect_possible=True, now=now,
    )
    claim = queue.claim_next(owner_id, "worker-alpha", lease_seconds=5, now=now)
    stage_claim = queue.claim_stage(
        owner_id, project_id, "worker-alpha", claim["fencing_token"],
        lease_seconds=5, now=now,
    )
    assert queue.complete_stage(
        owner_id, project_id, UUID(stage["id"]), "worker-alpha",
        claim["fencing_token"], stage_claim["fencing_token"],
        '{"deliverable":"persisted"}', now=now + timedelta(seconds=4),
    )
    recovered = queue.recover_expired_leases(now + timedelta(seconds=6))
    assert recovered == {"requeued": 0, "blocked": 0}
    assert queue.get(owner_id, project_id)["status"] == "completed"
    assert queue.get(owner_id, project_id)["decision"] == "pending"


def test_fresh_retry_attempt_can_complete_without_erasing_failed_stage_history(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    coordinator_id = _agent_id(store, owner_id)
    project = queue.enqueue(
        owner_id,
        "Prepare a research and implementation brief.",
        {"coordinator": {
            "agent_id": str(coordinator_id),
            "model_provider": "ollama",
            "model_name": "local-model",
        }},
        "fresh-retry-attempt-01",
    )
    project_id = UUID(project["id"])
    first_stage = queue.create_stage(
        owner_id, project_id, "coordinator_plan", coordinator_id,
        "Create the original work plan.", side_effect_possible=True,
    )
    first_claim = queue.claim_next(owner_id, "worker-one", lease_seconds=60)
    failed_stage = queue.claim_stage(
        owner_id, project_id, "worker-one", first_claim["fencing_token"], lease_seconds=60
    )
    assert failed_stage is not None
    assert queue.fail_stage(
        owner_id, project_id, UUID(first_stage["id"]), "worker-one",
        first_claim["fencing_token"], failed_stage["fencing_token"],
        "failed", "The first attempt could not complete.",
    )
    assert queue.finish(
        owner_id, project_id, "worker-one", first_claim["fencing_token"],
        status="failed", error_summary="The first attempt failed.",
    )

    retried = queue.retry(
        owner_id, project_id,
        "I reviewed the failure and approve a fresh attempt with clearer validation.",
    )
    stages = queue.list_stages(owner_id, project_id)
    assert retried["status"] == "queued"
    assert stages[0]["status"] == "failed"
    assert stages[1]["status"] == "queued"
    assert stages[1]["role_id"] == "coordinator_plan"

    second_claim = queue.claim_next(owner_id, "worker-two", lease_seconds=60)
    second_stage = queue.claim_stage(
        owner_id, project_id, "worker-two", second_claim["fencing_token"], lease_seconds=60
    )
    assert second_stage is not None and second_stage["id"] == stages[1]["id"]
    assert queue.complete_stage(
        owner_id, project_id, UUID(second_stage["id"]), "worker-two",
        second_claim["fencing_token"], second_stage["fencing_token"],
        '{"deliverable":"fresh successful attempt"}',
    )
    assert queue.finish(
        owner_id, project_id, "worker-two", second_claim["fencing_token"], status="completed"
    )
    assert queue.get(owner_id, project_id)["status"] == "completed"
    assert queue.list_stages(owner_id, project_id)[0]["status"] == "failed"


def test_recovery_blocks_after_intermediate_employee_stage_not_final_summary(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    now = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
    project = _enqueue(queue, owner_id, now=now)
    project_id = UUID(project["id"])
    stage = queue.create_stage(
        owner_id, project_id, "coordinator_plan", _agent_id(store, owner_id),
        "Create the company work plan.", side_effect_possible=True, now=now,
    )
    claim = queue.claim_next(owner_id, "worker-alpha", lease_seconds=5, now=now)
    stage_claim = queue.claim_stage(
        owner_id, project_id, "worker-alpha", claim["fencing_token"],
        lease_seconds=5, now=now,
    )
    assert queue.complete_stage(
        owner_id, project_id, UUID(stage["id"]), "worker-alpha",
        claim["fencing_token"], stage_claim["fencing_token"],
        '{"output":"plan saved"}', now=now + timedelta(seconds=4),
    )
    recovered = queue.recover_expired_leases(now + timedelta(seconds=6))
    assert recovered == {"requeued": 0, "blocked": 1}
    current = queue.get(owner_id, project_id)
    assert current["status"] == "blocked"
    assert "between employee stages" in current["error_summary"]


def test_cancel_running_project_invalidates_worker_and_cancels_active_stage(tmp_path):
    store, owner_id = _store(tmp_path)
    queue = CompanyQueue(store)
    project = _enqueue(queue, owner_id)
    project_id = UUID(project["id"])
    agent_id = _agent_id(store, owner_id)
    stage = queue.create_stage(
        owner_id, project_id, "research", agent_id, "Research the approved topic.",
        side_effect_possible=True,
    )
    claimed_project = queue.claim_next(owner_id, "worker-active", lease_seconds=60)
    assert claimed_project is not None
    claimed_stage = queue.claim_stage(
        owner_id, project_id, "worker-active", claimed_project["fencing_token"],
        lease_seconds=60,
    )
    assert claimed_stage is not None

    assert queue.cancel(owner_id, project_id) is True
    cancelled = queue.get(owner_id, project_id)
    assert cancelled["status"] == "cancelled"
    assert cancelled["lease_owner"] is None
    stages = queue.list_stages(owner_id, project_id)
    assert stages[0]["id"] == stage["id"]
    assert stages[0]["status"] == "cancelled"
    assert queue.complete_stage(
        owner_id, project_id, UUID(stage["id"]), "worker-active",
        claimed_project["fencing_token"], claimed_stage["fencing_token"],
        '{"output":"late result"}',
    ) is False
    assert queue.finish(
        owner_id, project_id, "worker-active", claimed_project["fencing_token"],
        status="completed",
    ) is False
    assert queue.claim_next(owner_id, "worker-next", lease_seconds=60) is None
