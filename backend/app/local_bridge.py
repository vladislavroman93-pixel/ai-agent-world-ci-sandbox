from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from .model_adapters import GenerationOutput, ModelConnectionError, ModelUsage

PAIRING_TTL_SECONDS = 300
DEVICE_ACCESS_TTL_SECONDS = 900
DEVICE_REFRESH_TTL_SECONDS = 60 * 60 * 24 * 30
MAX_FRAME_BYTES = 1_048_576
MAX_PROMPT_BYTES = 64_000
MAX_OUTPUT_CHARS = 32_000
SUPPORTED_RUNTIMES = {"ollama", "lm-studio"}


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _now() -> int:
    return int(time.time())


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PairDeviceInput(BaseModel):
    pairing_code: str = Field(min_length=20, max_length=128)
    name: str = Field(default="My local device", min_length=1, max_length=80)
    runtime_kinds: list[Literal["ollama", "lm-studio"]] = Field(default_factory=lambda: ["ollama"], min_length=1, max_length=2)


class RefreshDeviceInput(BaseModel):
    device_id: UUID
    refresh_token: str = Field(min_length=32, max_length=256)


class LocalGenerateInput(BaseModel):
    model: str = Field(min_length=1, max_length=512)
    prompt: str = Field(min_length=1, max_length=MAX_PROMPT_BYTES)
    max_tokens: int = Field(default=1024, ge=1, le=8192)
    runtime_kind: Literal["ollama", "lm-studio"] | None = None


class LocalBridgeHub:
    """In-memory WebSocket session registry and request/response correlator."""

    def __init__(self) -> None:
        self.sessions: dict[str, WebSocket] = {}
        self.pending: dict[str, tuple[str, asyncio.Future[dict[str, Any]]]] = {}
        self._lock = asyncio.Lock()

    async def attach(self, device_id: str, websocket: WebSocket) -> None:
        async with self._lock:
            previous = self.sessions.get(device_id)
            self.sessions[device_id] = websocket
        if previous is not None and previous is not websocket:
            try:
                await previous.close(code=4001, reason="Replaced by a newer device session")
            except Exception:
                pass

    async def detach(self, device_id: str, websocket: WebSocket) -> None:
        async with self._lock:
            if self.sessions.get(device_id) is websocket:
                self.sessions.pop(device_id, None)
            for request_id, (pending_device, future) in list(self.pending.items()):
                if pending_device == device_id and not future.done():
                    future.set_exception(ConnectionError("Local device disconnected"))
                    self.pending.pop(request_id, None)

    async def request(self, device_id: str, message_type: str, payload: dict[str, Any], timeout: float = 45) -> dict[str, Any]:
        websocket = self.sessions.get(device_id)
        if websocket is None:
            raise HTTPException(status_code=409, detail="Local device is offline")
        request_id = str(uuid4())
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        async with self._lock:
            self.pending[request_id] = (device_id, future)
        try:
            await websocket.send_json({
                "version": 1,
                "type": message_type,
                "request_id": request_id,
                "payload": payload,
            })
            return await asyncio.wait_for(future, timeout=timeout)
        except asyncio.TimeoutError as exc:
            raise HTTPException(status_code=504, detail="Local model request timed out") from exc
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Local device connection was interrupted") from exc
        finally:
            async with self._lock:
                self.pending.pop(request_id, None)

    async def resolve(self, device_id: str, message: dict[str, Any]) -> None:
        request_id = message.get("request_id")
        if not isinstance(request_id, str):
            raise ValueError("Missing request identifier")
        async with self._lock:
            pending = self.pending.get(request_id)
            if pending is None or pending[0] != device_id:
                return
            future = pending[1]
            if not future.done():
                future.set_result(message)


