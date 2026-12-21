from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.file_sandbox import (
    AgentFileSandbox, AgentSandboxManager, SandboxFileError, SandboxPathError,
    file_write_digest,
)
from app.permissions import ToolPermissionDenied
from app.schemas import AgentPermissions, ToolApprovalRecord
from app.storage import SQLiteStore


def _approved_write(store, owner_id, agent_id, relative_path, content):
    digest = file_write_digest(relative_path, content)
    approval = ToolApprovalRecord(
        agent_id=agent_id, owner_id=owner_id, action="file_write",
        summary="Write a file", target=relative_path,
        payload_preview="Approved file content", payload_digest=digest,
        created_at=datetime.now(timezone.utc),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        status="approved",
    )
    store.save_tool_approval(approval)
    return approval


def test_reads_and_writes_stay_inside_agent_root(tmp_path):
    root = tmp_path / "agent"; root.mkdir(); (root / "notes").mkdir()
    store = SQLiteStore(str(tmp_path / "approvals.sqlite3"))
    owner_id, agent_id, content = uuid4(), uuid4(), b"private agent note"
    approval = _approved_write(store, owner_id, agent_id, "notes/result.txt", content)
    with AgentFileSandbox(root) as sandbox:
        sandbox.write_bytes("notes/result.txt", content, AgentPermissions(file_write=True),
            approval_id=approval.id, owner_id=owner_id, agent_id=agent_id, store=store)
        assert sandbox.read_bytes("notes/result.txt", AgentPermissions(file_read=True)) == content


@pytest.mark.parametrize("path", ["../outside.txt", "/etc/passwd", "notes/../../outside", r"notes\\..\\outside"])
def test_rejects_traversal_and_absolute_paths(tmp_path, path):
    root = tmp_path / "agent"; root.mkdir()
    with AgentFileSandbox(root) as sandbox:
        with pytest.raises(SandboxPathError):
            sandbox.read_bytes(path, AgentPermissions(file_read=True))


def test_rejects_symlinked_directory_escape(tmp_path):
    root, outside = tmp_path / "agent", tmp_path / "outside"
    root.mkdir(); outside.mkdir(); (outside / "secret.txt").write_text("outside")
    (root / "escape").symlink_to(outside, target_is_directory=True)
    with AgentFileSandbox(root) as sandbox:
        with pytest.raises(OSError):
            sandbox.read_bytes("escape/secret.txt", AgentPermissions(file_read=True))


def test_rejects_symlink_file_and_does_not_modify_target(tmp_path):
    root = tmp_path / "agent"; root.mkdir()
    outside = tmp_path / "outside.txt"; outside.write_text("untouched")
    (root / "link.txt").symlink_to(outside)
    store = SQLiteStore(str(tmp_path / "approvals.sqlite3"))
    owner_id, agent_id, content = uuid4(), uuid4(), b"changed"
    approval = _approved_write(store, owner_id, agent_id, "link.txt", content)
    with AgentFileSandbox(root) as sandbox:
        with pytest.raises(SandboxFileError):
            sandbox.write_bytes("link.txt", content, AgentPermissions(file_write=True),
                approval_id=approval.id, owner_id=owner_id, agent_id=agent_id, store=store)
    assert outside.read_text() == "untouched"


def test_read_and_write_require_permissions(tmp_path):
    root = tmp_path / "agent"; root.mkdir(); (root / "note.txt").write_text("hello")
    with AgentFileSandbox(root) as sandbox:
        with pytest.raises(ToolPermissionDenied):
            sandbox.read_bytes("note.txt", AgentPermissions())
        with pytest.raises(ToolPermissionDenied):
            sandbox.write_bytes("note.txt", b"no", AgentPermissions(),
                approval_id=uuid4(), owner_id=uuid4(), agent_id=uuid4(),
                store=SQLiteStore(str(tmp_path / "approvals.sqlite3")))


def test_rejects_oversized_reads_and_writes(tmp_path):
    root = tmp_path / "agent"; root.mkdir(); (root / "large.txt").write_bytes(b"12345")
    with AgentFileSandbox(root, max_file_bytes=4) as sandbox:
        with pytest.raises(SandboxFileError):
            sandbox.read_bytes("large.txt", AgentPermissions(file_read=True))
        with pytest.raises(SandboxFileError):
            sandbox.write_bytes("new.txt", b"12345", AgentPermissions(file_write=True),
                approval_id=uuid4(), owner_id=uuid4(), agent_id=uuid4(),
                store=SQLiteStore(str(tmp_path / "approvals.sqlite3")))


def test_write_digest_binds_path_and_exact_content():
    assert file_write_digest("a.txt", b"same") != file_write_digest("b.txt", b"same")
    assert file_write_digest("a.txt", b"same") != file_write_digest("a.txt", b"other")


def test_manager_creates_stable_distinct_owner_agent_roots(tmp_path):
    manager = AgentSandboxManager(tmp_path / "agent-data")
    owner_a, owner_b, agent_a, agent_b = uuid4(), uuid4(), uuid4(), uuid4()
    with manager.open_agent(owner_a, agent_a) as first:
        with manager.open_agent(owner_a, agent_b) as second:
            assert first.root != second.root
            (first.root / "private.txt").write_text("agent a")
            assert not (second.root / "private.txt").exists()
        with manager.open_agent(owner_b, agent_a) as third:
            assert first.root != third.root
            assert not (third.root / "private.txt").exists()
    with manager.open_agent(owner_a, agent_a) as reopened:
        assert (reopened.root / "private.txt").read_text() == "agent a"


def test_manager_rejects_symlinked_owner_directory(tmp_path):
    base = tmp_path / "agent-data"; base.mkdir()
    outside = tmp_path / "outside"; outside.mkdir()
    owner_id, agent_id = uuid4(), uuid4()
    (base / str(owner_id)).symlink_to(outside, target_is_directory=True)
    manager = AgentSandboxManager(base)
    with pytest.raises(ValueError):
        manager.open_agent(owner_id, agent_id)


def test_manager_restricts_directory_permissions(tmp_path):
    manager = AgentSandboxManager(tmp_path / "agent-data")
    with manager.open_agent(uuid4(), uuid4()) as sandbox:
        assert sandbox.root.stat().st_mode & 0o077 == 0



def test_invalid_parent_does_not_consume_file_write_approval(tmp_path):
    root = tmp_path / "agent"
    root.mkdir()
    store = SQLiteStore(str(tmp_path / "approvals.sqlite3"))
    owner_id, agent_id = uuid4(), uuid4()
    content = b"save after parent exists"
    approval = _approved_write(store, owner_id, agent_id, "notes/result.txt", content)

    with AgentFileSandbox(root) as sandbox:
        with pytest.raises(FileNotFoundError):
            sandbox.write_bytes(
                "notes/result.txt",
                content,
                AgentPermissions(file_write=True),
                approval_id=approval.id,
                owner_id=owner_id,
                agent_id=agent_id,
                store=store,
            )

        (root / "notes").mkdir()
        sandbox.write_bytes(
            "notes/result.txt",
            content,
            AgentPermissions(file_write=True),
            approval_id=approval.id,
            owner_id=owner_id,
            agent_id=agent_id,
            store=store,
        )

    assert (root / "notes" / "result.txt").read_bytes() == content
