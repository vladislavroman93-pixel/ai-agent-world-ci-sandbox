"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { MessageCircle, Plus, Send, UserRound, Bot, LoaderCircle } from "lucide-react";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000";

type Agent = { id: string; name: string; status: "idle" | "running" | "stopped"; model_name: string | null };
type Conversation = { id: string; agent_id: string; title: string; updated_at: string };
type Message = { id: string; conversation_id: string; role: "user" | "assistant"; content: string; task_id: string | null; created_at: string };
type Task = { id: string; status: "running" | "completed" | "blocked" | "failed" | "cancelled"; output: string };

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const token = window.localStorage.getItem("aaw_access_token");
  const response = await fetch(`${API}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init?.headers || {}),
    },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(body?.detail || `Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export default function AgentChat({ agent }: { agent?: Agent }) {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [conversationId, setConversationId] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const loadMessages = useCallback(async (id: string) => {
    if (!id) { setMessages([]); return; }
    const rows = await api<Message[]>(`/api/v1/conversations/${id}/messages?limit=200`);
    setMessages(rows);
  }, []);

  useEffect(() => {
    let active = true;
    setConversationId("");
    setMessages([]);
    setConversations([]);
    setError("");
    if (!agent) return;
    setLoading(true);
    api<Conversation[]>(`/api/v1/agents/${agent.id}/conversations?limit=50`)
      .then(rows => {
        if (!active) return;
        setConversations(rows);
        if (rows[0]) {
          setConversationId(rows[0].id);
          void loadMessages(rows[0].id).catch(e => {
            if (active) setError(e instanceof Error ? e.message : "Conversation history could not be loaded.");
          });
        }
      })
      .catch(e => { if (active) setError(e instanceof Error ? e.message : "Conversations could not be loaded."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [agent?.id, loadMessages]);

  async function createConversation() {
    if (!agent) return;
    setBusy(true);
    setError("");
    try {
      const row = await api<Conversation>(`/api/v1/agents/${agent.id}/conversations`, {
        method: "POST",
        body: JSON.stringify({ title: "New conversation" }),
      });
      setConversations(current => [row, ...current]);
      setConversationId(row.id);
      setMessages([]);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Conversation could not be created.");
    } finally {
      setBusy(false);
    }
  }

  async function sendMessage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const content = draft.trim();
    if (!conversationId || !content || busy) return;
    setDraft("");
    setBusy(true);
    setError("");
    try {
      const task = await api<Task>(`/api/v1/conversations/${conversationId}/messages`, {
        method: "POST",
        body: JSON.stringify({ content }),
      });
      setMessages(current => [...current, {
        id: `pending-${task.id}`, conversation_id: conversationId, role: "user",
        content, task_id: task.id, created_at: new Date().toISOString(),
      }]);
      let result = task;
      for (let attempt = 0; result.status === "running" && attempt < 240; attempt += 1) {
        await new Promise(resolve => window.setTimeout(resolve, 750));
        result = await api<Task>(`/api/v1/tasks/${task.id}`);
      }
      await loadMessages(conversationId);
      if (result.status === "running") setError("The response is taking longer than expected. Refresh this conversation to check its result.");
      setConversations(current => [...current].sort((a, b) => b.updated_at.localeCompare(a.updated_at)));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Message could not be sent.");
      setDraft(content);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section id="agent-chat" className="glass mt-5 scroll-mt-24 rounded-2xl p-5">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <MessageCircle size={16} className="text-cyan-300"/>
          <div>
            <div className="text-sm font-semibold">Talk to your AI employee</div>
            <div className="mt-1 text-[10px] text-slate-500">Persistent private dialogue · {agent?.name || "Select an employee"}</div>
          </div>
        </div>
        <button type="button" onClick={() => void createConversation()} disabled={!agent || busy || agent.status === "stopped"} className="flex items-center gap-1.5 rounded-lg border border-cyan-300/20 px-3 py-2 text-[10px] text-cyan-200 disabled:opacity-40">
          <Plus size={12}/> New conversation
        </button>
      </div>
      {!agent ? <p className="text-[11px] text-slate-500">Choose an employee above to open a private conversation.</p> : <>
        <div className="mb-3 flex flex-wrap gap-2">
          {conversations.map(item => (
            <button key={item.id} type="button" onClick={() => {
              setConversationId(item.id);
              void loadMessages(item.id).catch(e => setError(e instanceof Error ? e.message : "History could not be loaded."));
            }} className={`max-w-full truncate rounded-lg border px-3 py-2 text-[10px] ${conversationId === item.id ? "border-cyan-300/30 bg-cyan-300/[.08] text-cyan-200" : "border-white/[.07] text-slate-400 hover:bg-white/[.04]"}`}>
              {item.title}
            </button>
          ))}
        </div>
        {!conversationId ? <div className="rounded-xl border border-dashed border-white/10 px-4 py-6 text-center">
          <p className="mb-3 text-[10px] text-slate-500">{loading ? "Loading conversations…" : "No conversations yet. Start a private dialogue with this employee."}</p>
          <button type="button" onClick={() => void createConversation()} disabled={busy || agent.status === "stopped"} className="rounded-lg bg-cyan-300 px-4 py-2 text-[10px] font-bold text-slate-950 disabled:opacity-40">Start conversation</button>
        </div> : <>
          <div className="mb-3 max-h-[360px] min-h-[150px] space-y-3 overflow-y-auto rounded-xl border border-white/[.06] bg-black/15 p-3">
            {messages.length === 0 && <div className="grid min-h-[120px] place-items-center text-center text-[10px] text-slate-500">The conversation is ready. Send a message to begin.</div>}
            {messages.map(item => (
              <div key={item.id} className={`flex gap-2 ${item.role === "user" ? "justify-end" : "justify-start"}`}>
                {item.role === "assistant" && <div className="mt-1 grid h-7 w-7 shrink-0 place-items-center rounded-lg border border-cyan-300/15 bg-cyan-300/[.07] text-cyan-200"><Bot size={14}/></div>}
                <div className={`max-w-[88%] rounded-xl px-3 py-2.5 ${item.role === "user" ? "bg-cyan-300/[.12] text-cyan-50" : "border border-white/[.06] bg-white/[.035] text-slate-200"}`}>
                  <p className="whitespace-pre-wrap break-words text-[11px] leading-relaxed">{item.content}</p>
                  <div className="mt-1 text-right text-[8px] text-slate-500">{new Date(item.created_at).toLocaleTimeString()}</div>
                </div>
                {item.role === "user" && <div className="mt-1 grid h-7 w-7 shrink-0 place-items-center rounded-lg border border-white/10 text-slate-400"><UserRound size={13}/></div>}
              </div>
            ))}
            {busy && <div className="flex items-center gap-2 px-2 text-[10px] text-cyan-200"><LoaderCircle size={13} className="animate-spin"/> {agent.name} is thinking…</div>}
          </div>
          <form onSubmit={sendMessage} className="flex items-end gap-2">
            <textarea value={draft} onChange={event => setDraft(event.target.value)} maxLength={4000} rows={2} placeholder={agent.status === "stopped" ? "Start this employee to send a message" : "Write a message to your AI employee…"} disabled={busy || agent.status === "stopped"} className="min-w-0 flex-1 resize-y rounded-xl border border-white/10 bg-black/20 px-3 py-3 text-[11px] text-slate-200 outline-none focus:border-cyan-300/40 disabled:opacity-40"/>
            <button disabled={busy || !draft.trim() || agent.status === "stopped"} className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-cyan-300 text-slate-950 disabled:opacity-40" aria-label="Send message"><Send size={15}/></button>
          </form>
        </>}
        {agent.status === "stopped" && <p className="mt-2 text-[9px] text-amber-300">Start this employee before continuing the conversation.</p>}
      </>}
      {error && <p role="alert" className="mt-3 rounded-lg border border-rose-300/20 bg-rose-300/[.05] px-3 py-2 text-[10px] text-rose-200">{error}</p>}
    </section>
  );
}
