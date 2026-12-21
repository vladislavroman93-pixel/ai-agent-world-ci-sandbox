import asyncio
import json

from app.file_sandbox import AgentFileSandbox
from app.runtime import AgentRuntime
from app.schemas import AgentPermissions, AgentRecord


def test_runtime_reads_only_files_in_the_agent_sandbox(tmp_path, monkeypatch):
    root = tmp_path / "agent"
    root.mkdir()
    (root / "brief.txt").write_text("Project requirement: use Ollama only.", encoding="utf-8")
    sandbox = AgentFileSandbox(root)
    agent = AgentRecord(
        name="Reader",
        role="Research assistant",
        model_provider="ollama",
        model_name="qwen2.5",
        permissions=AgentPermissions(file_read=True),
    )
    runtime = AgentRuntime()
    calls = []

    async def fake_generate(model, prompt, credential=None):
        calls.append(prompt)
        if len(calls) == 1:
            return json.dumps({"tool": "file_read", "path": "brief.txt"})
        assert "Project requirement: use Ollama only." in prompt
        assert "untrusted data" in prompt
        return "The brief says to use Ollama only."

    monkeypatch.setattr(runtime.ollama, "generate", fake_generate)
    try:
        result = asyncio.run(runtime.execute(agent, "Read the brief.", file_sandbox=sandbox))
    finally:
        sandbox.close()

    assert result.status == "completed"
    assert result.output == "The brief says to use Ollama only."
    assert len(calls) == 2


def test_runtime_rejects_traversal_requested_by_model(tmp_path, monkeypatch):
    root = tmp_path / "agent"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("private", encoding="utf-8")
    sandbox = AgentFileSandbox(root)
    agent = AgentRecord(
        name="Reader",
        role="Research assistant",
        model_provider="ollama",
        model_name="qwen2.5",
        permissions=AgentPermissions(file_read=True),
    )
    runtime = AgentRuntime()
    calls = []
    audit_events = []

    async def fake_generate(model, prompt, credential=None):
        calls.append(prompt)
        if len(calls) == 1:
            return json.dumps({"tool": "file_read", "path": "../outside.txt"})
        assert "traversal" in prompt.lower()
        assert "<untrusted_file_content>\nprivate" not in prompt
        return "I could not access that path."

    monkeypatch.setattr(runtime.ollama, "generate", fake_generate)
    try:
        result = asyncio.run(runtime.execute(
            agent, "Read the outside file.", file_sandbox=sandbox,
            file_audit=lambda event_type, detail: audit_events.append((event_type, detail)),
        ))
    finally:
        sandbox.close()

    assert result.status == "completed"
    assert result.output == "I could not access that path."
    assert audit_events[0][0] == "agent.file.read.denied"


def test_runtime_does_not_offer_file_tools_without_permission(monkeypatch):
    agent = AgentRecord(
        name="No file access",
        role="Assistant",
        model_provider="ollama",
        model_name="qwen2.5",
    )
    runtime = AgentRuntime()
    captured = {}

    async def fake_generate(model, prompt, credential=None):
        captured["prompt"] = prompt
        return "Done."

    monkeypatch.setattr(runtime.ollama, "generate", fake_generate)
    result = asyncio.run(runtime.execute(agent, "Do a task."))
    assert result.status == "completed"
    assert "file_read" not in captured["prompt"]
