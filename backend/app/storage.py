import os
import sqlite3
from pathlib import Path
from typing import Iterable
from uuid import UUID, uuid4

from .schemas import ActivityEvent, AgentRecord, CompanyTaskRecord, MemoryRecord, TaskRecord, ToolApprovalRecord


class SQLiteStore:
    """Small durable local store; SQLite is file-backed and requires no hosted service."""

    SCHEMA_VERSION = 15

    def __init__(self, database_path: str | None = None) -> None:
        configured = database_path or os.getenv(
            "AI_AGENT_WORLD_DB_PATH", "data/ai_agent_world.sqlite3"
        )
        self._use_uri = configured == ":memory:"
        self.database_path = (
            f"file:ai_agent_world_{uuid4().hex}?mode=memory&cache=shared"
            if self._use_uri else configured
        )
        self.path = Path(configured) if not self._use_uri else None
        self._memory_anchor = (
            sqlite3.connect(self.database_path, uri=True, check_same_thread=False)
            if self._use_uri else None
        )
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10, uri=self._use_uri)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _initialize(self) -> None:
        with self._connect() as db:
            if not self._use_uri:
                db.execute("PRAGMA journal_mode = WAL")
            current_version = db.execute("PRAGMA user_version").fetchone()[0]
            if current_version > self.SCHEMA_VERSION:
                raise RuntimeError(
                    f"Database schema version {current_version} is newer than this application supports"
                )
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS auth_attempts (
                    fingerprint TEXT PRIMARY KEY,
                    window_started_at INTEGER NOT NULL,
                    attempt_count INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    email_verified INTEGER NOT NULL DEFAULT 1,
                    token_version INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS agents (
                    id TEXT PRIMARY KEY,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS agent_owners (
                    agent_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_agent_owners_owner ON agent_owners(owner_id);
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    agent_id TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    agent_id TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS activity (
                    id TEXT PRIMARY KEY,
                    agent_id TEXT,
                    owner_id TEXT,
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_activity_agent ON activity(agent_id);
                CREATE INDEX IF NOT EXISTS idx_tasks_agent ON tasks(agent_id);
                CREATE INDEX IF NOT EXISTS idx_memories_agent ON memories(agent_id);
                """
            )
            if current_version < 2:
                activity_columns = {
                    row["name"] for row in db.execute("PRAGMA table_info(activity)").fetchall()
                }
                if "owner_id" not in activity_columns:
                    db.execute("ALTER TABLE activity ADD COLUMN owner_id TEXT")
                db.execute("CREATE INDEX IF NOT EXISTS idx_activity_owner ON activity(owner_id)")
                db.execute("PRAGMA user_version = 2")

            if current_version < 3:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS tool_approvals ("
                    "id TEXT PRIMARY KEY, agent_id TEXT NOT NULL, owner_id TEXT NOT NULL, "
                    "status TEXT NOT NULL, expires_at TEXT NOT NULL, payload_digest TEXT NOT NULL, "
                    "payload TEXT NOT NULL)"
                )
                db.execute("CREATE INDEX IF NOT EXISTS idx_tool_approvals_owner ON tool_approvals(owner_id, status)")
                db.execute("PRAGMA user_version = 3")

            if current_version < 4:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS provider_credentials ("
                    "owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
                    "provider_id TEXT NOT NULL, ciphertext TEXT NOT NULL, "
                    "last_four TEXT NOT NULL, updated_at TEXT NOT NULL, "
                    "PRIMARY KEY(owner_id, provider_id))"
                )
                db.execute("CREATE INDEX IF NOT EXISTS idx_provider_credentials_owner "
                           "ON provider_credentials(owner_id)")
                db.execute("PRAGMA user_version = 4")

            if current_version < 5:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS company_role_assignments ("
                    "role_id TEXT PRIMARY KEY, "
                    "agent_id TEXT NOT NULL UNIQUE REFERENCES agents(id) ON DELETE CASCADE, "
                    "owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE)"
                )
                db.execute("CREATE INDEX IF NOT EXISTS idx_company_role_owner ON company_role_assignments(owner_id)")
                db.execute("PRAGMA user_version = 5")

            if current_version < 6:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS company_projects ("
                    "id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
                    "payload TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
                )
                db.execute("CREATE INDEX IF NOT EXISTS idx_company_projects_owner ON company_projects(owner_id, created_at)")
                db.execute("PRAGMA user_version = 6")

            if current_version < 7:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS company_work_items ("
                    "id TEXT PRIMARY KEY, "
                    "owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
                    "instruction TEXT NOT NULL, "
                    "status TEXT NOT NULL CHECK(status IN "
                    "('queued','planning','awaiting_approval','running','review','revision_requested',"
                    "'completed','accepted','blocked','failed','cancelled')), "
                    "idempotency_key TEXT NOT NULL, "
                    "role_snapshot_json TEXT NOT NULL, "
                    "attempt INTEGER NOT NULL DEFAULT 0, "
                    "current_stage_id TEXT, "
                    "lease_owner TEXT, lease_expires_at TEXT, "
                    "fencing_token INTEGER NOT NULL DEFAULT 0, "
                    "error_summary TEXT NOT NULL DEFAULT '', "
                    "decision TEXT NOT NULL DEFAULT 'pending', "
                    "owner_note TEXT NOT NULL DEFAULT '', "
                    "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, "
                    "UNIQUE(owner_id, idempotency_key))"
                )
                db.execute(
                    "CREATE INDEX IF NOT EXISTS idx_company_work_items_owner "
                    "ON company_work_items(owner_id, created_at)"
                )
                db.execute(
                    "CREATE INDEX IF NOT EXISTS idx_company_work_items_status "
                    "ON company_work_items(status, created_at)"
                )
                db.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_company_work_one_active_per_owner "
                    "ON company_work_items(owner_id) WHERE status IN "
                    "('queued','planning','awaiting_approval','running','review','revision_requested')"
                )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS company_work_stages ("
                    "id TEXT PRIMARY KEY, "
                    "project_id TEXT NOT NULL REFERENCES company_work_items(id) ON DELETE CASCADE, "
                    "owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
                    "sequence INTEGER NOT NULL, "
                    "role_id TEXT NOT NULL, agent_id TEXT NOT NULL, "
                    "objective TEXT NOT NULL, acceptance_criteria TEXT NOT NULL DEFAULT '', "
                    "dependencies_json TEXT NOT NULL DEFAULT '[]', "
                    "status TEXT NOT NULL CHECK(status IN ('queued','running','completed','blocked','failed','cancelled')), "
                    "attempt INTEGER NOT NULL DEFAULT 0, "
                    "fencing_token INTEGER NOT NULL DEFAULT 0, "
                    "lease_owner TEXT, lease_expires_at TEXT, "
                    "side_effect_possible INTEGER NOT NULL DEFAULT 0 CHECK(side_effect_possible IN (0,1)), "
                    "output TEXT NOT NULL DEFAULT '', error_summary TEXT NOT NULL DEFAULT '', "
                    "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, "
                    "UNIQUE(project_id, sequence))"
                )
                db.execute(
                    "CREATE INDEX IF NOT EXISTS idx_company_work_stages_project "
                    "ON company_work_stages(owner_id, project_id, sequence)"
                )
                db.execute("PRAGMA user_version = 7")

            if current_version < 8:
                company_columns = {
                    row["name"] for row in db.execute("PRAGMA table_info(company_work_items)").fetchall()
                }
                if "revision_count" not in company_columns:
                    db.execute(
                        "ALTER TABLE company_work_items ADD COLUMN revision_count INTEGER NOT NULL DEFAULT 0"
                    )
                db.execute("PRAGMA user_version = 8")

            if current_version < 9:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS revoked_access_tokens ("
                    "token_hash TEXT PRIMARY KEY, expires_at INTEGER NOT NULL, revoked_at INTEGER NOT NULL)"
                )
                db.execute(
                    "CREATE INDEX IF NOT EXISTS idx_revoked_access_tokens_expiry "
                    "ON revoked_access_tokens(expires_at)"
                )
                db.execute("PRAGMA user_version = 9")

            if current_version < 10:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS owner_daily_usage ("
                    "owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
                    "usage_date TEXT NOT NULL, run_units INTEGER NOT NULL DEFAULT 0, "
                    "PRIMARY KEY(owner_id, usage_date))"
                )
                db.execute("CREATE INDEX IF NOT EXISTS idx_owner_daily_usage_date ON owner_daily_usage(usage_date)")
                db.execute("PRAGMA user_version = 10")

            if current_version < 11:
                user_columns = {row["name"] for row in db.execute("PRAGMA table_info(users)").fetchall()}
                if "email_verified" not in user_columns:
                    db.execute("ALTER TABLE users ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 1")
                if "token_version" not in user_columns:
                    db.execute("ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0")
                db.execute(
                    "CREATE TABLE IF NOT EXISTS auth_action_tokens ("
                    "token_hash TEXT PRIMARY KEY, "
                    "user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
                    "purpose TEXT NOT NULL CHECK(purpose IN ('verify','reset')), "
                    "expires_at INTEGER NOT NULL, consumed_at INTEGER)"
                )
                db.execute("CREATE INDEX IF NOT EXISTS idx_auth_action_tokens_user ON auth_action_tokens(user_id, purpose)")
                db.execute("PRAGMA user_version = 11")

            if current_version < 12:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS provider_connections ("
                    "id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
                    "name TEXT NOT NULL, endpoint_url TEXT NOT NULL, ciphertext TEXT, "
                    "last_four TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, "
                    "UNIQUE(owner_id, name))"
                )
                db.execute(
                    "CREATE INDEX IF NOT EXISTS idx_provider_connections_owner "
                    "ON provider_connections(owner_id, created_at)"
                )
                db.execute("PRAGMA user_version = 12")

            if current_version < 13:
                columns = {row["name"] for row in db.execute("PRAGMA table_info(provider_connections)").fetchall()}
                if "provider_id" not in columns:
                    db.execute(
                        "ALTER TABLE provider_connections ADD COLUMN provider_id TEXT NOT NULL DEFAULT 'openai-compatible'"
                    )
                db.execute("PRAGMA user_version = 13")

            if current_version < 14:
                columns = {row["name"] for row in db.execute("PRAGMA table_info(provider_connections)").fetchall()}
                if "local_device_id" not in columns:
                    db.execute("ALTER TABLE provider_connections ADD COLUMN local_device_id TEXT")
                db.execute("PRAGMA user_version = 14")

            if current_version < 15:
                columns = {row["name"] for row in db.execute("PRAGMA table_info(provider_connections)").fetchall()}
                if "auth_mode" not in columns:
                    db.execute("ALTER TABLE provider_connections ADD COLUMN auth_mode TEXT NOT NULL DEFAULT 'bearer'")
                if "auth_header_name" not in columns:
                    db.execute("ALTER TABLE provider_connections ADD COLUMN auth_header_name TEXT")
                db.execute("PRAGMA user_version = 15")

    def consume_auth_attempt(
        self, fingerprint: str, now: int, limit: int = 10, window_seconds: int = 60
    ) -> bool:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT window_started_at, attempt_count FROM auth_attempts WHERE fingerprint = ?",
                (fingerprint,),
            ).fetchone()
            if row is None or now - row["window_started_at"] >= window_seconds:
                db.execute(
                    "INSERT INTO auth_attempts(fingerprint, window_started_at, attempt_count) "
                    "VALUES(?, ?, 1) ON CONFLICT(fingerprint) DO UPDATE SET "
                    "window_started_at=excluded.window_started_at, attempt_count=1",
                    (fingerprint, now),
                )
                allowed = True
            elif row["attempt_count"] >= limit:
                allowed = False
            else:
                db.execute(
                    "UPDATE auth_attempts SET attempt_count = attempt_count + 1 WHERE fingerprint = ?",
                    (fingerprint,),
                )
                allowed = True
            db.execute(
                "DELETE FROM auth_attempts WHERE window_started_at < ?",
                (now - window_seconds * 2,),
            )
            return allowed

    def revoke_access_token(self, token_hash: str, expires_at: int, revoked_at: int) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO revoked_access_tokens(token_hash, expires_at, revoked_at) "
                "VALUES(?, ?, ?) ON CONFLICT(token_hash) DO UPDATE SET "
                "expires_at=excluded.expires_at, revoked_at=excluded.revoked_at",
                (token_hash, expires_at, revoked_at),
            )
            db.execute("DELETE FROM revoked_access_tokens WHERE expires_at <= ?", (revoked_at,))

    def is_access_token_revoked(self, token_hash: str, now: int) -> bool:
        with self._connect() as db:
            row = db.execute(
                "SELECT 1 FROM revoked_access_tokens WHERE token_hash = ? AND expires_at > ?",
                (token_hash, now),
            ).fetchone()
        return row is not None

    def reserve_daily_run_units(self, owner_id: UUID, usage_date: str, units: int, daily_limit: int) -> tuple[bool, int]:
        if units < 1 or daily_limit < 1:
            raise ValueError("Usage units and daily limit must be positive")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT run_units FROM owner_daily_usage WHERE owner_id = ? AND usage_date = ?",
                (str(owner_id), usage_date),
            ).fetchone()
            used = int(row["run_units"]) if row else 0
            if used + units > daily_limit:
                return False, max(0, daily_limit - used)
            db.execute(
                "INSERT INTO owner_daily_usage(owner_id, usage_date, run_units) VALUES(?, ?, ?) "
                "ON CONFLICT(owner_id, usage_date) DO UPDATE SET run_units = run_units + excluded.run_units",
                (str(owner_id), usage_date, units),
            )
            db.execute("DELETE FROM owner_daily_usage WHERE usage_date < date(?, '-7 days')", (usage_date,))
            return True, daily_limit - used - units

    def count_active_tasks(self, owner_id: UUID) -> int:
        with self._connect() as db:
            rows = db.execute(
                "SELECT t.payload FROM tasks t "
                "JOIN agent_owners ao ON ao.agent_id = t.agent_id "
                "WHERE ao.owner_id = ?",
                (str(owner_id),),
            ).fetchall()
        return sum(
            1 for row in rows
            if TaskRecord.model_validate_json(row["payload"]).status in {"queued", "running"}
        )

    def get_daily_run_usage(self, owner_id: UUID, usage_date: str) -> int:
        with self._connect() as db:
            row = db.execute(
                "SELECT run_units FROM owner_daily_usage WHERE owner_id = ? AND usage_date = ?",
                (str(owner_id), usage_date),
            ).fetchone()
        return int(row["run_units"]) if row else 0

    def create_user(
        self, user_id: UUID, email: str, password_hash: str, created_at: str,
        email_verified: bool = True,
    ) -> dict[str, object]:
        with self._connect() as db:
            db.execute(
                "INSERT INTO users(id, email, password_hash, created_at, email_verified, token_version) VALUES(?, ?, ?, ?, ?, 0)",
                (str(user_id), email, password_hash, created_at, int(email_verified)),
            )
        return {
            "id": str(user_id), "email": email, "password_hash": password_hash,
            "created_at": created_at, "email_verified": email_verified, "token_version": 0,
        }

    def get_user_by_email(self, email: str) -> dict[str, object] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT id, email, password_hash, created_at, email_verified, token_version FROM users WHERE email = ? COLLATE NOCASE",
                (email,),
            ).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["email_verified"] = bool(result["email_verified"])
        return result

    def get_user_by_id(self, user_id: UUID) -> dict[str, object] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT id, email, password_hash, created_at, email_verified, token_version FROM users WHERE id = ?",
                (str(user_id),),
            ).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["email_verified"] = bool(result["email_verified"])
        return result

    def set_email_verified(self, user_id: UUID) -> None:
        with self._connect() as db:
            db.execute("UPDATE users SET email_verified = 1 WHERE id = ?", (str(user_id),))

    def update_user_password(self, user_id: UUID, password_hash: str) -> bool:
        with self._connect() as db:
            cursor = db.execute(
                "UPDATE users SET password_hash = ?, token_version = token_version + 1 WHERE id = ?",
                (password_hash, str(user_id)),
            )
            return cursor.rowcount == 1

    def create_auth_action_token(
        self, user_id: UUID, token_hash: str, purpose: str, expires_at: int
    ) -> None:
        if purpose not in {"verify", "reset"}:
            raise ValueError("Unsupported authentication token purpose")
        with self._connect() as db:
            db.execute(
                "DELETE FROM auth_action_tokens WHERE user_id = ? AND purpose = ? AND consumed_at IS NULL",
                (str(user_id), purpose),
            )
            db.execute(
                "INSERT INTO auth_action_tokens(token_hash, user_id, purpose, expires_at) VALUES(?, ?, ?, ?)",
                (token_hash, str(user_id), purpose, expires_at),
            )

    def consume_auth_action_token(self, token_hash: str, purpose: str, now: int) -> UUID | None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT user_id, expires_at, consumed_at FROM auth_action_tokens "
                "WHERE token_hash = ? AND purpose = ?",
                (token_hash, purpose),
            ).fetchone()
            if row is None or row["consumed_at"] is not None or int(row["expires_at"]) <= now:
                return None
            db.execute(
                "UPDATE auth_action_tokens SET consumed_at = ? WHERE token_hash = ? AND consumed_at IS NULL",
                (now, token_hash),
            )
            return UUID(row["user_id"])

    def save_provider_credential(
        self, owner_id: UUID, provider_id: str, ciphertext: str,
        last_four: str, updated_at: str,
    ) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO provider_credentials(owner_id, provider_id, ciphertext, last_four, updated_at) "
                "VALUES(?, ?, ?, ?, ?) ON CONFLICT(owner_id, provider_id) DO UPDATE SET "
                "ciphertext=excluded.ciphertext, last_four=excluded.last_four, updated_at=excluded.updated_at",
                (str(owner_id), provider_id, ciphertext, last_four, updated_at),
            )

    def get_provider_credential(self, owner_id: UUID, provider_id: str) -> str | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT ciphertext FROM provider_credentials WHERE owner_id = ? AND provider_id = ?",
                (str(owner_id), provider_id),
            ).fetchone()
        return str(row["ciphertext"]) if row else None

    def get_provider_credential_metadata(
        self, owner_id: UUID, provider_id: str
    ) -> dict[str, str] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT last_four, updated_at FROM provider_credentials "
                "WHERE owner_id = ? AND provider_id = ?",
                (str(owner_id), provider_id),
            ).fetchone()
        return dict(row) if row else None

    def delete_provider_credential(self, owner_id: UUID, provider_id: str) -> bool:
        with self._connect() as db:
            cursor = db.execute(
                "DELETE FROM provider_credentials WHERE owner_id = ? AND provider_id = ?",
                (str(owner_id), provider_id),
            )
            return cursor.rowcount == 1

    def create_provider_connection(
        self, owner_id: UUID, connection_id: UUID, name: str, endpoint_url: str,
        ciphertext: str | None, last_four: str | None, now: str,
        provider_id: str = "openai-compatible",
        local_device_id: UUID | None = None,
        auth_mode: str = "bearer",
        auth_header_name: str | None = None,
    ) -> dict[str, object]:
        with self._connect() as db:
            db.execute(
                "INSERT INTO provider_connections(id, owner_id, name, endpoint_url, ciphertext, last_four, created_at, updated_at, provider_id, local_device_id, auth_mode, auth_header_name) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (str(connection_id), str(owner_id), name, endpoint_url, ciphertext, last_four, now, now, provider_id, str(local_device_id) if local_device_id else None, auth_mode, auth_header_name),
            )
        result = self.get_provider_connection(owner_id, connection_id)
        if result is None:
            raise RuntimeError("Provider connection could not be persisted.")
        return result

    def get_provider_connection(self, owner_id: UUID, connection_id: UUID) -> dict[str, object] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT id, owner_id, name, endpoint_url, ciphertext, last_four, created_at, updated_at, provider_id, local_device_id, auth_mode, auth_header_name "
                "FROM provider_connections WHERE id = ? AND owner_id = ?",
                (str(connection_id), str(owner_id)),
            ).fetchone()
        return dict(row) if row else None

    def list_provider_connections(self, owner_id: UUID) -> list[dict[str, object]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT id, owner_id, name, endpoint_url, ciphertext, last_four, created_at, updated_at, provider_id, local_device_id "
                "FROM provider_connections WHERE owner_id = ? ORDER BY created_at DESC",
                (str(owner_id),),
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_provider_connection(self, owner_id: UUID, connection_id: UUID) -> bool:
        with self._connect() as db:
            cursor = db.execute(
                "DELETE FROM provider_connections WHERE id = ? AND owner_id = ?",
                (str(connection_id), str(owner_id)),
            )
            return cursor.rowcount == 1

    def save_agent(self, item: AgentRecord, owner_id: UUID | None = None) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO agents(id, payload) VALUES(?, ?) "
                "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                (str(item.id), item.model_dump_json()),
            )
            if owner_id is not None:
                db.execute(
                    "INSERT INTO agent_owners(agent_id, owner_id) VALUES(?, ?) "
                    "ON CONFLICT(agent_id) DO UPDATE SET owner_id=excluded.owner_id",
                    (str(item.id), str(owner_id)),
                )

    def get_agent_owner(self, agent_id: UUID) -> UUID | None:
        with self._connect() as db:
            row = db.execute("SELECT owner_id FROM agent_owners WHERE agent_id = ?", (str(agent_id),)).fetchone()
        return UUID(row["owner_id"]) if row else None

    def get_agent(self, agent_id: UUID) -> AgentRecord | None:
        with self._connect() as db:
            row = db.execute("SELECT payload FROM agents WHERE id = ?", (str(agent_id),)).fetchone()
        return AgentRecord.model_validate_json(row["payload"]) if row else None

    def assign_company_role(self, owner_id: UUID, role_id: str, agent_id: UUID) -> None:
        if self.get_agent_owner(agent_id) != owner_id:
            raise ValueError("The selected agent is not owned by the company owner")
        with self._connect() as db:
            existing = db.execute(
                "SELECT role_id FROM company_role_assignments WHERE agent_id = ? AND owner_id = ?",
                (str(agent_id), str(owner_id)),
            ).fetchone()
            if existing is not None and existing["role_id"] != role_id:
                raise ValueError("This agent is already assigned to another company role")
            db.execute(
                "INSERT INTO company_role_assignments(role_id, agent_id, owner_id) VALUES(?, ?, ?) "
                "ON CONFLICT(role_id) DO UPDATE SET agent_id=excluded.agent_id, owner_id=excluded.owner_id",
                (role_id, str(agent_id), str(owner_id)),
            )

    def remove_company_role_assignment(self, owner_id: UUID, role_id: str) -> bool:
        with self._connect() as db:
            cursor = db.execute(
                "DELETE FROM company_role_assignments WHERE role_id = ? AND owner_id = ?",
                (role_id, str(owner_id)),
            )
            return cursor.rowcount == 1

    def list_company_role_assignments(self, owner_id: UUID) -> list[dict[str, str]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT a.role_id, a.agent_id, ag.payload FROM company_role_assignments a "
                "JOIN agents ag ON ag.id = a.agent_id WHERE a.owner_id = ? ORDER BY a.role_id",
                (str(owner_id),),
            ).fetchall()
        result = []
        for row in rows:
            agent = AgentRecord.model_validate_json(row["payload"])
            result.append({
                "role_id": row["role_id"],
                "agent_id": row["agent_id"],
                "agent_name": agent.name,
                "agent_status": agent.status,
            })
        return result

    def save_company_project(self, owner_id: UUID, item: CompanyTaskRecord) -> None:
        with self._connect() as db:
            cursor = db.execute(
                "INSERT INTO company_projects(id, owner_id, payload, created_at, updated_at) "
                "VALUES(?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                "payload=excluded.payload, updated_at=excluded.updated_at "
                "WHERE company_projects.owner_id=excluded.owner_id",
                (str(item.id), str(owner_id), item.model_dump_json(),
                 item.created_at.isoformat(), item.updated_at.isoformat()),
            )
            if cursor.rowcount != 1:
                raise ValueError("Company project does not belong to this owner")

    def get_company_project(self, owner_id: UUID, project_id: UUID) -> CompanyTaskRecord | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT payload FROM company_projects WHERE id = ? AND owner_id = ?",
                (str(project_id), str(owner_id)),
            ).fetchone()
        return CompanyTaskRecord.model_validate_json(row["payload"]) if row else None

    def list_company_projects(self, owner_id: UUID, limit: int = 20) -> list[CompanyTaskRecord]:
        bounded_limit = max(1, min(limit, 100))
        with self._connect() as db:
            rows = db.execute(
                "SELECT payload FROM company_projects WHERE owner_id = ? ORDER BY created_at DESC LIMIT ?",
                (str(owner_id), bounded_limit),
            ).fetchall()
        return [CompanyTaskRecord.model_validate_json(row["payload"]) for row in rows]

    def update_company_project_decision(
        self, owner_id: UUID, item: CompanyTaskRecord
    ) -> bool:
        with self._connect() as db:
            cursor = db.execute(
                "UPDATE company_projects SET payload = ?, updated_at = ? WHERE id = ? AND owner_id = ?",
                (item.model_dump_json(), item.updated_at.isoformat(), str(item.id), str(owner_id)),
            )
        return cursor.rowcount == 1

    def list_agents_for_owner(self, owner_id: UUID) -> list[AgentRecord]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT a.payload FROM agents a JOIN agent_owners o ON o.agent_id = a.id "
                "WHERE o.owner_id = ? ORDER BY a.rowid", (str(owner_id),)
            ).fetchall()
        return [AgentRecord.model_validate_json(row["payload"]) for row in rows]

    def create_task_if_active_limit(self, item: TaskRecord, owner_id: UUID, active_limit: int) -> bool:
        """Atomically enforce an owner's active-task cap and persist a queued task."""
        if active_limit < 1:
            raise ValueError("Active task limit must be positive")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(
                "SELECT t.payload FROM tasks t "
                "JOIN agent_owners ao ON ao.agent_id = t.agent_id "
                "WHERE ao.owner_id = ?",
                (str(owner_id),),
            ).fetchall()
            active_count = sum(
                1 for row in rows
                if TaskRecord.model_validate_json(row["payload"]).status in {"queued", "running"}
            )
            if active_count >= active_limit:
                return False
            owner_row = db.execute(
                "SELECT 1 FROM agent_owners WHERE agent_id = ? AND owner_id = ?",
                (str(item.agent_id), str(owner_id)),
            ).fetchone()
            if owner_row is None:
                raise ValueError("Task agent does not belong to this owner")
            db.execute(
                "INSERT INTO tasks(id, agent_id, payload) VALUES(?, ?, ?)",
                (str(item.id), str(item.agent_id), item.model_dump_json()),
            )
            return True

    def save_task(self, item: TaskRecord) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO tasks(id, agent_id, payload) VALUES(?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                (str(item.id), str(item.agent_id), item.model_dump_json()),
            )

    def save_memory(self, item: MemoryRecord) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO memories(id, agent_id, payload) VALUES(?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                (str(item.id), str(item.agent_id), item.model_dump_json()),
            )

    def delete_memory(self, memory_id: UUID, agent_id: UUID) -> bool:
        with self._connect() as db:
            cursor = db.execute(
                "DELETE FROM memories WHERE id = ? AND agent_id = ?",
                (str(memory_id), str(agent_id)),
            )
            return cursor.rowcount > 0

    def save_activity(self, item: ActivityEvent, owner_id: UUID | None = None) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO activity(id, agent_id, owner_id, payload) VALUES(?, ?, ?, ?)",
                (str(item.id), str(item.agent_id) if item.agent_id else None,
                 str(owner_id) if owner_id else None, item.model_dump_json()),
            )

    def list_activity(self, limit: int = 50, agent_id: UUID | None = None,
                      owner_id: UUID | None = None) -> list[ActivityEvent]:
        bounded_limit = max(1, min(limit, 100))
        clauses, values = [], []
        if owner_id is not None:
            clauses.append("owner_id = ?")
            values.append(str(owner_id))
        if agent_id is not None:
            clauses.append("agent_id = ?")
            values.append(str(agent_id))
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self._connect() as db:
            rows = db.execute(
                f"SELECT payload FROM activity{where} ORDER BY rowid DESC LIMIT ?",
                (*values, bounded_limit),
            ).fetchall()
        return [ActivityEvent.model_validate_json(row["payload"]) for row in rows]

    def list_activity_stream(self, owner_id: UUID, after_id: int | None = None,
                             limit: int = 100) -> list[tuple[int, ActivityEvent]]:
        bounded_limit = max(1, min(limit, 100))
        with self._connect() as db:
            if after_id is None:
                rows = db.execute(
                    "SELECT rowid, payload FROM activity WHERE owner_id = ? "
                    "ORDER BY rowid DESC LIMIT ?",
                    (str(owner_id), bounded_limit),
                ).fetchall()
                rows = list(reversed(rows))
            else:
                rows = db.execute(
                    "SELECT rowid, payload FROM activity WHERE owner_id = ? AND rowid > ? "
                    "ORDER BY rowid ASC LIMIT ?",
                    (str(owner_id), max(0, after_id), bounded_limit),
                ).fetchall()
        return [
            (int(row["rowid"]), ActivityEvent.model_validate_json(row["payload"]))
            for row in rows
        ]

    def load_agents(self) -> list[AgentRecord]:
        with self._connect() as db:
            rows = db.execute("SELECT payload FROM agents ORDER BY rowid").fetchall()
        return [AgentRecord.model_validate_json(row["payload"]) for row in rows]

    def model_usage_for_owner(self, owner_id: UUID) -> dict[str, object]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT t.payload FROM tasks t "
                "JOIN agent_owners ao ON ao.agent_id = t.agent_id "
                "WHERE ao.owner_id = ? ORDER BY t.rowid",
                (str(owner_id),),
            ).fetchall()
        prompt_tokens = completion_tokens = total_tokens = 0
        reported_tasks = 0
        by_provider: dict[str, dict[str, int]] = {}
        by_model: dict[str, dict[str, int]] = {}
        recent_usage: list[dict[str, object]] = []
        for row in rows:
            task = TaskRecord.model_validate_json(row["payload"])
            if not task.usage_reported:
                continue
            recent_usage.append({
                "task_id": str(task.id),
                "agent_id": str(task.agent_id),
                "instruction": task.instruction[:180],
                "status": task.status,
                "provider": task.model_provider or "unknown",
                "model": task.model_name or "unknown",
                "prompt_tokens": task.prompt_tokens or 0,
                "completion_tokens": task.completion_tokens or 0,
                "total_tokens": task.total_tokens or ((task.prompt_tokens or 0) + (task.completion_tokens or 0)),
                "created_at": task.created_at.isoformat(),
            })
            reported_tasks += 1
            prompt = task.prompt_tokens or 0
            completion = task.completion_tokens or 0
            prompt_tokens += prompt
            completion_tokens += completion
            total_tokens += task.total_tokens or (prompt + completion)
            provider = task.model_provider or "unknown"
            model = task.model_name or "unknown"
            bucket = by_provider.setdefault(provider, {
                "tasks": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0
            })
            for target in (bucket, by_model.setdefault(f"{provider}:{model}", {
                "tasks": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0
            })):
                target["tasks"] += 1
                target["prompt_tokens"] += prompt
                target["completion_tokens"] += completion
                target["total_tokens"] += task.total_tokens or (prompt + completion)
        return {
            "reported_tasks": reported_tasks,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "by_provider": by_provider,
            "by_model": by_model,
            "recent_usage": list(reversed(recent_usage[-20:])),
        }

    def usage_analytics_for_owner(self, owner_id: UUID, days: int = 30) -> dict[str, object]:
        """Return owner-scoped daily and per-agent task/token aggregates.

        Token totals include only provider-reported usage. Dates use the task
        creation timestamp in UTC; this is the available persisted timestamp,
        not an asserted model-call completion time.
        """
        bounded_days = max(1, min(days, 365))
        with self._connect() as db:
            rows = db.execute(
                "SELECT t.payload, a.payload AS agent_payload FROM tasks t "
                "JOIN agent_owners ao ON ao.agent_id = t.agent_id "
                "JOIN agents a ON a.id = t.agent_id "
                "WHERE ao.owner_id = ? ORDER BY t.rowid",
                (str(owner_id),),
            ).fetchall()

        from datetime import datetime, timedelta, timezone

        today = datetime.now(timezone.utc).date()
        start_date = today - timedelta(days=bounded_days - 1)
        daily: dict[str, dict[str, int]] = {}
        agents: dict[str, dict[str, object]] = {}
        for offset in range(bounded_days):
            day = (start_date + timedelta(days=offset)).isoformat()
            daily[day] = {
                "tasks": 0, "reported_tasks": 0, "prompt_tokens": 0,
                "completion_tokens": 0, "total_tokens": 0, "by_model": {},
            }

        for row in rows:
            task = TaskRecord.model_validate_json(row["payload"])
            agent = AgentRecord.model_validate_json(row["agent_payload"])
            day = task.created_at.astimezone(timezone.utc).date().isoformat()
            if day not in daily:
                continue
            daily_bucket = daily[day]
            daily_bucket["tasks"] += 1
            key = str(task.agent_id)
            bucket = agents.setdefault(key, {
                "agent_id": key,
                "agent_name": agent.name,
                "tasks": 0,
                "completed_tasks": 0,
                "failed_tasks": 0,
                "blocked_tasks": 0,
                "cancelled_tasks": 0,
                "reported_tasks": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "by_model": {},
            })
            bucket["tasks"] += 1
            if task.status == "completed":
                bucket["completed_tasks"] += 1
            elif task.status == "failed":
                bucket["failed_tasks"] += 1
            elif task.status == "blocked":
                bucket["blocked_tasks"] += 1
            elif task.status == "cancelled":
                bucket["cancelled_tasks"] += 1

            if not task.usage_reported:
                continue
            prompt = task.prompt_tokens or 0
            completion = task.completion_tokens or 0
            total = task.total_tokens if task.total_tokens is not None else prompt + completion
            daily_bucket["reported_tasks"] += 1
            daily_bucket["prompt_tokens"] += prompt
            daily_bucket["completion_tokens"] += completion
            daily_bucket["total_tokens"] += total
            bucket["reported_tasks"] += 1
            bucket["prompt_tokens"] += prompt
            bucket["completion_tokens"] += completion
            bucket["total_tokens"] += total
            model_key = f"{task.model_provider or 'unknown'}:{task.model_name or 'unknown'}"
            by_model = bucket["by_model"]
            model_bucket = by_model.setdefault(model_key, {
                "tasks": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
            })
            model_bucket["tasks"] += 1
            model_bucket["prompt_tokens"] += prompt
            model_bucket["completion_tokens"] += completion
            model_bucket["total_tokens"] += total
            daily_models = daily_bucket["by_model"]
            daily_model_bucket = daily_models.setdefault(model_key, {
                "tasks": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
            })
            daily_model_bucket["tasks"] += 1
            daily_model_bucket["prompt_tokens"] += prompt
            daily_model_bucket["completion_tokens"] += completion
            daily_model_bucket["total_tokens"] += total

        return {
            "days": bounded_days,
            "from": start_date.isoformat(),
            "to": today.isoformat(),
            "daily": [{"date": day, **values} for day, values in daily.items()],
            "agents": sorted(agents.values(), key=lambda item: str(item["agent_name"]).lower()),
        }

    def load_tasks(self) -> list[TaskRecord]:
        with self._connect() as db:
            rows = db.execute("SELECT payload FROM tasks ORDER BY rowid").fetchall()
        return [TaskRecord.model_validate_json(row["payload"]) for row in rows]

    def load_memories(self) -> list[MemoryRecord]:
        with self._connect() as db:
            rows = db.execute("SELECT payload FROM memories ORDER BY rowid").fetchall()
        return [MemoryRecord.model_validate_json(row["payload"]) for row in rows]

    def list_tasks_for_agent(self, agent_id: UUID, limit: int = 50) -> list[TaskRecord]:
        bounded_limit = max(1, min(limit, 100))
        with self._connect() as db:
            rows = db.execute(
                "SELECT payload FROM tasks WHERE agent_id = ? ORDER BY rowid DESC LIMIT ?",
                (str(agent_id), bounded_limit),
            ).fetchall()
        return [TaskRecord.model_validate_json(row["payload"]) for row in rows]


    def save_tool_approval(self, item: ToolApprovalRecord) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO tool_approvals(id, agent_id, owner_id, status, expires_at, payload_digest, payload) "
                "VALUES(?, ?, ?, ?, ?, ?, ?)",
                (str(item.id), str(item.agent_id), str(item.owner_id), item.status,
                 item.expires_at.isoformat(), item.payload_digest, item.model_dump_json()),
            )

    def get_tool_approval(self, approval_id: UUID, owner_id: UUID) -> ToolApprovalRecord | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT payload FROM tool_approvals WHERE id = ? AND owner_id = ?",
                (str(approval_id), str(owner_id)),
            ).fetchone()
        return ToolApprovalRecord.model_validate_json(row["payload"]) if row else None

    def confirm_tool_approval(self, approval_id: UUID, owner_id: UUID, now) -> ToolApprovalRecord | None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT payload FROM tool_approvals WHERE id = ? AND owner_id = ?",
                (str(approval_id), str(owner_id)),
            ).fetchone()
            if row is None:
                return None
            item = ToolApprovalRecord.model_validate_json(row["payload"])
            if item.status != "pending":
                return None
            if item.expires_at <= now:
                expired = item.model_copy(update={"status": "expired"})
                db.execute(
                    "UPDATE tool_approvals SET status = ?, payload = ? WHERE id = ?",
                    ("expired", expired.model_dump_json(), str(approval_id)),
                )
                return None
            approved = item.model_copy(update={"status": "approved"})
            db.execute(
                "UPDATE tool_approvals SET status = ?, payload = ? WHERE id = ? AND status = 'pending'",
                ("approved", approved.model_dump_json(), str(approval_id)),
            )
            return approved

    def consume_tool_approval(
        self, approval_id: UUID, owner_id: UUID, agent_id: UUID,
        action: str, payload_digest: str, now,
    ) -> bool:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT payload FROM tool_approvals WHERE id = ? AND owner_id = ? "
                "AND agent_id = ? AND status = 'approved'",
                (str(approval_id), str(owner_id), str(agent_id)),
            ).fetchone()
            if row is None:
                return False
            item = ToolApprovalRecord.model_validate_json(row["payload"])
            if item.expires_at <= now or item.action != action or item.payload_digest != payload_digest:
                return False
            cursor = db.execute(
                "UPDATE tool_approvals SET status = 'consumed' "
                "WHERE id = ? AND owner_id = ? AND agent_id = ? AND status = 'approved'",
                (str(approval_id), str(owner_id), str(agent_id)),
            )
            if cursor.rowcount != 1:
                return False
            consumed = item.model_copy(update={"status": "consumed"})
            db.execute(
                "UPDATE tool_approvals SET payload = ? WHERE id = ?",
                (consumed.model_dump_json(), str(approval_id)),
            )
            return True

    def backup_to(self, destination: str) -> Path:
        target_path = Path(destination)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        if self.path is not None and target_path.resolve() == self.path.resolve():
            raise ValueError("Backup destination must differ from the live database")
        source = self._connect()
        target = sqlite3.connect(str(target_path))
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
        return target_path

    def integrity_check(self) -> str:
        with self._connect() as db:
            result = db.execute("PRAGMA integrity_check").fetchone()
        return str(result[0])

    def check_health(self) -> bool:
        with self._connect() as db:
            row = db.execute("SELECT 1").fetchone()
        return row is not None

    def clear(self) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM local_device_pairings")
            db.execute("DELETE FROM local_devices")
            db.execute("DELETE FROM company_work_stages")
            db.execute("DELETE FROM company_work_items")
            db.execute("DELETE FROM company_projects")
            db.execute("DELETE FROM company_role_assignments")
            db.execute("DELETE FROM tool_approvals")
            db.execute("DELETE FROM provider_connections")
            db.execute("DELETE FROM provider_credentials")
            db.execute("DELETE FROM auth_attempts")
            db.execute("DELETE FROM revoked_access_tokens")
            db.execute("DELETE FROM owner_daily_usage")
            db.execute("DELETE FROM auth_action_tokens")
            db.execute("DELETE FROM activity")
            db.execute("DELETE FROM agent_task_jobs")
            db.execute("DELETE FROM tasks")
            db.execute("DELETE FROM memories")
            db.execute("DELETE FROM agent_owners")
            db.execute("DELETE FROM agents")
            db.execute("DELETE FROM users")
