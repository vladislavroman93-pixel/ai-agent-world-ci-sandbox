import sqlite3
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator


class AgentConversation(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    owner_id: UUID
    agent_id: UUID
    title: str = Field(min_length=1, max_length=120)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AgentConversationMessage(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    conversation_id: UUID
    owner_id: UUID
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=12000)
    task_id: UUID | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ConversationCreate(BaseModel):
    title: str = Field(default="New conversation", min_length=1, max_length=120)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Conversation title cannot be blank")
        return value


class ConversationMessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=4000)

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Message cannot be blank")
        return value


class ConversationStore:
    """Owner-scoped persistent conversations stored in the application's SQLite database."""

    def __init__(self, database_path: str, use_uri: bool = False) -> None:
        self.database_path = database_path
        self.use_uri = use_uri
        self._anchor = (
            sqlite3.connect(database_path, uri=True, check_same_thread=False)
            if use_uri else None
        )
        with self._connect() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS agent_conversations (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )
            db.execute(
                """CREATE INDEX IF NOT EXISTS idx_agent_conversations_owner_agent
                   ON agent_conversations(owner_id, agent_id, updated_at DESC)"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS agent_conversation_messages (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL REFERENCES agent_conversations(id) ON DELETE CASCADE,
                    owner_id TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('user','assistant')),
                    content TEXT NOT NULL,
                    task_id TEXT,
                    created_at TEXT NOT NULL
                )"""
            )
            db.execute(
                """CREATE INDEX IF NOT EXISTS idx_agent_conversation_messages_history
                   ON agent_conversation_messages(owner_id, conversation_id, created_at, id)"""
            )

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database_path, timeout=10, uri=self.use_uri)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def create(self, item: AgentConversation) -> AgentConversation:
        with self._connect() as db:
            db.execute(
                "INSERT INTO agent_conversations(id, owner_id, agent_id, title, created_at, updated_at) VALUES(?,?,?,?,?,?)",
                (str(item.id), str(item.owner_id), str(item.agent_id), item.title,
                 item.created_at.isoformat(), item.updated_at.isoformat()),
            )
        return item

    def get(self, conversation_id: UUID, owner_id: UUID) -> AgentConversation | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM agent_conversations WHERE id = ? AND owner_id = ?",
                (str(conversation_id), str(owner_id)),
            ).fetchone()
        return AgentConversation.model_validate(dict(row)) if row else None

    def list_for_agent(self, agent_id: UUID, owner_id: UUID, limit: int = 50) -> list[AgentConversation]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM agent_conversations WHERE agent_id = ? AND owner_id = ? ORDER BY updated_at DESC LIMIT ?",
                (str(agent_id), str(owner_id), max(1, min(limit, 100))),
            ).fetchall()
        return [AgentConversation.model_validate(dict(row)) for row in rows]

    def list_messages(self, conversation_id: UUID, owner_id: UUID, limit: int = 100) -> list[AgentConversationMessage]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM agent_conversation_messages WHERE conversation_id = ? AND owner_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (str(conversation_id), str(owner_id), max(1, min(limit, 200))),
            ).fetchall()
        return [AgentConversationMessage.model_validate(dict(row)) for row in reversed(rows)]

    def add_message(self, item: AgentConversationMessage) -> AgentConversationMessage:
        now = item.created_at.isoformat()
        with self._connect() as db:
            db.execute(
                "INSERT INTO agent_conversation_messages(id, conversation_id, owner_id, role, content, task_id, created_at) VALUES(?,?,?,?,?,?,?)",
                (str(item.id), str(item.conversation_id), str(item.owner_id), item.role,
                 item.content, str(item.task_id) if item.task_id else None, now),
            )
            db.execute(
                "UPDATE agent_conversations SET updated_at = ? WHERE id = ? AND owner_id = ?",
                (now, str(item.conversation_id), str(item.owner_id)),
            )
        return item

    def recover_interrupted_task(
        self, task_id: UUID, owner_id: UUID, output: str
    ) -> bool:
        """Add one visible assistant failure reply when a conversation task was interrupted by restart."""
        content = output.strip()[:12000] or "The task was interrupted before a reply could be saved."
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            user_message = db.execute(
                "SELECT conversation_id FROM agent_conversation_messages "
                "WHERE task_id = ? AND owner_id = ? AND role = 'user' "
                "ORDER BY rowid DESC LIMIT 1",
                (str(task_id), str(owner_id)),
            ).fetchone()
            if user_message is None:
                return False
            existing_reply = db.execute(
                "SELECT 1 FROM agent_conversation_messages "
                "WHERE task_id = ? AND owner_id = ? AND role = 'assistant' LIMIT 1",
                (str(task_id), str(owner_id)),
            ).fetchone()
            if existing_reply is not None:
                return False
            db.execute(
                "INSERT INTO agent_conversation_messages "
                "(id, conversation_id, owner_id, role, content, task_id, created_at) "
                "VALUES (?, ?, ?, 'assistant', ?, ?, ?)",
                (
                    str(uuid4()), user_message["conversation_id"], str(owner_id),
                    content, str(task_id), now,
                ),
            )
            db.execute(
                "UPDATE agent_conversations SET updated_at = ? "
                "WHERE id = ? AND owner_id = ?",
                (now, user_message["conversation_id"], str(owner_id)),
            )
        return True
