from __future__ import annotations

import hashlib
import os
import secrets
import stat
from pathlib import Path, PurePosixPath
from typing import Final
from uuid import UUID

from .permissions import authorize_tool_action
from .schemas import AgentPermissions
from .storage import SQLiteStore

_DIRECTORY_FLAGS: Final[int] = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
_FILE_FLAGS: Final[int] = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)


class SandboxPathError(ValueError):
    """Raised when a requested path is outside or unsafe for an agent sandbox."""


class SandboxFileError(OSError):
    """Raised when a sandbox operation targets an unsupported file."""


def file_write_digest(relative_path: str, content: bytes) -> str:
    """Bind an approval to both the normalized relative path and exact bytes."""
    normalized = _validated_parts(relative_path)
    return hashlib.sha256(
        ("/".join(normalized)).encode("utf-8") + b"\0" + content
    ).hexdigest()


def _validated_parts(relative_path: str) -> tuple[str, ...]:
    if not isinstance(relative_path, str) or not relative_path or "\0" in relative_path:
        raise SandboxPathError("A non-empty relative path is required")
    if "\\" in relative_path or ":" in relative_path:
        raise SandboxPathError("Only portable POSIX-style relative paths are allowed")
    path = PurePosixPath(relative_path)
    if path.is_absolute():
        raise SandboxPathError("Absolute paths are not allowed")
    parts = path.parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise SandboxPathError("Path traversal is not allowed")
    return parts


class AgentFileSandbox:
    """Descriptor-based per-agent file sandbox.

    The root is supplied by trusted server code, never by an API caller.
    Directory traversal uses openat-style dir_fd operations with O_NOFOLLOW,
    so symlinked directories cannot redirect access outside the sandbox.
    """

    def __init__(self, root: str | Path, *, max_file_bytes: int = 1_000_000) -> None:
        if max_file_bytes < 1:
            raise ValueError("max_file_bytes must be positive")
        resolved_root = Path(root).resolve(strict=True)
        if not resolved_root.is_dir():
            raise ValueError("Sandbox root must be an existing directory")
        self.root = resolved_root
        self.max_file_bytes = max_file_bytes
        self._root_fd = os.open(resolved_root, _DIRECTORY_FLAGS)

    def close(self) -> None:
        if self._root_fd is not None:
            os.close(self._root_fd)
            self._root_fd = None

    def __enter__(self) -> AgentFileSandbox:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _open_parent(self, parts: tuple[str, ...]) -> tuple[int, str]:
        if self._root_fd is None:
            raise ValueError("Sandbox is closed")
        current_fd = os.dup(self._root_fd)
        try:
            for part in parts[:-1]:
                next_fd = os.open(part, _DIRECTORY_FLAGS, dir_fd=current_fd)
                os.close(current_fd)
                current_fd = next_fd
            return current_fd, parts[-1]
        except Exception:
            os.close(current_fd)
            raise

    def read_bytes(self, relative_path: str, permissions: AgentPermissions) -> bytes:
        authorize_tool_action(permissions, "file_read")
        parts = _validated_parts(relative_path)
        parent_fd, leaf = self._open_parent(parts)
        try:
            file_fd = os.open(leaf, _FILE_FLAGS, dir_fd=parent_fd)
            try:
                info = os.fstat(file_fd)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise SandboxFileError("Only regular, single-link files may be read")
                if info.st_size > self.max_file_bytes:
                    raise SandboxFileError("File exceeds the configured size limit")
                chunks: list[bytes] = []
                total = 0
                while True:
                    chunk = os.read(file_fd, min(65536, self.max_file_bytes + 1 - total))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    total += len(chunk)
                    if total > self.max_file_bytes:
                        raise SandboxFileError("File exceeds the configured size limit")
                return b"".join(chunks)
            finally:
                os.close(file_fd)
        finally:
            os.close(parent_fd)

    def write_bytes(self, relative_path: str, content: bytes, permissions: AgentPermissions, *,
        approval_id: UUID, owner_id: UUID, agent_id: UUID, store: SQLiteStore) -> None:
        if not isinstance(content, bytes):
            raise TypeError("Sandbox content must be bytes")
        if len(content) > self.max_file_bytes:
            raise SandboxFileError("Content exceeds the configured size limit")
        parts = _validated_parts(relative_path)
        parent_fd, leaf = self._open_parent(parts)
        temporary_name = f".agent-write-{secrets.token_hex(16)}.tmp"
        file_fd: int | None = None
        try:
            digest = file_write_digest(relative_path, content)
            authorize_tool_action(permissions, "file_write", approval_id=approval_id,
                owner_id=owner_id, agent_id=agent_id, payload_digest=digest, store=store)
            try:
                existing = os.stat(leaf, dir_fd=parent_fd, follow_symlinks=False)
            except FileNotFoundError:
                existing = None
            if existing is not None and not stat.S_ISREG(existing.st_mode):
                raise SandboxFileError("Only regular files may be replaced")
            file_fd = os.open(temporary_name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                0o600, dir_fd=parent_fd)
            view = memoryview(content)
            while view:
                written = os.write(file_fd, view)
                view = view[written:]
            os.fsync(file_fd)
            os.close(file_fd)
            file_fd = None
            os.replace(temporary_name, leaf, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
            os.fsync(parent_fd)
        finally:
            if file_fd is not None:
                os.close(file_fd)
            try:
                os.unlink(temporary_name, dir_fd=parent_fd)
            except FileNotFoundError:
                pass
            os.close(parent_fd)


class AgentSandboxManager:
    """Create and open a stable directory for each owner/agent pair.

    base_dir is trusted server configuration. Callers identify a sandbox only
    with authenticated UUIDs; they never provide filesystem paths.
    """

    def __init__(self, base_dir: str | Path, *, max_file_bytes: int = 1_000_000) -> None:
        configured_root = Path(base_dir)
        configured_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        root_info = configured_root.lstat()
        if not stat.S_ISDIR(root_info.st_mode):
            raise ValueError("Sandbox base must be a real directory, not a symlink")
        self.base_dir = configured_root.resolve(strict=True)
        self.max_file_bytes = max_file_bytes

    def _ensure_directory(self, path: Path) -> None:
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            pass
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError("Sandbox directory path contains a symlink or non-directory")
        if info.st_mode & 0o077:
            os.chmod(path, 0o700, follow_symlinks=False)

    def open_agent(self, owner_id: UUID, agent_id: UUID) -> AgentFileSandbox:
        owner_dir = self.base_dir / str(owner_id)
        agent_dir = owner_dir / str(agent_id)
        self._ensure_directory(owner_dir)
        self._ensure_directory(agent_dir)
        return AgentFileSandbox(agent_dir, max_file_bytes=self.max_file_bytes)
