from uuid import uuid4

from app.storage import SQLiteStore
from app.task_queue import AgentTaskQueue


def test_individual_task_queue_persists_and_claims_each_job_once(tmp_path) -> None:
    store = SQLiteStore(str(tmp_path / "queue.sqlite3"))
    queue = AgentTaskQueue(store)
    owner_id, agent_id, task_id = uuid4(), uuid4(), uuid4()

    queue.enqueue(task_id, owner_id, agent_id, "Run a task")
    pending = queue.get(task_id, owner_id)
    assert pending is not None
    assert pending["status"] == "queued"

    claimed = queue.claim_next()
    assert claimed is not None
    assert claimed["task_id"] == str(task_id)
    assert claimed["status"] == "running"
    assert queue.claim_next() is None

    assert queue.finish(task_id, "completed")
    assert queue.get(task_id, owner_id)["status"] == "completed"


def test_individual_task_queue_cancel_is_owner_scoped_and_only_cancels_queued(tmp_path) -> None:
    store = SQLiteStore(str(tmp_path / "queue.sqlite3"))
    queue = AgentTaskQueue(store)
    owner_id, other_owner, agent_id, task_id = uuid4(), uuid4(), uuid4(), uuid4()

    queue.enqueue(task_id, owner_id, agent_id, "Run a task")
    assert not queue.cancel_queued(task_id, other_owner)
    assert queue.cancel_queued(task_id, owner_id)
    assert queue.get(task_id, owner_id)["status"] == "cancelled"
    assert queue.claim_next() is None


def test_individual_task_queue_keeps_pending_jobs_after_store_reopen(tmp_path) -> None:
    path = str(tmp_path / "queue.sqlite3")
    store = SQLiteStore(path)
    queue = AgentTaskQueue(store)
    owner_id, agent_id, task_id = uuid4(), uuid4(), uuid4()
    queue.enqueue(task_id, owner_id, agent_id, "Survive restart")

    reopened = AgentTaskQueue(SQLiteStore(path))
    claimed = reopened.claim_next()
    assert claimed is not None
    assert claimed["task_id"] == str(task_id)