class LocalDeviceRegistry:
    def __init__(self, store: Any) -> None:
        self.store = store
        with self.store._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS local_device_pairings (
                    code_hash TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    consumed_at INTEGER
                );
                CREATE TABLE IF NOT EXISTS local_devices (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    runtime_kinds TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    last_seen_at TEXT,
                    revoked_at TEXT,
                    access_token_hash TEXT NOT NULL,
                    access_expires_at INTEGER NOT NULL,
                    refresh_token_hash TEXT NOT NULL,
                    refresh_expires_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_local_devices_owner ON local_devices(owner_id);
                """
            )

    def create_pairing(self, owner_id: str) -> tuple[str, int]:
        code = secrets.token_urlsafe(32)
        now = _now()
        with self.store._connect() as db:
            db.execute("DELETE FROM local_device_pairings WHERE expires_at < ? OR consumed_at IS NOT NULL", (now,))
            db.execute(
                "INSERT INTO local_device_pairings(code_hash, owner_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (_digest(code), owner_id, now, now + PAIRING_TTL_SECONDS),
            )
        return code, PAIRING_TTL_SECONDS

    def redeem_pairing(self, data: PairDeviceInput) -> dict[str, Any]:
        now = _now()
        device_id = str(uuid4())
        access_token = secrets.token_urlsafe(40)
        refresh_token = secrets.token_urlsafe(48)
        with self.store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            pairing = db.execute(
                "SELECT owner_id, expires_at, consumed_at FROM local_device_pairings WHERE code_hash = ?",
                (_digest(data.pairing_code),),
            ).fetchone()
            if pairing is None or pairing["consumed_at"] is not None or int(pairing["expires_at"]) < now:
                raise HTTPException(status_code=400, detail="Pairing code is invalid, expired, or already used")
            db.execute(
                """INSERT INTO local_devices
                (id, owner_id, name, runtime_kinds, created_at, access_token_hash, access_expires_at,
                 refresh_token_hash, refresh_expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    device_id, pairing["owner_id"], data.name.strip(),
                    json.dumps(data.runtime_kinds), _utc_now(), _digest(access_token),
                    now + DEVICE_ACCESS_TTL_SECONDS, _digest(refresh_token),
                    now + DEVICE_REFRESH_TTL_SECONDS,
                ),
            )
            db.execute(
                "UPDATE local_device_pairings SET consumed_at = ? WHERE code_hash = ? AND consumed_at IS NULL",
                (now, _digest(data.pairing_code)),
            )
        return {
            "device_id": device_id,
            "access_token": access_token,
            "refresh_token": refresh_token,
            "access_expires_in": DEVICE_ACCESS_TTL_SECONDS,
            "refresh_expires_in": DEVICE_REFRESH_TTL_SECONDS,
        }

    def authenticate_device(self, access_token: str) -> dict[str, Any] | None:
        now = _now()
        with self.store._connect() as db:
            row = db.execute(
                """SELECT id, owner_id, name, runtime_kinds, revoked_at, access_expires_at
                FROM local_devices WHERE access_token_hash = ?""",
                (_digest(access_token),),
            ).fetchone()
            if row is None or row["revoked_at"] is not None or int(row["access_expires_at"]) < now:
                return None
            db.execute("UPDATE local_devices SET last_seen_at = ? WHERE id = ?", (_utc_now(), row["id"]))
            return dict(row)

    def refresh(self, data: RefreshDeviceInput) -> dict[str, Any]:
        now = _now()
        new_access = secrets.token_urlsafe(40)
        new_refresh = secrets.token_urlsafe(48)
        with self.store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT refresh_token_hash, refresh_expires_at, revoked_at FROM local_devices WHERE id = ?",
                (str(data.device_id),),
            ).fetchone()
            if row is None or row["revoked_at"] is not None or int(row["refresh_expires_at"]) < now:
                raise HTTPException(status_code=401, detail="Device refresh credential is invalid or expired")
            if not secrets.compare_digest(str(row["refresh_token_hash"]), _digest(data.refresh_token)):
                raise HTTPException(status_code=401, detail="Device refresh credential is invalid or expired")
            db.execute(
                """UPDATE local_devices SET access_token_hash = ?, access_expires_at = ?,
                refresh_token_hash = ?, refresh_expires_at = ?, last_seen_at = ? WHERE id = ?""",
                (
                    _digest(new_access), now + DEVICE_ACCESS_TTL_SECONDS,
                    _digest(new_refresh), now + DEVICE_REFRESH_TTL_SECONDS, _utc_now(),
                    str(data.device_id),
                ),
            )
        return {
            "device_id": str(data.device_id),
            "access_token": new_access,
            "refresh_token": new_refresh,
            "access_expires_in": DEVICE_ACCESS_TTL_SECONDS,
            "refresh_expires_in": DEVICE_REFRESH_TTL_SECONDS,
        }

    def list_for_owner(self, owner_id: str) -> list[dict[str, Any]]:
        with self.store._connect() as db:
            rows = db.execute(
                """SELECT id, name, runtime_kinds, created_at, last_seen_at, revoked_at
                FROM local_devices WHERE owner_id = ? ORDER BY created_at DESC""",
                (owner_id,),
            ).fetchall()
        return [
            {
                "id": row["id"], "name": row["name"],
                "runtime_kinds": json.loads(row["runtime_kinds"]),
                "created_at": row["created_at"], "last_seen_at": row["last_seen_at"],
                "revoked": row["revoked_at"] is not None,
                "connected": row["id"] in bridge_hub.sessions,
            }
            for row in rows
        ]

    def revoke(self, owner_id: str, device_id: UUID) -> bool:
        with self.store._connect() as db:
            cursor = db.execute(
                """UPDATE local_devices SET revoked_at = ?, access_token_hash = '',
                refresh_token_hash = '' WHERE id = ? AND owner_id = ? AND revoked_at IS NULL""",
                (_utc_now(), str(device_id), owner_id),
            )
        return cursor.rowcount == 1

    def owns_active_device(self, owner_id: str, device_id: UUID, runtime_kind: str | None = None) -> bool:
        with self.store._connect() as db:
            row = db.execute(
                "SELECT runtime_kinds FROM local_devices WHERE id = ? AND owner_id = ? AND revoked_at IS NULL",
                (str(device_id), owner_id),
            ).fetchone()
        if row is None:
            return False
        if runtime_kind is None:
            return True
        try:
            return runtime_kind in json.loads(row["runtime_kinds"])
        except (TypeError, ValueError):
            return False


