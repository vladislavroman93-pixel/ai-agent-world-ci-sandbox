from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4


TERMINAL_STATES = ("completed", "accepted", "blocked", "failed", "cancelled")


class CompanyQueueConflict(ValueError):
    """The company queue cannot accept the requested state transition."""


class CompanyQueueNotFound(LookupError):
    """The owner-scoped project or stage does not exist."""


class CompanyQueue:
    """Durable, single-backend-process queue primitives backed by SQLite.

    SQLite transactions make claims atomic, but this is intentionally not a
    distributed queue. Run one worker process against a database file.
    """

    def __init__(self, store) -> None:
        self._store = store

    @staticmethod
    def _timestamp(value: datetime | None = None) -> str:
        value = value or datetime.now(timezone.utc)
        if value.tzinfo is None:
            raise ValueError("Queue timestamps must be timezone-aware")
        return value.astimezone(timezone.utc).isoformat()

    @staticmethod
    def _project(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        result = dict(row)
        result["role_snapshot"] = json.loads(result.pop("role_snapshot_json"))
        return result

    @staticmethod
    def _stage(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        result = dict(row)
        result["dependencies"] = json.loads(result.pop("dependencies_json"))
        result["side_effect_possible"] = bool(result["side_effect_possible"])
        return result

    def enqueue(
        self,
        owner_id: UUID,
        instruction: str,
        role_snapshot: dict[str, Any],
        idempotency_key: str,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        instruction = instruction.strip()
        idempotency_key = idempotency_key.strip()
        if not instruction or len(instruction) > 2000:
            raise ValueError("Instruction must contain 1 to 2000 characters")
        if not 8 <= len(idempotency_key) <= 128:
            raise ValueError("Idempotency key must contain 8 to 128 characters")
        if not isinstance(role_snapshot, dict) or not role_snapshot:
            raise ValueError("A non-empty company role snapshot is required")
        role_snapshot_json = json.dumps(role_snapshot, ensure_ascii=False, sort_keys=True)
        if len(role_snapshot_json) > 20000:
            raise ValueError("Company role snapshot cannot exceed 20000 characters")
        created_at = self._timestamp(now)
        project_id = str(uuid4())
        with self._store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT * FROM company_work_items WHERE owner_id = ? AND idempotency_key = ?",
                (str(owner_id), idempotency_key),
            ).fetchone()
            if existing is not None:
                if existing["instruction"] != instruction or existing["role_snapshot_json"] != role_snapshot_json:
                    raise CompanyQueueConflict("Idempotency key is already used for a different request")
                return self._project(existing)
            try:
                db.execute(
                    "INSERT INTO company_work_items "
                    "(id, owner_id, instruction, status, idempotency_key, role_snapshot_json, "
                    "attempt, fencing_token, error_summary, decision, owner_note, created_at, updated_at) "
                    "VALUES (?, ?, ?, 'queued', ?, ?, 0, 0, '', 'pending', '', ?, ?)",
                    (project_id, str(owner_id), instruction, idempotency_key,
                     role_snapshot_json, created_at, created_at),
                )
            except sqlite3.IntegrityError as exc:
                raise CompanyQueueConflict("The flagship company already has an active project") from exc
            row = db.execute(
                "SELECT * FROM company_work_items WHERE id = ? AND owner_id = ?",
                (project_id, str(owner_id)),
            ).fetchone()
        return self._project(row)

    def get(self, owner_id: UUID, project_id: UUID) -> dict[str, Any] | None:
        with self._store._connect() as db:
            row = db.execute(
                "SELECT * FROM company_work_items WHERE id = ? AND owner_id = ?",
                (str(project_id), str(owner_id)),
            ).fetchone()
        return self._project(row)

    def list(self, owner_id: UUID, limit: int = 20) -> list[dict[str, Any]]:
        bounded_limit = max(1, min(limit, 100))
        with self._store._connect() as db:
            rows = db.execute(
                "SELECT * FROM company_work_items WHERE owner_id = ? ORDER BY created_at DESC LIMIT ?",
                (str(owner_id), bounded_limit),
            ).fetchall()
        return [self._project(row) for row in rows]

    def create_stage(
        self,
        owner_id: UUID,
        project_id: UUID,
        role_id: str,
        agent_id: UUID,
        objective: str,
        acceptance_criteria: str = "",
        dependencies: list[str] | None = None,
        side_effect_possible: bool = False,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        objective = objective.strip()
        if not role_id.strip() or len(role_id.strip()) > 64 or not objective or len(objective) > 4000:
            raise ValueError("A role of at most 64 characters and an objective of 1 to 4000 characters are required")
        if len(acceptance_criteria) > 4000:
            raise ValueError("Acceptance criteria cannot exceed 4000 characters")
        dependencies = dependencies or []
        if len(dependencies) > 20 or any(
            not isinstance(item, str) or not item or len(item) > 64 for item in dependencies
        ):
            raise ValueError("Dependencies must contain at most 20 stage IDs of at most 64 characters")
        if len(set(dependencies)) != len(dependencies):
            raise ValueError("Stage dependencies must be unique")
        created_at = self._timestamp(now)
        stage_id = str(uuid4())
        with self._store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            project = db.execute(
                "SELECT status FROM company_work_items WHERE id = ? AND owner_id = ?",
                (str(project_id), str(owner_id)),
            ).fetchone()
            if project is None:
                raise CompanyQueueNotFound("Company project not found")
            if project["status"] in TERMINAL_STATES:
                raise CompanyQueueConflict("Cannot add a stage to a terminal project")
            agent_owner = db.execute(
                "SELECT owner_id FROM agent_owners WHERE agent_id = ?",
                (str(agent_id),),
            ).fetchone()
            if agent_owner is None or agent_owner["owner_id"] != str(owner_id):
                raise CompanyQueueConflict("A company stage can only use an agent owned by the company owner")
            for dependency_id in dependencies:
                dependency = db.execute(
                    "SELECT 1 FROM company_work_stages WHERE id = ? AND project_id = ? AND owner_id = ?",
                    (dependency_id, str(project_id), str(owner_id)),
                ).fetchone()
                if dependency is None:
                    raise CompanyQueueConflict("Every stage dependency must belong to this project")
            sequence = db.execute(
                "SELECT COALESCE(MAX(sequence), 0) + 1 AS next_sequence "
                "FROM company_work_stages WHERE project_id = ?",
                (str(project_id),),
            ).fetchone()["next_sequence"]
            db.execute(
                "INSERT INTO company_work_stages "
                "(id, project_id, owner_id, sequence, role_id, agent_id, objective, "
                "acceptance_criteria, dependencies_json, status, attempt, fencing_token, "
                "side_effect_possible, output, error_summary, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', 0, 0, ?, '', '', ?, ?)",
                (stage_id, str(project_id), str(owner_id), sequence, role_id.strip(),
                 str(agent_id), objective, acceptance_criteria.strip(),
                 json.dumps(dependencies or []), int(side_effect_possible), created_at, created_at),
            )
            row = db.execute(
                "SELECT * FROM company_work_stages WHERE id = ? AND owner_id = ?",
                (stage_id, str(owner_id)),
            ).fetchone()
        return self._stage(row)

    def list_stages(self, owner_id: UUID, project_id: UUID) -> list[dict[str, Any]]:
        with self._store._connect() as db:
            project = db.execute(
                "SELECT 1 FROM company_work_items WHERE id = ? AND owner_id = ?",
                (str(project_id), str(owner_id)),
            ).fetchone()
            if project is None:
                raise CompanyQueueNotFound("Company project not found")
            rows = db.execute(
                "SELECT * FROM company_work_stages WHERE project_id = ? AND owner_id = ? ORDER BY sequence",
                (str(project_id), str(owner_id)),
            ).fetchall()
        return [self._stage(row) for row in rows]

    def claim_next(
        self, owner_id: UUID, worker_id: str,
        lease_seconds: int = 120, now: datetime | None = None,
    ) -> dict[str, Any] | None:
        worker_id = worker_id.strip()
        if not worker_id or len(worker_id) > 120 or not 5 <= lease_seconds <= 3600:
            raise ValueError("A worker ID and a lease between 5 and 3600 seconds are required")
        claimed_at = now or datetime.now(timezone.utc)
        timestamp = self._timestamp(claimed_at)
        expires_at = self._timestamp(claimed_at + timedelta(seconds=lease_seconds))
        with self._store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT id FROM company_work_items WHERE owner_id = ? AND status = 'queued' "
                "AND EXISTS (SELECT 1 FROM company_work_stages s "
                "WHERE s.project_id = company_work_items.id AND s.owner_id = company_work_items.owner_id "
                "AND s.status = 'queued') ORDER BY created_at, id LIMIT 1",
                (str(owner_id),),
            ).fetchone()
            if row is None:
                return None
            project_id = row["id"]
            cursor = db.execute(
                "UPDATE company_work_items SET status = 'running', attempt = attempt + 1, "
                "fencing_token = fencing_token + 1, lease_owner = ?, lease_expires_at = ?, updated_at = ? "
                "WHERE id = ? AND owner_id = ? AND status = 'queued'",
                (worker_id, expires_at, timestamp, project_id, str(owner_id)),
            )
            if cursor.rowcount != 1:
                return None
            claimed = db.execute(
                "SELECT * FROM company_work_items WHERE id = ?", (project_id,)
            ).fetchone()
        return self._project(claimed)

    def claim_stage(
        self,
        owner_id: UUID,
        project_id: UUID,
        worker_id: str,
        project_fencing_token: int,
        lease_seconds: int = 120,
        now: datetime | None = None,
    ) -> dict[str, Any] | None:
        worker_id = worker_id.strip()
        current = now or datetime.now(timezone.utc)
        timestamp = self._timestamp(current)
        expires_at = self._timestamp(current + timedelta(seconds=lease_seconds))
        if not worker_id or len(worker_id) > 120 or not 5 <= lease_seconds <= 3600:
            raise ValueError("A worker ID and a lease between 5 and 3600 seconds are required")
        with self._store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            project = db.execute(
                "SELECT id FROM company_work_items WHERE id = ? AND owner_id = ? "
                "AND status = 'running' AND lease_owner = ? AND fencing_token = ? "
                "AND lease_expires_at > ?",
                (str(project_id), str(owner_id), worker_id, project_fencing_token, timestamp),
            ).fetchone()
            if project is None:
                return None
            active_stage = db.execute(
                "SELECT 1 FROM company_work_stages WHERE project_id = ? AND owner_id = ? "
                "AND status = 'running' LIMIT 1",
                (str(project_id), str(owner_id)),
            ).fetchone()
            if active_stage is not None:
                return None
            queued_stages = db.execute(
                "SELECT * FROM company_work_stages WHERE project_id = ? AND owner_id = ? "
                "AND status = 'queued' ORDER BY sequence",
                (str(project_id), str(owner_id)),
            ).fetchall()
            stage = None
            for candidate in queued_stages:
                dependency_ids = json.loads(candidate["dependencies_json"])
                if not dependency_ids:
                    stage = candidate
                    break
                placeholders = ",".join("?" for _ in dependency_ids)
                completed = db.execute(
                    "SELECT COUNT(*) AS count FROM company_work_stages "
                    "WHERE project_id = ? AND owner_id = ? AND id IN (" + placeholders + ") "
                    "AND status = 'completed'",
                    (str(project_id), str(owner_id), *dependency_ids),
                ).fetchone()["count"]
                if completed == len(dependency_ids):
                    stage = candidate
                    break
            if stage is None:
                return None
            stage_id = stage["id"]
            cursor = db.execute(
                "UPDATE company_work_stages SET status = 'running', attempt = attempt + 1, "
                "fencing_token = fencing_token + 1, lease_owner = ?, lease_expires_at = ?, updated_at = ? "
                "WHERE id = ? AND owner_id = ? AND status = 'queued'",
                (worker_id, expires_at, timestamp, stage_id, str(owner_id)),
            )
            if cursor.rowcount != 1:
                return None
            db.execute(
                "UPDATE company_work_items SET current_stage_id = ?, updated_at = ? "
                "WHERE id = ? AND owner_id = ? AND lease_owner = ? AND fencing_token = ?",
                (stage_id, timestamp, str(project_id), str(owner_id), worker_id, project_fencing_token),
            )
            row = db.execute(
                "SELECT * FROM company_work_stages WHERE id = ? AND owner_id = ?",
                (stage_id, str(owner_id)),
            ).fetchone()
        return self._stage(row)

    def complete_stage(
        self,
        owner_id: UUID,
        project_id: UUID,
        stage_id: UUID,
        worker_id: str,
        project_fencing_token: int,
        stage_fencing_token: int,
        output: str,
        now: datetime | None = None,
    ) -> bool:
        timestamp = self._timestamp(now)
        with self._store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            project = db.execute(
                "SELECT 1 FROM company_work_items WHERE id = ? AND owner_id = ? "
                "AND status = 'running' AND lease_owner = ? AND fencing_token = ? AND lease_expires_at > ?",
                (str(project_id), str(owner_id), worker_id, project_fencing_token, timestamp),
            ).fetchone()
            if project is None:
                return False
            cursor = db.execute(
                "UPDATE company_work_stages SET status = 'completed', output = ?, "
                "lease_owner = NULL, lease_expires_at = NULL, updated_at = ? "
                "WHERE id = ? AND project_id = ? AND owner_id = ? AND status = 'running' "
                "AND lease_owner = ? AND fencing_token = ? AND lease_expires_at > ?",
                (output[:20000], timestamp, str(stage_id), str(project_id), str(owner_id),
                 worker_id, stage_fencing_token, timestamp),
            )
            if cursor.rowcount == 1:
                db.execute(
                    "UPDATE company_work_items SET updated_at = ? WHERE id = ? AND owner_id = ?",
                    (timestamp, str(project_id), str(owner_id)),
                )
            return cursor.rowcount == 1

    def fail_stage(
        self,
        owner_id: UUID,
        project_id: UUID,
        stage_id: UUID,
        worker_id: str,
        project_fencing_token: int,
        stage_fencing_token: int,
        status: str,
        error_summary: str,
        now: datetime | None = None,
    ) -> bool:
        if status not in ("blocked", "failed"):
            raise ValueError("A failed stage must be blocked or failed")
        timestamp = self._timestamp(now)
        with self._store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            project = db.execute(
                "SELECT 1 FROM company_work_items WHERE id = ? AND owner_id = ? "
                "AND status = 'running' AND lease_owner = ? AND fencing_token = ? AND lease_expires_at > ?",
                (str(project_id), str(owner_id), worker_id, project_fencing_token, timestamp),
            ).fetchone()
            if project is None:
                return False
            cursor = db.execute(
                "UPDATE company_work_stages SET status = ?, error_summary = ?, "
                "lease_owner = NULL, lease_expires_at = NULL, updated_at = ? "
                "WHERE id = ? AND project_id = ? AND owner_id = ? AND status = 'running' "
                "AND lease_owner = ? AND fencing_token = ? AND lease_expires_at > ?",
                (status, error_summary[:1000], timestamp, str(stage_id), str(project_id),
                 str(owner_id), worker_id, stage_fencing_token, timestamp),
            )
            if cursor.rowcount == 1:
                db.execute(
                    "UPDATE company_work_items SET updated_at = ? WHERE id = ? AND owner_id = ?",
                    (timestamp, str(project_id), str(owner_id)),
                )
            return cursor.rowcount == 1

    def renew_lease(
        self, owner_id: UUID, project_id: UUID, worker_id: str,
        fencing_token: int, lease_seconds: int = 120, now: datetime | None = None,
    ) -> bool:
        current = now or datetime.now(timezone.utc)
        timestamp = self._timestamp(current)
        expires_at = self._timestamp(current + timedelta(seconds=lease_seconds))
        if not 5 <= lease_seconds <= 3600:
            raise ValueError("Lease must be between 5 and 3600 seconds")
        with self._store._connect() as db:
            cursor = db.execute(
                "UPDATE company_work_items SET lease_expires_at = ?, updated_at = ? "
                "WHERE id = ? AND owner_id = ? AND status = 'running' "
                "AND lease_owner = ? AND fencing_token = ? AND lease_expires_at > ?",
                (expires_at, timestamp, str(project_id), str(owner_id), worker_id, fencing_token, timestamp),
            )
            if cursor.rowcount == 1:
                db.execute(
                    "UPDATE company_work_stages SET lease_expires_at = ?, updated_at = ? "
                    "WHERE project_id = ? AND owner_id = ? AND status = 'running' AND lease_owner = ?",
                    (expires_at, timestamp, str(project_id), str(owner_id), worker_id),
                )
        return cursor.rowcount == 1

    def finish(
        self, owner_id: UUID, project_id: UUID, worker_id: str,
        fencing_token: int, status: str = "completed", error_summary: str = "",
        now: datetime | None = None,
    ) -> bool:
        if status not in ("completed", "blocked", "failed"):
            raise ValueError("Invalid terminal project status")
        timestamp = self._timestamp(now)
        with self._store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if status == "completed":
                project_row = db.execute(
                    "SELECT current_stage_id FROM company_work_items WHERE id = ? AND owner_id = ? "
                    "AND status = 'running' AND lease_owner = ? AND fencing_token = ?",
                    (str(project_id), str(owner_id), worker_id, fencing_token),
                ).fetchone()
                if project_row is None or not project_row["current_stage_id"]:
                    return False
                current_stage = db.execute(
                    "SELECT sequence FROM company_work_stages WHERE id = ? AND project_id = ? AND owner_id = ?",
                    (project_row["current_stage_id"], str(project_id), str(owner_id)),
                ).fetchone()
                if current_stage is None:
                    return False
                remaining = db.execute(
                    "SELECT 1 FROM company_work_stages WHERE project_id = ? AND owner_id = ? "
                    "AND sequence >= ? AND status != 'completed' LIMIT 1",
                    (str(project_id), str(owner_id), current_stage["sequence"]),
                ).fetchone()
                if remaining is not None:
                    return False
            cursor = db.execute(
                "UPDATE company_work_items SET status = ?, "
                "decision = CASE WHEN ? = 'completed' THEN 'pending' ELSE decision END, "
                "error_summary = ?, lease_owner = NULL, lease_expires_at = NULL, updated_at = ? "
                "WHERE id = ? AND owner_id = ? AND status = 'running' "
                "AND lease_owner = ? AND fencing_token = ? AND lease_expires_at > ?",
                (status, status, error_summary[:1000], timestamp, str(project_id), str(owner_id),
                 worker_id, fencing_token, timestamp),
            )
        return cursor.rowcount == 1

    def retry(
        self,
        owner_id: UUID,
        project_id: UUID,
        owner_note: str,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        owner_note = owner_note.strip()
        if len(owner_note) < 20 or len(owner_note) > 1000:
            raise ValueError("An explicit retry explanation of 20 to 1000 characters is required")
        timestamp = self._timestamp(now)
        with self._store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT status, decision, instruction, owner_note, role_snapshot_json "
                "FROM company_work_items WHERE id = ? AND owner_id = ?",
                (str(project_id), str(owner_id)),
            ).fetchone()
            if row is None:
                raise CompanyQueueNotFound("Company project not found")
            if row["status"] not in ("blocked", "failed"):
                raise CompanyQueueConflict("Only blocked or failed company projects can be retried")
            active_other = db.execute(
                "SELECT 1 FROM company_work_items WHERE owner_id = ? AND id != ? "
                "AND status IN ('queued','planning','awaiting_approval','running','review','revision_requested') LIMIT 1",
                (str(owner_id), str(project_id)),
            ).fetchone()
            if active_other is not None:
                raise CompanyQueueConflict("Another company project is already active")

            role_snapshot = json.loads(row["role_snapshot_json"])
            coordinator = role_snapshot.get("coordinator")
            coordinator_id = coordinator.get("agent_id") if isinstance(coordinator, dict) else None
            if not coordinator_id:
                raise CompanyQueueConflict("The saved coordinator assignment is unavailable")
            agent_owner = db.execute(
                "SELECT owner_id FROM agent_owners WHERE agent_id = ?",
                (coordinator_id,),
            ).fetchone()
            if agent_owner is None or agent_owner["owner_id"] != str(owner_id):
                raise CompanyQueueConflict("The saved coordinator is no longer owned by the company owner")

            if row["decision"] == "revision_requested":
                previous_revision = db.execute(
                    "SELECT objective FROM company_work_stages WHERE project_id = ? AND owner_id = ? "
                    "AND role_id = 'coordinator_plan' ORDER BY sequence DESC LIMIT 1",
                    (str(project_id), str(owner_id)),
                ).fetchone()
                retry_objective = (
                    previous_revision["objective"] if previous_revision is not None
                    else row["owner_note"]
                )
            else:
                retry_objective = (
                    "Owner-authorized retry instructions: " + owner_note
                    + "\n\nOriginal project objective: " + row["instruction"]
                )
            stage_id = str(uuid4())
            sequence = db.execute(
                "SELECT COALESCE(MAX(sequence), 0) + 1 AS next_sequence "
                "FROM company_work_stages WHERE project_id = ?",
                (str(project_id),),
            ).fetchone()["next_sequence"]
            db.execute(
                "INSERT INTO company_work_stages "
                "(id, project_id, owner_id, sequence, role_id, agent_id, objective, "
                "acceptance_criteria, dependencies_json, status, attempt, fencing_token, "
                "side_effect_possible, output, error_summary, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, 'coordinator_plan', ?, ?, ?, '[]', 'queued', 0, 0, 1, '', '', ?, ?)",
                (
                    stage_id, str(project_id), str(owner_id), sequence, coordinator_id,
                    retry_objective[:4000],
                    "Owner-authorized fresh company attempt; preserve previous stage history.",
                    timestamp, timestamp,
                ),
            )
            db.execute(
                "UPDATE company_work_items SET status = 'queued', "
                "decision = CASE WHEN decision = 'revision_requested' THEN 'revision_requested' ELSE 'pending' END, "
                "owner_note = ?, error_summary = '', fencing_token = fencing_token + 1, "
                "lease_owner = NULL, lease_expires_at = NULL, current_stage_id = NULL, updated_at = ? "
                "WHERE id = ? AND owner_id = ? AND status IN ('blocked', 'failed')",
                (owner_note, timestamp, str(project_id), str(owner_id)),
            )
            updated = db.execute(
                "SELECT * FROM company_work_items WHERE id = ? AND owner_id = ?",
                (str(project_id), str(owner_id)),
            ).fetchone()
        return self._project(updated)

    def decide(
        self,
        owner_id: UUID,
        project_id: UUID,
        decision: str,
        owner_note: str = "",
        now: datetime | None = None,
    ) -> dict[str, Any]:
        if decision not in ("accepted", "rejected", "revision_requested"):
            raise ValueError("Decision must be accepted, rejected or revision_requested")
        owner_note = owner_note.strip()
        if len(owner_note) > 1000:
            raise ValueError("Owner note cannot exceed 1000 characters")
        timestamp = self._timestamp(now)
        with self._store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT status, revision_count, role_snapshot_json FROM company_work_items "
                "WHERE id = ? AND owner_id = ?",
                (str(project_id), str(owner_id)),
            ).fetchone()
            if row is None:
                raise CompanyQueueNotFound("Company project not found")
            if row["status"] != "completed":
                raise CompanyQueueConflict("Only completed company projects can receive an owner decision")
            if decision == "revision_requested":
                if len(owner_note) < 20:
                    raise ValueError("Revision instructions must contain at least 20 characters")
                if row["revision_count"] >= 3:
                    raise CompanyQueueConflict("The project has reached the maximum of three revision attempts")
                active_other = db.execute(
                    "SELECT 1 FROM company_work_items WHERE owner_id = ? AND id != ? "
                    "AND status IN ('queued','planning','awaiting_approval','running','review','revision_requested') LIMIT 1",
                    (str(owner_id), str(project_id)),
                ).fetchone()
                if active_other is not None:
                    raise CompanyQueueConflict("Another company project is already active")
                previous_stage = db.execute(
                    "SELECT id FROM company_work_stages WHERE project_id = ? AND owner_id = ? "
                    "AND status = 'completed' ORDER BY sequence DESC LIMIT 1",
                    (str(project_id), str(owner_id)),
                ).fetchone()
                if previous_stage is None:
                    raise CompanyQueueConflict("A completed deliverable is required before requesting a revision")
                role_snapshot = json.loads(row["role_snapshot_json"])
                coordinator = role_snapshot.get("coordinator")
                coordinator_id = coordinator.get("agent_id") if isinstance(coordinator, dict) else None
                if not coordinator_id:
                    raise CompanyQueueConflict("The saved coordinator assignment is unavailable")
                agent_owner = db.execute(
                    "SELECT owner_id FROM agent_owners WHERE agent_id = ?",
                    (coordinator_id,),
                ).fetchone()
                if agent_owner is None or agent_owner["owner_id"] != str(owner_id):
                    raise CompanyQueueConflict("The saved coordinator is no longer owned by the company owner")
                stage_id = str(uuid4())
                sequence = db.execute(
                    "SELECT COALESCE(MAX(sequence), 0) + 1 AS next_sequence "
                    "FROM company_work_stages WHERE project_id = ?",
                    (str(project_id),),
                ).fetchone()["next_sequence"]
                db.execute(
                    "INSERT INTO company_work_stages "
                    "(id, project_id, owner_id, sequence, role_id, agent_id, objective, "
                    "acceptance_criteria, dependencies_json, status, attempt, fencing_token, "
                    "side_effect_possible, output, error_summary, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, 'coordinator_plan', ?, ?, ?, ?, 'queued', 0, 0, 1, '', '', ?, ?)",
                    (
                        stage_id, str(project_id), str(owner_id), sequence, coordinator_id,
                        owner_note,
                        "Apply the stored owner revision instructions, preserve the original project objective, "
                        "and run an independent reviewer check on the revised deliverable.",
                        json.dumps([previous_stage["id"]]), timestamp, timestamp,
                    ),
                )
                db.execute(
                    "UPDATE company_work_items SET status = 'queued', decision = 'revision_requested', "
                    "owner_note = ?, revision_count = revision_count + 1, current_stage_id = NULL, "
                    "error_summary = '', fencing_token = fencing_token + 1, updated_at = ? "
                    "WHERE id = ? AND owner_id = ? AND status = 'completed'",
                    (owner_note, timestamp, str(project_id), str(owner_id)),
                )
            else:
                next_status = "accepted" if decision == "accepted" else "rejected"
                db.execute(
                    "UPDATE company_work_items SET status = ?, decision = ?, owner_note = ?, updated_at = ? "
                    "WHERE id = ? AND owner_id = ? AND status = 'completed'",
                    (next_status, decision, owner_note, timestamp, str(project_id), str(owner_id)),
                )
            updated = db.execute(
                "SELECT * FROM company_work_items WHERE id = ? AND owner_id = ?",
                (str(project_id), str(owner_id)),
            ).fetchone()
        return self._project(updated)

    def cancel(self, owner_id: UUID, project_id: UUID, now: datetime | None = None) -> bool:
        timestamp = self._timestamp(now)
        with self._store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cursor = db.execute(
                "UPDATE company_work_items SET status = 'cancelled', fencing_token = fencing_token + 1, "
                "lease_owner = NULL, lease_expires_at = NULL, updated_at = ? "
                "WHERE id = ? AND owner_id = ? AND status IN "
                "('queued', 'planning', 'awaiting_approval', 'review', 'revision_requested', 'running')",
                (timestamp, str(project_id), str(owner_id)),
            )
            if cursor.rowcount != 1:
                return False
            db.execute(
                "UPDATE company_work_stages SET status = 'cancelled', fencing_token = fencing_token + 1, "
                "lease_owner = NULL, lease_expires_at = NULL, updated_at = ? "
                "WHERE project_id = ? AND owner_id = ? AND status IN ('queued', 'running')",
                (timestamp, str(project_id), str(owner_id)),
            )
        return True

    def recover_expired_leases(self, now: datetime | None = None) -> dict[str, int]:
        timestamp = self._timestamp(now)
        recovered = blocked = 0
        with self._store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(
                "SELECT id, owner_id FROM company_work_items WHERE status = 'running' "
                "AND lease_expires_at IS NOT NULL AND lease_expires_at <= ?",
                (timestamp,),
            ).fetchall()
            for project in rows:
                project_id = project["id"]
                owner_id = project["owner_id"]
                running_stage = db.execute(
                    "SELECT id, side_effect_possible FROM company_work_stages "
                    "WHERE project_id = ? AND owner_id = ? AND status = 'running' "
                    "ORDER BY sequence DESC LIMIT 1",
                    (project_id, owner_id),
                ).fetchone()
                queued_stage = db.execute(
                    "SELECT 1 FROM company_work_stages WHERE project_id = ? AND owner_id = ? "
                    "AND status = 'queued' LIMIT 1",
                    (project_id, owner_id),
                ).fetchone()
                latest_stage = db.execute(
                    "SELECT role_id, status, error_summary FROM company_work_stages "
                    "WHERE project_id = ? AND owner_id = ? ORDER BY sequence DESC LIMIT 1",
                    (project_id, owner_id),
                ).fetchone()

                if running_stage is not None:
                    if running_stage["side_effect_possible"]:
                        db.execute(
                            "UPDATE company_work_items SET status = 'blocked', "
                            "error_summary = 'Worker lease expired during a stage that may have performed an external side effect.', "
                            "fencing_token = fencing_token + 1, lease_owner = NULL, lease_expires_at = NULL, updated_at = ? "
                            "WHERE id = ? AND owner_id = ? AND status = 'running'",
                            (timestamp, project_id, owner_id),
                        )
                        db.execute(
                            "UPDATE company_work_stages SET status = 'blocked', "
                            "error_summary = 'Not automatically replayed because an external side effect may have occurred.', "
                            "fencing_token = fencing_token + 1, lease_owner = NULL, lease_expires_at = NULL, updated_at = ? "
                            "WHERE id = ? AND project_id = ? AND owner_id = ? AND status = 'running'",
                            (timestamp, running_stage["id"], project_id, owner_id),
                        )
                        blocked += 1
                    else:
                        db.execute(
                            "UPDATE company_work_items SET status = 'queued', "
                            "fencing_token = fencing_token + 1, lease_owner = NULL, lease_expires_at = NULL, updated_at = ? "
                            "WHERE id = ? AND owner_id = ? AND status = 'running'",
                            (timestamp, project_id, owner_id),
                        )
                        db.execute(
                            "UPDATE company_work_stages SET status = 'queued', "
                            "fencing_token = fencing_token + 1, lease_owner = NULL, lease_expires_at = NULL, updated_at = ? "
                            "WHERE id = ? AND project_id = ? AND owner_id = ? AND status = 'running'",
                            (timestamp, running_stage["id"], project_id, owner_id),
                        )
                        recovered += 1
                    continue

                if queued_stage is not None:
                    db.execute(
                        "UPDATE company_work_items SET status = 'queued', fencing_token = fencing_token + 1, "
                        "lease_owner = NULL, lease_expires_at = NULL, updated_at = ? "
                        "WHERE id = ? AND owner_id = ? AND status = 'running'",
                        (timestamp, project_id, owner_id),
                    )
                    recovered += 1
                elif latest_stage is not None and latest_stage["status"] in ("blocked", "failed"):
                    db.execute(
                        "UPDATE company_work_items SET status = ?, error_summary = ?, "
                        "fencing_token = fencing_token + 1, lease_owner = NULL, lease_expires_at = NULL, updated_at = ? "
                        "WHERE id = ? AND owner_id = ? AND status = 'running'",
                        (latest_stage["status"], latest_stage["error_summary"], timestamp, project_id, owner_id),
                    )
                    if latest_stage["status"] == "blocked":
                        blocked += 1
                elif (
                    latest_stage is not None
                    and latest_stage["status"] == "completed"
                    and latest_stage["role_id"] in ("company_summary", "coordinator")
                ):
                    db.execute(
                        "UPDATE company_work_items SET status = 'completed', "
                        "decision = CASE WHEN decision = 'revision_requested' THEN 'pending' ELSE decision END, "
                        "error_summary = '', fencing_token = fencing_token + 1, lease_owner = NULL, "
                        "lease_expires_at = NULL, updated_at = ? WHERE id = ? AND owner_id = ? AND status = 'running'",
                        (timestamp, project_id, owner_id),
                    )
                elif latest_stage is not None and latest_stage["status"] == "completed":
                    db.execute(
                        "UPDATE company_work_items SET status = 'blocked', "
                        "error_summary = 'Worker lease expired between employee stages; review the saved outputs and explicitly retry if appropriate.', "
                        "fencing_token = fencing_token + 1, lease_owner = NULL, lease_expires_at = NULL, updated_at = ? "
                        "WHERE id = ? AND owner_id = ? AND status = 'running'",
                        (timestamp, project_id, owner_id),
                    )
                    blocked += 1
                else:
                    db.execute(
                        "UPDATE company_work_items SET status = 'blocked', "
                        "error_summary = 'Expired project lease had no recoverable stage.', "
                        "fencing_token = fencing_token + 1, lease_owner = NULL, lease_expires_at = NULL, updated_at = ? "
                        "WHERE id = ? AND owner_id = ? AND status = 'running'",
                        (timestamp, project_id, owner_id),
                    )
                    blocked += 1
        return {"requeued": recovered, "blocked": blocked}
