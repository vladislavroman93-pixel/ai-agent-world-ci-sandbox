from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4
from pydantic import BaseModel, Field, field_validator, model_validator
import re

class AgentPermissions(BaseModel):
    browser_access: bool = False
    file_read: bool = False
    file_write: bool = False
    external_api: bool = False
    scheduled_automation: bool = False
    require_confirmation: Literal[True] = True


class AgentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    role: str = Field(default="General assistant", max_length=240)
    model_provider: str = Field(default="unconfigured", min_length=1, max_length=64)
    model_name: str | None = Field(default=None, max_length=512)
    provider_connection_id: UUID | None = None
    permissions: AgentPermissions = Field(default_factory=AgentPermissions)

    @field_validator("name", "role")
    @classmethod
    def strip_agent_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("name")
    @classmethod
    def require_agent_name(cls, value: str) -> str:
        if not value:
            raise ValueError("Agent name cannot be blank")
        return value

class AgentRecord(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    name: str
    role: str
    model_provider: str
    model_name: str | None = None
    provider_connection_id: UUID | None = None
    permissions: AgentPermissions = Field(default_factory=AgentPermissions)
    status: Literal["idle", "running", "stopped"] = "idle"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class TaskCreate(BaseModel):
    instruction: str = Field(min_length=1, max_length=2000)

    @field_validator("instruction")
    @classmethod
    def strip_instruction(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Task instruction cannot be blank")
        return value

class TaskRecord(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    agent_id: UUID
    instruction: str
    status: Literal["queued", "running", "completed", "blocked", "failed", "cancelled"]
    output: str
    demo: bool = False
    model_provider: str | None = None
    model_name: str | None = None
    prompt_tokens: int | None = Field(default=None, ge=0)
    completion_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    usage_reported: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class MemoryCreate(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    kind: Literal["note", "experience", "fact"] = "note"

    @field_validator("content")
    @classmethod
    def strip_memory_content(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Memory content cannot be blank")
        return value

class MemoryRecord(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    agent_id: UUID
    content: str
    kind: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class CollaborationTaskCreate(BaseModel):
    agent_ids: list[UUID] = Field(min_length=2, max_length=5)
    instruction: str = Field(min_length=1, max_length=2000)
    owner_feedback: str = Field(default="", max_length=1000)
    previous_deliverable: str = Field(default="", max_length=12000)

    @field_validator("owner_feedback")
    @classmethod
    def strip_owner_feedback(cls, value: str) -> str:
        return value.strip()

    @field_validator("agent_ids")
    @classmethod
    def require_two_distinct_agents(cls, value: list[UUID]) -> list[UUID]:
        if len(set(value)) != len(value):
            raise ValueError("Choose different agents")
        return value

    @field_validator("instruction")
    @classmethod
    def strip_collaboration_instruction(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Collaboration instruction cannot be blank")
        return value


class CollaborationPlan(BaseModel):
    subtasks: list[str] = Field(min_length=1, max_length=4)

    @field_validator("subtasks")
    @classmethod
    def clean_subtasks(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip() for item in value]
        if any(not item for item in cleaned):
            raise ValueError("Every collaboration subtask must be non-empty")
        return cleaned


class CollaborationTaskRecord(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    instruction: str
    status: Literal["completed", "blocked", "failed"]
    runs: list[TaskRecord]
    output: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class CompanyTaskRecord(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    instruction: str
    status: Literal["completed", "blocked", "failed"]
    collaboration: CollaborationTaskRecord | None = None
    review: TaskRecord | None = None
    review_note: str = ""
    decision: Literal["pending", "accepted", "revision_requested", "rejected"] = "pending"
    owner_note: str = Field(default="", max_length=1000)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class CompanyTaskDecisionInput(BaseModel):
    decision: Literal["accepted", "revision_requested", "rejected"]
    owner_note: str = Field(default="", max_length=1000)

    @field_validator("owner_note")
    @classmethod
    def strip_owner_note(cls, value: str) -> str:
        return value.strip()


class CompanyQueueRetryInput(BaseModel):
    confirm_reviewed: Literal[True]
    owner_note: str = Field(min_length=20, max_length=1000)

    @field_validator("owner_note")
    @classmethod
    def strip_retry_note(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 20:
            raise ValueError("Explain the retry decision in at least 20 characters")
        return value


class AgentModelUpdate(BaseModel):
    model_provider: str = Field(default="ollama", min_length=1, max_length=64)
    model_name: str = Field(min_length=1, max_length=512)
    provider_connection_id: UUID | None = None

    @field_validator("model_provider")
    @classmethod
    def normalize_provider_id(cls, value: str) -> str:
        value = value.strip().lower()
        if not value:
            raise ValueError("Model provider cannot be blank")
        return value


class ActivityEvent(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    agent_id: UUID | None = None
    project_id: UUID | None = None
    stage_id: UUID | None = None
    role_id: str | None = Field(default=None, min_length=1, max_length=64)
    sequence: int | None = Field(default=None, ge=1)
    event_type: Literal[
        "agent.created",
        "agent.started",
        "agent.stopped",
        "agent.permissions.updated",
        "agent.tool_approval.confirmed",
        "agent.file.read",
        "agent.file.read.denied",
        "agent.file.write",
        "agent.file.write.denied",
        "memory.deleted",
        "task.started",
        "task.completed",
        "task.blocked",
        "task.cancelled",
        "task.failed",
        "collaboration.completed",
        "collaboration.blocked",
        "collaboration.failed",
        "company.task.started",
        "company.task.completed",
        "company.task.blocked",
        "company.task.failed",
        "company.task.accepted",
        "company.task.revision_requested",
        "company.task.rejected",
        "company.stage.started",
        "company.stage.completed",
        "company.stage.blocked",
        "company.stage.failed",
        "company.stage.cancelled",
    ]
    title: str = Field(min_length=1, max_length=120)
    detail: str = Field(default="", max_length=500)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))



class ToolApprovalCreate(BaseModel):
    action: Literal["browser_submit", "file_write", "external_api_write", "schedule"]
    summary: str = Field(min_length=1, max_length=240)
    target: str = Field(min_length=1, max_length=500)
    payload_preview: str = Field(default="", max_length=4000)

    @field_validator("summary", "target")
    @classmethod
    def strip_approval_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Approval summary and target cannot be blank")
        return value


class AgentFileWrite(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    content: str = Field(max_length=4000)
    approval_id: UUID

    @field_validator("path")
    @classmethod
    def clean_file_path(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("File path cannot be blank")
        return value


class ToolApprovalRecord(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    agent_id: UUID
    owner_id: UUID
    action: Literal["browser_submit", "file_write", "external_api_write", "schedule"]
    summary: str
    target: str
    payload_preview: str = ""
    payload_digest: str
    status: Literal["pending", "approved", "consumed", "expired", "revoked"] = "pending"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime

class UserRegister(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=12, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        value = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email address")
        return value


class UserLogin(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()


class UserPublic(BaseModel):
    id: UUID
    email: str
    created_at: datetime
    email_verified: bool = True


class AuthTokenResponse(BaseModel):
    access_token: str | None = None
    token_type: Literal["bearer"] = "bearer"
    user: UserPublic
    verification_required: bool = False


class UserEmailInput(BaseModel):
    email: str = Field(min_length=5, max_length=254)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        value = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email address")
        return value


class AuthActionTokenInput(BaseModel):
    token: str = Field(min_length=32, max_length=256)


class PasswordResetConfirmInput(AuthActionTokenInput):
    new_password: str = Field(min_length=12, max_length=128)


class ProviderCredentialUpsert(BaseModel):
    api_key: str = Field(min_length=8, max_length=4096)

    @field_validator("api_key")
    @classmethod
    def validate_api_key(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("API key cannot be blank")
        if any(ord(char) < 32 for char in value):
            raise ValueError("API key contains unsupported control characters")
        return value


class ProviderConnectionDetect(BaseModel):
    api_key: str = Field(min_length=8, max_length=4096)

    @field_validator("api_key")
    @classmethod
    def validate_detection_key(cls, value: str) -> str:
        value = value.strip()
        if not value or any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("API key is blank or contains unsupported control characters")
        return value


class ProviderConnectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    provider_id: Literal["openai-compatible", "anthropic", "gemini", "local-ollama", "local-lm-studio"] = "openai-compatible"
    endpoint_url: str | None = Field(default=None, max_length=512)
    api_key: str | None = Field(default=None, min_length=1, max_length=4096)
    local_device_id: UUID | None = None
    auth_mode: Literal["bearer", "api-key-header", "custom-header"] = "bearer"
    auth_header_name: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("auth_header_name")
    @classmethod
    def validate_auth_header_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", value):
            raise ValueError("Authentication header name is invalid")
        if value.lower() in {"host", "content-length", "connection", "transfer-encoding", "upgrade", "proxy-authorization", "proxy-connection", "te", "trailer"}:
            raise ValueError("This HTTP header cannot be used for API authentication")
        return value

    @model_validator(mode="after")
    def validate_auth_configuration(self) -> "ProviderConnectionCreate":
        if self.auth_mode == "custom-header" and not self.auth_header_name:
            raise ValueError("A custom authentication header name is required")
        if self.auth_mode != "custom-header" and self.auth_header_name is not None:
            raise ValueError("A custom header name is only valid with custom-header authentication")
        return self

    @field_validator("name")
    @classmethod
    def validate_connection_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Connection name cannot be blank")
        return value

    @field_validator("api_key")
    @classmethod
    def validate_optional_api_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if any(ord(char) < 32 for char in value):
            raise ValueError("API key contains unsupported control characters")
        return value