bridge_hub = LocalBridgeHub()
local_device_registry: LocalDeviceRegistry | None = None


class LocalRuntimeAdapter:
    """AgentRuntime adapter that routes requests to one explicitly paired local device."""

    max_output_chars = MAX_OUTPUT_CHARS

    def __init__(self, owner_id: UUID, device_id: UUID, runtime_kind: str) -> None:
        if runtime_kind not in SUPPORTED_RUNTIMES:
            raise ModelConnectionError("Unsupported local model runtime.")
        self.owner_id = str(owner_id)
        self.device_id = str(device_id)
        self.runtime_kind = runtime_kind
        self.provider_id = "local-" + runtime_kind

    def _ensure_device(self) -> None:
        if local_device_registry is None or not local_device_registry.owns_active_device(
            self.owner_id, UUID(self.device_id), self.runtime_kind
        ):
            raise ModelConnectionError("The paired local device is unavailable or does not support this runtime.")

    async def list_models(self, credential: str | None = None) -> list[dict[str, Any]]:
        self._ensure_device()
        try:
            response = await bridge_hub.request(self.device_id, "models.list", {"runtime_kind": self.runtime_kind})
        except HTTPException as exc:
            raise ModelConnectionError(str(exc.detail)) from exc
        payload = response.get("payload")
        models = payload.get("models") if isinstance(payload, dict) else None
        if not isinstance(models, list):
            raise ModelConnectionError("The local runtime returned an invalid model catalog.")
        normalized = []
        for item in models[:500]:
            if not isinstance(item, dict):
                continue
            name = item.get("name") or item.get("id")
            if not isinstance(name, str) or not name.strip():
                continue
            normalized.append({
                "name": name[:512],
                "size": item.get("size"),
                "parameter_size": item.get("parameter_size"),
                "quantization": item.get("quantization"),
                "family": item.get("family"),
                "context_length": item.get("context_length"),
            })
        return normalized

    async def generate(self, model: str, prompt: str, credential: str | None = None) -> str:
        self._ensure_device()
        if not isinstance(model, str) or not model or len(model) > 512:
            raise ModelConnectionError("A valid local model must be selected.")
        if not isinstance(prompt, str) or not prompt or len(prompt.encode("utf-8")) > MAX_PROMPT_BYTES:
            raise ModelConnectionError("The local model prompt is empty or too large.")
        try:
            response = await bridge_hub.request(
                self.device_id,
                "model.generate",
                {"model": model, "prompt": prompt, "max_tokens": 2048, "runtime_kind": self.runtime_kind},
                timeout=180,
            )
        except HTTPException as exc:
            raise ModelConnectionError(str(exc.detail)) from exc
        payload = response.get("payload")
        if response.get("type") == "request.error" or not isinstance(payload, dict):
            raise ModelConnectionError("The paired local runtime could not complete generation.")
        output = payload.get("output")
        if not isinstance(output, str):
            raise ModelConnectionError("The paired local runtime returned an invalid response.")
        prompt_tokens = payload.get("prompt_tokens")
        completion_tokens = payload.get("completion_tokens")
        usage = ModelUsage(
            prompt_tokens=prompt_tokens if isinstance(prompt_tokens, int) and prompt_tokens >= 0 else None,
            completion_tokens=completion_tokens if isinstance(completion_tokens, int) and completion_tokens >= 0 else None,
        )
        return GenerationOutput(output[:MAX_OUTPUT_CHARS], usage)


