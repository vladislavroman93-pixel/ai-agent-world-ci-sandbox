from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID


class AgentTaskQueue:
    """Small SQLite-backed, owner-scoped queue for individual agent jobs.

    Queued work survives process restarts. A job already claimed by a worker is
    marked failed during startup reconciliation rather than silently replayed.
    """

    def __init__(self, store: Any) -> None:
        self._store = store
        with self._store._connect() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_task_jobs (
                    task_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    instruction TEXT NOT NULL,
                    conversation_id TEXT,
                    status TEXT NOT NULL CHECK(status IN ('queued','running','completed','blocked','failed','cancelled')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_task_jobs_queue "
                "ON agent_task_jobs(status, created_at)"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_task_jobs_owner "
                "ON agent_task_jobs(owner_id, status)"
            )

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def enqueue(
        self,
        task_id: UUID,
        owner_id: UUID,
        agent_id: UUID,
        instruction: str,
        conversation_id: UUID | None = None,
    ) -> None:
        now = self._now()
        with self._store._connect() as db:
            db.execute(
                "INSERT INTO agent_task_jobs "
                "(task_id, owner_id, agent_id, instruction, conversation_id, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, 'queued', ?, ?)",
                (
                    str(task_id), str(owner_id), str(agent_id), instruction,
                    str(conversation_id) if conversation_id else None, now, now,
                ),
            )

    def claim_next(self) -> dict[str, Any] | None:
        now = self._now()
        with self._store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM agent_task_jobs WHERE status = 'queued' "
                "ORDER BY created_at, task_id LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            changed = db.execute(
                "UPDATE agent_task_jobs SET status = 'running', updated_at = ? "
                "WHERE task_id = ? AND status = 'queued'",
                (now, row["task_id"]),
            )
            if changed.rowcount != 1:
                return None
            claimed = db.execute(
                "SELECT * FROM agent_task_jobs WHERE task_id = ?", (row["task_id"],)
            ).fetchone()
        return dict(claimed)

    def finish(self, task_id: UUID, status: str) -> bool:
        if status not in {"completed", "blocked", "failed", "cancelled"}:
            raise ValueError("A task queue job must finish in a terminal state")
        with self._store._connect() as db:
            changed = db.execute(
                "UPDATE agent_task_jobs SET status = ?, updated_at = ? "
                "WHERE task_id = ? AND status IN ('queued', 'running')",
                (status, self._now(), str(task_id)),
            )
        return changed.rowcount == 1

    def cancel_queued(self, task_id: UUID, owner_id: UUID) -> bool:
        with self._store._connect() as db:
            changed = db.execute(
                "UPDATE agent_task_jobs SET status = 'cancelled', updated_at = ? "
                "WHERE task_id = ? AND owner_id = ? AND status = 'queued'",
                (self._now(), str(task_id), str(owner_id)),
            )
        return changed.rowcount == 1

    def mark_running_failed(self, task_id: UUID, owner_id: UUID) -> None:
        with self._store._connect() as db:
            db.execute(
                "UPDATE agent_task_jobs SET status = 'failed', updated_at = ? "
                "WHERE task_id = ? AND owner_id = ? AND status = 'running'",
                (self._now(), str(task_id), str(owner_id)),
            )

    def get(self, task_id: UUID, owner_id: UUID) -> dict[str, Any] | None:
        with self._store._connect() as db:
            row = db.execute(
                "SELECT * FROM agent_task_jobs WHERE task_id = ? AND owner_id = ?",
                (str(task_id), str(owner_id)),
            ).fetchone()
        return dict(row) if row is not None else None

    def clear(self) -> None:
        with self._store._connect() as db:
            db.execute("DELETE FROM agent_task_jobs")