def build_local_bridge_router(store: Any, get_current_user: Any) -> APIRouter:
    global local_device_registry
    registry = LocalDeviceRegistry(store)
    local_device_registry = registry
    router = APIRouter()

    @router.post("/api/local-devices/pairing", status_code=201)
    def create_pairing(user: dict[str, str] = Depends(get_current_user)) -> dict[str, Any]:
        code, expires = registry.create_pairing(user["id"])
        return {"pairing_code": code, "expires_in": expires}

    @router.post("/api/local-devices/pair", status_code=201)
    def pair_device(data: PairDeviceInput) -> dict[str, Any]:
        return registry.redeem_pairing(data)

    @router.post("/api/local-devices/refresh")
    def refresh_device(data: RefreshDeviceInput) -> dict[str, Any]:
        return registry.refresh(data)

    @router.get("/api/local-devices")
    def list_devices(user: dict[str, str] = Depends(get_current_user)) -> list[dict[str, Any]]:
        return registry.list_for_owner(user["id"])

    @router.delete("/api/local-devices/{device_id}", status_code=204, response_class=Response)
    async def revoke_device(device_id: UUID, user: dict[str, str] = Depends(get_current_user)) -> Response:
        if not registry.revoke(user["id"], device_id):
            raise HTTPException(status_code=404, detail="Local device not found")
        websocket = bridge_hub.sessions.get(str(device_id))
        if websocket is not None:
            await websocket.close(code=4003, reason="Device revoked")
        return Response(status_code=204)

    @router.get("/api/local-devices/{device_id}/models")
    async def list_local_models(
        device_id: UUID,
        runtime_kind: Literal["ollama", "lm-studio"] | None = None,
        user: dict[str, str] = Depends(get_current_user),
    ) -> dict[str, Any]:
        device = next((item for item in registry.list_for_owner(user["id"]) if item["id"] == str(device_id)), None)
        if device is None or device["revoked"]:
            raise HTTPException(status_code=404, detail="Local device not found")
        selected_runtime = runtime_kind or device["runtime_kinds"][0]
        if selected_runtime not in device["runtime_kinds"]:
            raise HTTPException(status_code=404, detail="Local device does not support this runtime")
        response = await bridge_hub.request(
            str(device_id), "models.list", {"runtime_kind": selected_runtime}
        )
        payload = response.get("payload")
        if not isinstance(payload, dict) or not isinstance(payload.get("models"), list):
            raise HTTPException(status_code=502, detail="Local runtime returned an invalid model list")
        return {"models": payload["models"][:500]}

    @router.post("/api/local-devices/{device_id}/generate")
    async def generate_local(device_id: UUID, data: LocalGenerateInput, user: dict[str, str] = Depends(get_current_user)) -> dict[str, Any]:
        device = next((item for item in registry.list_for_owner(user["id"]) if item["id"] == str(device_id)), None)
        if device is None or device["revoked"]:
            raise HTTPException(status_code=404, detail="Local device not found")
        selected_runtime = data.runtime_kind or device["runtime_kinds"][0]
        if selected_runtime not in device["runtime_kinds"]:
            raise HTTPException(status_code=404, detail="Local device does not support this runtime")
        response = await bridge_hub.request(
            str(device_id), "model.generate",
            {"model": data.model, "prompt": data.prompt, "max_tokens": data.max_tokens, "runtime_kind": selected_runtime},
            timeout=180,
        )
        payload = response.get("payload")
        if not isinstance(payload, dict) or not isinstance(payload.get("output"), str):
            raise HTTPException(status_code=502, detail="Local runtime returned an invalid generation response")
        return {
            "output": payload["output"][:MAX_OUTPUT_CHARS],
            "prompt_tokens": payload.get("prompt_tokens"),
            "completion_tokens": payload.get("completion_tokens"),
        }

    @router.websocket("/api/local-bridge/ws")
    async def local_bridge_socket(websocket: WebSocket) -> None:
        authorization = websocket.headers.get("authorization", "")
        scheme, _, token = authorization.partition(" ")
        device = registry.authenticate_device(token) if scheme.lower() == "bearer" and token else None
        if device is None:
            await websocket.close(code=4401, reason="Device authentication required")
            return
        device_id = str(device["id"])
        await websocket.accept()
        await bridge_hub.attach(device_id, websocket)
        try:
            while True:
                if _now() >= int(device["access_expires_at"]):
                    await websocket.close(code=4401, reason="Device access token expired")
                    break
                raw = await websocket.receive_text()
                if len(raw.encode("utf-8")) > MAX_FRAME_BYTES:
                    await websocket.close(code=4400, reason="Frame too large")
                    break
                try:
                    message = json.loads(raw)
                except json.JSONDecodeError:
                    await websocket.close(code=4400, reason="Invalid JSON")
                    break
                if not isinstance(message, dict) or message.get("version") != 1:
                    await websocket.close(code=4400, reason="Unsupported protocol envelope")
                    break
                message_type = message.get("type")
                if message_type in {"session.ready", "heartbeat"}:
                    continue
                if message_type not in {"models.result", "generation.result", "request.error"}:
                    await websocket.close(code=4400, reason="Unsupported message type")
                    break
                await bridge_hub.resolve(device_id, message)
        except WebSocketDisconnect:
            pass
        finally:
            await bridge_hub.detach(device_id, websocket)

    return router
