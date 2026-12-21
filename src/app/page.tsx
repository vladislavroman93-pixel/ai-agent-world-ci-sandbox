"use client";

import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import dynamic from "next/dynamic";
import {
  Activity, ArrowUpRight, Bot, Boxes, BrainCircuit, Building2, ChevronDown, CircleHelp,
  Compass, Cpu, FlaskConical, Gauge, Globe2, Layers3, Menu, Plus, RefreshCw,
  Search, Settings2, ShieldCheck, Sparkles, Terminal, Trash2, Users, X, Zap, LogOut, LockKeyhole,
  FileText, FileCheck2, Eye
} from "lucide-react";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000";
import AgentChat from "../components/agent-chat";

const AgentCity = dynamic(() => import("../components/agent-city"), { ssr: false, loading: () => <div className="grid min-h-[570px] place-items-center bg-[#07111d] text-xs text-cyan-200">Preparing the 3D city…</div> });
const nav = [
  { name: "World", icon: Globe2 }, { name: "Agents", icon: Bot },
  { name: "Training", icon: BrainCircuit }, { name: "Simulations", icon: FlaskConical },
  { name: "Teams", icon: Users }, { name: "Company", icon: Building2 }, { name: "Knowledge", icon: Layers3 },
  { name: "Analytics", icon: Gauge }
];

type AgentPermissions = {
  browser_access: boolean; file_read: boolean; file_write: boolean;
  external_api: boolean; scheduled_automation: boolean; require_confirmation: true;
};
type Agent = {
  id: string; name: string; role: string; model_provider: string;
  model_name: string | null; provider_connection_id?: string | null; status: "idle" | "running" | "stopped";
  permissions: AgentPermissions;
};
const DEFAULT_PERMISSIONS: AgentPermissions = {
  browser_access: false, file_read: false, file_write: false,
  external_api: false, scheduled_automation: false, require_confirmation: true,
};
type Model = { name: string; size?: string; size_bytes?: number; parameter_size?: string; quantization?: string; family?: string; owned_by?: string; context_length?: number };
type ModelProvider = { provider_id: string; display_name: string; connection_type: string; supports_model_discovery: boolean; requires_user_credentials: boolean };
type ProviderConnection = { id: string; name: string; provider_id: string; endpoint_url: string; local_device_id?: string | null; configured: boolean; masked_suffix: string | null; created_at: string; updated_at: string };
type ProviderDetection = { provider_id: string | null; display_name: string; protocol: string; confidence: string; needs_endpoint: boolean; suggested_endpoint: string | null; message: string };
type LocalDevice = { id: string; name: string; runtime_kinds: string[]; created_at: string; last_seen_at: string | null; revoked: boolean; connected: boolean };
type TaskResult = { id: string; agent_id: string; instruction: string; status: "queued" | "running" | "completed" | "blocked" | "failed" | "cancelled"; output: string; created_at: string };
type ModelState = { connected: boolean; models: Model[]; message?: string };
type MemoryItem = { id: string; agent_id: string; content: string; kind: "note" | "experience" | "fact"; created_at: string };
type ActivityEvent = { id: string; agent_id: string | null; project_id?: string | null; stage_id?: string | null; role_id?: string | null; sequence?: number | null; event_type: string; title: string; detail: string; created_at: string };
type ToolApproval = {
  id: string; agent_id: string; owner_id: string; action: "file_write";
  summary: string; target: string; payload_preview: string;
  payload_digest: string; status: "pending" | "approved" | "consumed" | "expired" | "revoked";
  created_at: string; expires_at: string;
};
type CollaborationResult = { id: string; instruction: string; status: "completed" | "blocked" | "failed"; runs: TaskResult[]; output: string; created_at: string };
type CompanyRole = { role_id: string; title: string; mission: string; responsibilities: string[]; expected_outputs: string[]; escalation_rules: string[]; agent_id: string | null; agent_name: string | null; agent_status: string | null };
type CompanyTaskResult = { id: string; instruction: string; status: "completed" | "blocked" | "failed"; collaboration: CollaborationResult | null; review: TaskResult | null; review_note: string; decision: "pending" | "accepted" | "revision_requested" | "rejected"; owner_note: string; created_at: string; updated_at: string };
type CompanyQueueStage = { id: string; sequence: number; role_id: string; agent_id: string; objective: string; status: "queued" | "running" | "completed" | "blocked" | "failed" | "cancelled"; output: string; error_summary: string };
type CompanyQueueProject = { id: string; instruction: string; status: "queued" | "planning" | "awaiting_approval" | "running" | "review" | "revision_requested" | "completed" | "accepted" | "blocked" | "failed" | "cancelled" | "rejected"; decision: "pending" | "accepted" | "rejected" | "revision_requested"; owner_note: string; attempt: number; revision_count: number; created_at: string; updated_at: string; stages: CompanyQueueStage[] };
type CompanyQueueResponse = { project: Omit<CompanyQueueProject, "stages">; stages: CompanyQueueStage[] };
type CompanyQueueWorkerStatus = { enabled: boolean; running: boolean };
type AuthResponse = { access_token: string | null; token_type: "bearer"; verification_required?: boolean; user: { id: string; email: string; created_at: string; email_verified: boolean } };
type UsageBucket = { tasks: number; prompt_tokens: number; completion_tokens: number; total_tokens: number };
type UsageHistoryItem = { task_id: string; agent_id: string; instruction: string; status: string; provider: string; model: string; prompt_tokens: number; completion_tokens: number; total_tokens: number; created_at: string };
type UsageStats = { usage_date_utc: string; run_units_used: number; run_units_limit: number; run_units_remaining: number; active_tasks: number; active_task_limit: number; model_usage?: { reported_tasks: number; prompt_tokens: number; completion_tokens: number; total_tokens: number; by_provider: Record<string, UsageBucket>; by_model: Record<string, UsageBucket>; recent_usage?: UsageHistoryItem[] }; cost_estimate_usd?: number | null; cost_estimate_status?: string };
type UsageDailyPoint = { date: string; tasks: number; reported_tasks: number; prompt_tokens: number; completion_tokens: number; total_tokens: number; by_model: Record<string, UsageBucket>; cost_estimate_usd: number | null; cost_estimate_status: string };
type AgentUsageAnalytics = { agent_id: string; agent_name: string; tasks: number; completed_tasks: number; failed_tasks: number; blocked_tasks: number; cancelled_tasks: number; reported_tasks: number; prompt_tokens: number; completion_tokens: number; total_tokens: number; by_model: Record<string, UsageBucket>; cost_estimate_usd: number | null; cost_estimate_status: string; success_rate: number | null };
type UsageAnalytics = { days: number; from: string; to: string; daily: UsageDailyPoint[]; agents: AgentUsageAnalytics[] };

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = typeof window !== "undefined" ? window.localStorage.getItem("aaw_access_token") : null;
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
    throw new Error(body?.detail || body?.message || `Request failed (${response.status})`);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

function companyQueueResult(project: CompanyQueueProject): CompanyTaskResult | null {
  const summaryStage = [...project.stages].reverse().find(
    item => item.role_id === "company_summary" && Boolean(item.output)
  );
  const legacyStage = [...project.stages].reverse().find(item => Boolean(item.output));
  const stage = summaryStage ?? legacyStage;
  if (!stage?.output) return null;
  try {
    const result = JSON.parse(stage.output) as Partial<CompanyTaskResult>;
    return result.collaboration !== undefined ? result as CompanyTaskResult : null;
  } catch {
    return null;
  }
}

function companyQueueStageLabel(roleId: string): string {
  const labels: Record<string, string> = {
    coordinator_plan: "Coordinator · planning",
    research: "Research specialist",
    analyst: "Analyst",
    builder: "Builder",
    coordinator_synthesis: "Coordinator · synthesis",
    reviewer: "Independent reviewer",
    company_summary: "Final project record",
    coordinator: "Coordinator",
  };
  return labels[roleId] ?? roleId;
}

function companyQueueStageOutput(stage: CompanyQueueStage): string {
  if (!stage.output) return "";
  try {
    const result = JSON.parse(stage.output) as { output?: unknown };
    return typeof result.output === "string" ? result.output : stage.output;
  } catch {
    return stage.output;
  }
}

function companyQueueProjectResultIds(project: CompanyQueueProject): string[] {
  return project.stages.flatMap(stage => {
    if (!stage.output) return [];
    try {
      const result = JSON.parse(stage.output) as { id?: string };
      return result.id ? [result.id] : [];
    } catch {
      return [];
    }
  });
}

export default function Home() {
  const [authReady, setAuthReady] = useState(false);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [authMode, setAuthMode] = useState<"login" | "register" | "reset" | "reset_confirm">("login");
  const [resetToken, setResetToken] = useState("");
  const [needsVerification, setNeedsVerification] = useState(false);
  const [authEmail, setAuthEmail] = useState("");
  const [authPassword, setAuthPassword] = useState("");
  const [authBusy, setAuthBusy] = useState(false);
  const [active, setActive] = useState("World");
  const [simple, setSimple] = useState(true);
  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState("");
  const [role, setRole] = useState("General assistant");
  const [selectedModel, setSelectedModel] = useState("");
  const [selectedProvider, setSelectedProvider] = useState("ollama");
  const [providers, setProviders] = useState<ModelProvider[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [usageStats, setUsageStats] = useState<UsageStats | null>(null);
  const [usageAnalytics, setUsageAnalytics] = useState<UsageAnalytics | null>(null);
  const [analyticsDays, setAnalyticsDays] = useState(30);
  const [modelState, setModelState] = useState<ModelState>({ connected: false, models: [] });
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [taskTarget, setTaskTarget] = useState("");
  const [taskPrompt, setTaskPrompt] = useState("");
  const [taskBusy, setTaskBusy] = useState(false);
  const [taskResult, setTaskResult] = useState<TaskResult | null>(null);
  const [taskHistory, setTaskHistory] = useState<TaskResult[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [agentMemories, setAgentMemories] = useState<MemoryItem[]>([]);
  const [memoryDraft, setMemoryDraft] = useState("");
  const [memoryKind, setMemoryKind] = useState<MemoryItem["kind"]>("note");
  const [memoryBusy, setMemoryBusy] = useState(false);
  const [memoryLoading, setMemoryLoading] = useState(false);
  const [modelBusy, setModelBusy] = useState("");
  const [collabTeam, setCollabTeam] = useState<string[]>([]);
  const [collabPrompt, setCollabPrompt] = useState("");
  const [collabBusy, setCollabBusy] = useState(false);
  const [collabResult, setCollabResult] = useState<CollaborationResult | null>(null);
  const [activityEvents, setActivityEvents] = useState<ActivityEvent[]>([]);
  const [activityLoading, setActivityLoading] = useState(false);
  const [permissionDraft, setPermissionDraft] = useState<AgentPermissions>(DEFAULT_PERMISSIONS);
  const [permissionBusy, setPermissionBusy] = useState(false);
  const [filePath, setFilePath] = useState("");
  const [fileContent, setFileContent] = useState("");
  const [fileBusy, setFileBusy] = useState(false);
  const [pendingFileApproval, setPendingFileApproval] = useState<ToolApproval | null>(null);
  const [fileApprovalBusy, setFileApprovalBusy] = useState(false);
  const [credentialDraft, setCredentialDraft] = useState("");
  const [credentialStatus, setCredentialStatus] = useState<{ configured: boolean; masked_suffix: string | null; updated_at: string | null } | null>(null);
  const [credentialBusy, setCredentialBusy] = useState(false);
  const [credentialLoading, setCredentialLoading] = useState(false);
  const [providerConnections, setProviderConnections] = useState<ProviderConnection[]>([]);
  const [connectionName, setConnectionName] = useState("");
  const [connectionProvider, setConnectionProvider] = useState("openai-compatible");
  const [connectionEndpoint, setConnectionEndpoint] = useState("");
  const [connectionApiKey, setConnectionApiKey] = useState("");
  const [connectionAuthMode, setConnectionAuthMode] = useState<"bearer" | "api-key-header" | "custom-header">("bearer");
  const [connectionAuthHeaderName, setConnectionAuthHeaderName] = useState("X-API-Key");
  const [providerDetection, setProviderDetection] = useState<ProviderDetection | null>(null);
  const [providerDetectionBusy, setProviderDetectionBusy] = useState(false);
  const [selectedConnectionId, setSelectedConnectionId] = useState("");
  const [connectionBusy, setConnectionBusy] = useState(false);
  const [connectionSetupOpen, setConnectionSetupOpen] = useState(false);
  const [localDevices, setLocalDevices] = useState<LocalDevice[]>([]);
  const [localPairingCode, setLocalPairingCode] = useState("");
  const [localPairingRuntime, setLocalPairingRuntime] = useState("ollama");
  const [selectedLocalDeviceId, setSelectedLocalDeviceId] = useState("");
  const [localDeviceBusy, setLocalDeviceBusy] = useState(false);
  const [companyAccess, setCompanyAccess] = useState(false);
  const [companyRoles, setCompanyRoles] = useState<CompanyRole[]>([]);
  const [companyBusy, setCompanyBusy] = useState("");
  const [companyTaskDraft, setCompanyTaskDraft] = useState("");
  const companyTaskIdempotencyKey = useRef<string | null>(null);
  const [companyTaskBusy, setCompanyTaskBusy] = useState(false);
  const [companyProjects, setCompanyProjects] = useState<CompanyTaskResult[]>([]);
  const [companyQueueProjects, setCompanyQueueProjects] = useState<CompanyQueueProject[]>([]);
  const [companyQueueWorkerStatus, setCompanyQueueWorkerStatus] = useState<CompanyQueueWorkerStatus | null>(null);
  const [companyDecisionBusy, setCompanyDecisionBusy] = useState("");
  const [companyDecisionNotes, setCompanyDecisionNotes] = useState<Record<string, string>>({});

  const refresh = useCallback(async () => {
    setError("");
    setActivityLoading(true);
    try {
      const [agentRows, providerRows, events, usage, analytics, connectionRows, localDeviceRows] = await Promise.all([
        request<Agent[]>("/api/v1/agents"),
        request<ModelProvider[]>("/api/v1/model-providers"),
        request<ActivityEvent[]>("/api/v1/activity?limit=100"),
        request<UsageStats>("/api/v1/usage"),
        request<UsageAnalytics>("/api/v1/usage/analytics?days=" + analyticsDays),
        request<ProviderConnection[]>("/api/v1/provider-connections"),
        request<LocalDevice[]>("/api/local-devices"),
      ]);
      const activeConnection = connectionRows.find(connection => connection.id === selectedConnectionId);
      const activeProvider = activeConnection?.provider_id
        || providerRows.find(provider => provider.provider_id === selectedProvider)?.provider_id
        || providerRows[0]?.provider_id || "ollama";
      const models = selectedConnectionId
        ? await request<ModelState>(`/api/v1/provider-connections/${selectedConnectionId}/models`)
        : await request<ModelState>(`/api/v1/model-providers/${activeProvider}/models`);
      setProviders(providerRows);
      setProviderConnections(connectionRows);
      setLocalDevices(localDeviceRows);
      setSelectedLocalDeviceId(current => localDeviceRows.some(device => device.id === current && !device.revoked) ? current : localDeviceRows.find(device => !device.revoked)?.id || "");
      setSelectedProvider(current => activeConnection
        ? activeConnection.provider_id
        : providerRows.some(provider => provider.provider_id === current) ? current : activeProvider);
      setAgents(agentRows);
      setActivityEvents(events);
      setUsageStats(usage);
      setUsageAnalytics(analytics);
      setTaskTarget(current => current || agentRows[0]?.id || "");
      setCollabTeam(current => {
        const valid = current.filter(id => agentRows.some(agent => agent.id === id));
        return valid.length >= 2 ? valid : agentRows.slice(0, 2).map(agent => agent.id);
      });
      setModelState(models);
      setSelectedModel(current => current || models.models[0]?.name || "");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not reach the AI Agent World API.");
      setModelState({ connected: false, models: [] });
    } finally {
      setLoading(false);
      setActivityLoading(false);
    }
  }, [selectedProvider, selectedConnectionId, analyticsDays]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const verifyToken = params.get("verify");
    const passwordToken = params.get("reset");
    const storedToken = window.localStorage.getItem("aaw_access_token");
    if (verifyToken) {
      void request<{ email_verified: boolean }>("/api/v1/auth/verify-email", {
        method: "POST",
        body: JSON.stringify({ token: verifyToken }),
      }).then(() => {
        setAuthMode("login");
        setNotice("Email verified. You can now sign in.");
      }).catch(error => {
        setError(error instanceof Error ? error.message : "Email verification failed.");
      });
      params.delete("verify");
    }
    if (passwordToken) {
      setResetToken(passwordToken);
      setAuthMode("reset_confirm");
      params.delete("reset");
    }
    const query = params.toString();
    window.history.replaceState({}, "", window.location.pathname + (query ? "?" + query : ""));
    setIsAuthenticated(Boolean(storedToken) && !verifyToken && !passwordToken);
    setAuthReady(true);
  }, []);

  useEffect(() => {
    if (isAuthenticated) void refresh();
  }, [isAuthenticated, refresh]);

  useEffect(() => {
    if (!isAuthenticated) { setCompanyAccess(false); setCompanyRoles([]); setCompanyProjects([]); setCompanyQueueProjects([]); setCompanyQueueWorkerStatus(null); return; }
    let current = true;
    request<CompanyRole[]>("/api/v1/company/roles")
      .then(async rows => {
        const [projects, queued, workerStatus] = await Promise.all([
          request<CompanyTaskResult[]>("/api/v1/company/tasks"),
          request<CompanyQueueProject[]>("/api/v1/company/projects?limit=20"),
          request<CompanyQueueWorkerStatus>("/api/v1/company/queue/status"),
        ]);
        if (current) {
          setCompanyRoles(rows);
          const queueResultIds = new Set(queued.flatMap(item => companyQueueProjectResultIds(item)));
          setCompanyProjects(projects.filter(item => !queueResultIds.has(item.id)));
          setCompanyQueueProjects(queued);
          setCompanyQueueWorkerStatus(workerStatus);
          setCompanyAccess(true);
        }
      })
      .catch(() => {
        if (current) {
          setCompanyRoles([]);
          setCompanyProjects([]);
          setCompanyQueueProjects([]);
          setCompanyQueueWorkerStatus(null);
          setCompanyAccess(false);
        }
      });
    return () => { current = false; };
  }, [isAuthenticated, agents]);

  useEffect(() => {
    if (!isAuthenticated || !companyAccess) return;
    let current = true;
    const pollCompanyQueue = async () => {
      try {
        const [queued, saved, workerStatus] = await Promise.all([
          request<CompanyQueueProject[]>("/api/v1/company/projects?limit=20"),
          request<CompanyTaskResult[]>("/api/v1/company/tasks"),
          request<CompanyQueueWorkerStatus>("/api/v1/company/queue/status"),
        ]);
        if (current) {
          const queueResultIds = new Set(queued.map(item => companyQueueResult(item)?.id).filter((id): id is string => Boolean(id)));
          setCompanyQueueProjects(queued);
          setCompanyProjects(saved.filter(item => !queueResultIds.has(item.id)));
          setCompanyQueueWorkerStatus(workerStatus);
        }
      } catch {
        // Keep the last known company queue state visible during temporary API failures.
      }
    };
    void pollCompanyQueue();
    const interval = window.setInterval(() => { void pollCompanyQueue(); }, 15000);
    return () => {
      current = false;
      window.clearInterval(interval);
    };
  }, [isAuthenticated, companyAccess]);

  useEffect(() => {
    if (!isAuthenticated) return;
    let active = true;
    let controller: AbortController | null = null;
    let lastEventId: string | null = null;

    const connect = async () => {
      while (active) {
        controller = new AbortController();
        try {
          const token = window.localStorage.getItem("aaw_access_token");
          const response = await fetch(`${API}/api/v1/activity/stream`, {
            headers: {
              ...(token ? { Authorization: `Bearer ${token}` } : {}),
              ...(lastEventId ? { "Last-Event-ID": lastEventId } : {}),
            },
            signal: controller.signal,
          });
          if (!response.ok || !response.body) {
            throw new Error(`Activity stream unavailable (${response.status})`);
          }

          const reader = response.body.getReader();
          const decoder = new TextDecoder();
          let buffer = "";
          while (active) {
            const chunk = await reader.read();
            if (chunk.done) break;
            buffer += decoder.decode(chunk.value, { stream: true });
            buffer = buffer.replace(/\r\n/g, "\n");
            let boundary = buffer.indexOf("\n\n");
            while (boundary >= 0) {
              const frame = buffer.slice(0, boundary);
              buffer = buffer.slice(boundary + 2);
              let eventId: string | null = null;
              let data = "";
              for (const line of frame.split("\n")) {
                if (line.startsWith("id:")) eventId = line.slice(3).trim();
                if (line.startsWith("data:")) data += line.slice(5).trim();
              }
              if (eventId) lastEventId = eventId;
              if (data) {
                try {
                  const event = JSON.parse(data) as ActivityEvent;
                  setActivityEvents(current => [
                    event,
                    ...current.filter(item => item.id !== event.id),
                  ].slice(0, 100));
                  if (event.event_type.startsWith("company.")) {
                    void Promise.all([
                      request<CompanyQueueProject[]>("/api/v1/company/projects?limit=20"),
                      request<CompanyTaskResult[]>("/api/v1/company/tasks"),
                    ]).then(([queued, saved]) => {
                      if (!active) return;
                      const queueResultIds = new Set(
                        queued.map(item => companyQueueResult(item)?.id)
                          .filter((id): id is string => Boolean(id))
                      );
                      setCompanyQueueProjects(queued);
                      setCompanyProjects(saved.filter(item => !queueResultIds.has(item.id)));
                    }).catch(() => {
                      // The periodic refresh remains a fallback if a streamed refresh fails.
                    });
                  }
                } catch {
                  // Ignore malformed frames and keep the stream alive.
                }
              }
              boundary = buffer.indexOf("\n\n");
            }
          }
        } catch {
          if (!active) break;
          // Reconnect from the last persisted event cursor after a brief delay.
        }
        if (active) await new Promise(resolve => window.setTimeout(resolve, 1500));
      }
    };

    void connect();
    return () => {
      active = false;
      controller?.abort();
    };
  }, [isAuthenticated]);

  useEffect(() => {
    if (!isAuthenticated || !taskTarget) {
      setTaskHistory([]);
      return;
    }
    let current = true;
    setHistoryLoading(true);
    request<TaskResult[]>(`/api/v1/agents/${taskTarget}/tasks?limit=20`)
      .then(rows => { if (current) setTaskHistory(rows); })
      .catch(e => { if (current) setError(e instanceof Error ? e.message : "Task history could not be loaded."); })
      .finally(() => { if (current) setHistoryLoading(false); });
    return () => { current = false; };
  }, [taskTarget]);

  useEffect(() => {
    const selected = agents.find(agent => agent.id === taskTarget);
    setPermissionDraft(selected?.permissions || DEFAULT_PERMISSIONS);
  }, [agents, taskTarget]);

  useEffect(() => {
    setPendingFileApproval(null);
    setFileContent("");
  }, [taskTarget]);

  useEffect(() => {
    const provider = providers.find(item => item.provider_id === selectedProvider);
    setCredentialDraft("");
    setCredentialStatus(null);
    if (!isAuthenticated || !provider?.requires_user_credentials) return;
    let current = true;
    setCredentialLoading(true);
    request<{ configured: boolean; masked_suffix: string | null; updated_at: string | null }>(`/api/v1/model-providers/${selectedProvider}/credentials`)
      .then(result => { if (current) setCredentialStatus(result); })
      .catch(e => { if (current) setError(e instanceof Error ? e.message : "Credential status could not be loaded."); })
      .finally(() => { if (current) setCredentialLoading(false); });
    return () => { current = false; };
  }, [isAuthenticated, providers, selectedProvider]);

  useEffect(() => {
    if (!isAuthenticated || !taskTarget) {
      setAgentMemories([]);
      return;
    }
    let current = true;
    setMemoryLoading(true);
    request<MemoryItem[]>(`/api/v1/agents/${taskTarget}/memory?limit=50`)
      .then(rows => { if (current) setAgentMemories(rows); })
      .catch(e => { if (current) setError(e instanceof Error ? e.message : "Agent memory could not be loaded."); })
      .finally(() => { if (current) setMemoryLoading(false); });
    return () => { current = false; };
  }, [taskTarget]);

  async function submitAuth(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAuthBusy(true);
    setError("");
    setNotice("");
    try {
      if (authMode === "reset") {
        const result = await request<{ message: string }>("/api/v1/auth/password-reset/request", {
          method: "POST",
          body: JSON.stringify({ email: authEmail.trim() }),
        });
        setNotice(result.message);
        return;
      }
      if (authMode === "reset_confirm") {
        await request<{ password_updated: boolean }>("/api/v1/auth/password-reset/confirm", {
          method: "POST",
          body: JSON.stringify({ token: resetToken, new_password: authPassword }),
        });
        setAuthPassword("");
        setResetToken("");
        setAuthMode("login");
        setNotice("Password updated. Sign in with your new password.");
        return;
      }
      const result = await request<AuthResponse>(`/api/v1/auth/${authMode}`, {
        method: "POST",
        body: JSON.stringify({ email: authEmail.trim(), password: authPassword }),
      });
      setAuthPassword("");
      if (result.verification_required || !result.access_token) {
        setNeedsVerification(true);
        setNotice("Account created. Check your email and open the verification link before signing in.");
        return;
      }
      window.localStorage.setItem("aaw_access_token", result.access_token);
      setIsAuthenticated(true);
      setNotice(authMode === "register" ? "Your account has been created." : "Welcome back.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Authentication failed.");
    } finally {
      setAuthBusy(false);
    }
  }

  async function resendVerification() {
    setAuthBusy(true);
    setError("");
    try {
      const result = await request<{ message: string }>("/api/v1/auth/resend-verification", {
        method: "POST",
        body: JSON.stringify({ email: authEmail.trim() }),
      });
      setNotice(result.message);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not resend verification email.");
    } finally {
      setAuthBusy(false);
    }
  }

  async function signOut() {
    try {
      if (window.localStorage.getItem("aaw_access_token")) {
        await request<{ logged_out: boolean }>("/api/v1/auth/logout", { method: "POST" });
      }
    } catch {
      // Always clear the local session even when the API is unreachable.
    } finally {
      window.localStorage.removeItem("aaw_access_token");
    }
    setCompanyAccess(false);
    setCompanyRoles([]);
    setIsAuthenticated(false);
    setAgents([]);
    setActivityEvents([]);
    setTaskHistory([]);
    setAgentMemories([]);
    setTaskTarget("");
    setCollabTeam([]);
    setTaskResult(null);
    setCollabResult(null);
    setError("");
    setNotice("");
  }

  async function createAgent(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!name.trim()) return;
    setSaving(true);
    setError("");
    try {
      const created = await request<Agent>("/api/v1/agents", {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(), role,
          model_provider: selectedModel ? selectedProvider : "unconfigured",
          model_name: selectedModel || null,
          provider_connection_id: selectedConnectionId || null,
        }),
      });
      setAgents(current => [created, ...current]);
      setActivityEvents(await request<ActivityEvent[]>("/api/v1/activity?limit=20"));
      setName("");
      setRole("General assistant");
      setShowCreate(false);
      setNotice(`Agent ${created.name} created.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Agent could not be created.");
    } finally {
      setSaving(false);
    }
  }

  async function selectModelProvider(providerId: string) {
    if (!providerId) return;
    if (providerId === "openai-compatible" && !providers.some(provider => provider.provider_id === providerId)) {
      const firstConnection = providerConnections[0];
      if (firstConnection) {
        await selectProviderConnection(firstConnection.id);
        return;
      }
    }
    setSelectedProvider(providerId);
    setSelectedConnectionId("");
    setSelectedModel("");
    setError("");
    try {
      const next = await request<ModelState>(`/api/v1/model-providers/${providerId}/models`);
      setModelState(next);
      setSelectedModel(next.models[0]?.name || "");
    } catch (e) {
      setModelState({
        connected: false,
        models: [],
        message: e instanceof Error ? e.message : "Provider model discovery failed.",
      });
    }
  }

  async function saveProviderCredential() {
    if (!selectedProvider || !credentialDraft.trim()) return;
    setCredentialBusy(true);
    setError("");
    try {
      await request<{ provider_id: string; configured: boolean }>(`/api/v1/model-providers/${selectedProvider}/credentials`, {
        method: "PUT", body: JSON.stringify({ api_key: credentialDraft.trim() }),
      });
      const status = await request<{ configured: boolean; masked_suffix: string | null; updated_at: string | null }>(`/api/v1/model-providers/${selectedProvider}/credentials`);
      setCredentialStatus(status);
      setCredentialDraft("");
      await selectModelProvider(selectedProvider);
      setNotice("Provider credential saved securely for this account.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Provider credential could not be saved.");
    } finally {
      setCredentialBusy(false);
    }
  }

  async function deleteProviderCredential() {
    if (!selectedProvider) return;
    setCredentialBusy(true);
    setError("");
    try {
      await request<{ provider_id: string; deleted: boolean }>(`/api/v1/model-providers/${selectedProvider}/credentials`, { method: "DELETE" });
      setCredentialStatus({ configured: false, masked_suffix: null, updated_at: null });
      setCredentialDraft("");
      await selectModelProvider(selectedProvider);
      setNotice("Saved provider credential removed from this account.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Provider credential could not be removed.");
    } finally {
      setCredentialBusy(false);
    }
  }

  async function refreshLocalDevices() {
    setLocalDeviceBusy(true);
    setError("");
    try {
      const devices = await request<LocalDevice[]>("/api/local-devices");
      setLocalDevices(devices);
      setSelectedLocalDeviceId(current => devices.some(device => device.id === current && !device.revoked) ? current : devices.find(device => !device.revoked)?.id || "");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Local devices could not be loaded.");
    } finally {
      setLocalDeviceBusy(false);
    }
  }

  async function createLocalPairingCode() {
    setLocalDeviceBusy(true);
    setError("");
    try {
      const result = await request<{ pairing_code: string; expires_in: number }>("/api/local-devices/pairing", { method: "POST" });
      setLocalPairingCode(result.pairing_code);
      setNotice("One-time pairing code created. It expires in five minutes.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Pairing code could not be created.");
    } finally {
      setLocalDeviceBusy(false);
    }
  }

  async function revokeLocalDevice(deviceId: string) {
    setLocalDeviceBusy(true);
    setError("");
    try {
      await request<void>(`/api/local-devices/${deviceId}`, { method: "DELETE" });
      setLocalDevices(current => current.map(device => device.id === deviceId ? { ...device, revoked: true, connected: false } : device));
      setNotice("Local device access revoked.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Local device could not be revoked.");
    } finally {
      setLocalDeviceBusy(false);
    }
  }

  async function detectConnectionProvider() {
    if (!connectionApiKey.trim()) return;
    setProviderDetectionBusy(true);
    setProviderDetection(null);
    setError("");
    try {
      const detected = await request<ProviderDetection>("/api/v1/provider-connections/detect", {
        method: "POST",
        body: JSON.stringify({ api_key: connectionApiKey.trim() }),
      });
      setProviderDetection(detected);
      // Reset all connection-specific choices after every detection so a previous
      // custom-header setup cannot leak into a newly detected native provider.
      const detectedProvider = detected.provider_id ?? "openai-compatible";
      setConnectionProvider(detectedProvider);
      setConnectionEndpoint(detected.suggested_endpoint ?? "");
      setConnectionAuthMode("bearer");
      setConnectionAuthHeaderName(detectedProvider === "openai-compatible" ? "X-API-Key" : "");
      setNotice(detected.message);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Provider could not be detected. You can enter the endpoint manually.");
    } finally {
      setProviderDetectionBusy(false);
    }
  }

  async function createProviderConnection(providerOverride?: string) {
    const activeProvider = providerOverride || connectionProvider;
    const isLocalProvider = activeProvider === "local-ollama" || activeProvider === "local-lm-studio";
    if (activeProvider === "openai-compatible" && !connectionEndpoint.trim()) return;
    if (!isLocalProvider && activeProvider !== "openai-compatible" && !connectionApiKey.trim()) return;
    if (isLocalProvider && !selectedLocalDeviceId) return;
    const selectedDevice = localDevices.find(device => device.id === selectedLocalDeviceId);
    const displayName = connectionName.trim() || (isLocalProvider ? `${selectedDevice?.name || "Local computer"} · ${activeProvider === "local-ollama" ? "Ollama" : "LM Studio"}` : "My AI provider");
    if (!displayName) return;
    setConnectionBusy(true);
    setError("");
    try {
      const created = await request<ProviderConnection>("/api/v1/provider-connections", {
        method: "POST",
        body: JSON.stringify({
          name: displayName,
          provider_id: activeProvider,
          endpoint_url: activeProvider === "openai-compatible" ? connectionEndpoint.trim() : null,
          api_key: isLocalProvider ? null : connectionApiKey.trim() || null,
          local_device_id: isLocalProvider ? selectedLocalDeviceId : null,
          auth_mode: connectionAuthMode,
          auth_header_name: connectionAuthMode === "custom-header" ? connectionAuthHeaderName.trim() : null,
        }),
      });
      setProviderConnections(current => [created, ...current]);
      setConnectionName("");
      setConnectionEndpoint("");
      setConnectionApiKey("");
      setSelectedConnectionId(created.id);
      setSelectedProvider(created.provider_id);
      const localDevice = isLocalProvider ? localDevices.find(device => device.id === selectedLocalDeviceId) : null;
      if (isLocalProvider && !localDevice?.connected) {
        setModelState({ connected: false, models: [], message: "Start the local companion, then refresh the device status." });
        setSelectedModel("");
        setNotice("Local connection saved. Start the companion and refresh device status to discover models.");
      } else {
        const discovered = await request<ModelState>(`/api/v1/provider-connections/${created.id}/models`);
        setModelState(discovered);
        setSelectedModel(discovered.models[0]?.name || "");
        setNotice(`Connection saved. ${discovered.models.length} models discovered.`);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "The provider connection could not be created or tested.");
    } finally {
      setConnectionBusy(false);
    }
  }

  async function selectProviderConnection(connectionId: string) {
    setSelectedConnectionId(connectionId);
    setSelectedProvider(providerConnections.find(connection => connection.id === connectionId)?.provider_id || "openai-compatible");
    setSelectedModel("");
    setConnectionBusy(true);
    setError("");
    try {
      const discovered = await request<ModelState>(`/api/v1/provider-connections/${connectionId}/models`);
      setModelState(discovered);
      setSelectedModel(discovered.models[0]?.name || "");
      setNotice(`Loaded ${discovered.models.length} models from your connection.`);
    } catch (e) {
      setModelState({ connected: false, models: [], message: e instanceof Error ? e.message : "Model discovery failed." });
      setError(e instanceof Error ? e.message : "Model discovery failed.");
    } finally {
      setConnectionBusy(false);
    }
  }

  async function deleteProviderConnection(connectionId: string) {
    setConnectionBusy(true);
    setError("");
    try {
      await request<{ id: string; deleted: boolean }>(`/api/v1/provider-connections/${connectionId}`, { method: "DELETE" });
      setProviderConnections(current => current.filter(item => item.id !== connectionId));
      if (selectedConnectionId === connectionId) {
        setSelectedConnectionId("");
        setSelectedProvider("ollama");
        setModelState({ connected: false, models: [] });
        setSelectedModel("");
      }
      setNotice("Provider connection deleted. Agents assigned to it will be blocked until reconfigured.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Provider connection could not be deleted.");
    } finally {
      setConnectionBusy(false);
    }
  }

  async function configureModel(agentId: string, modelName: string, providerId = "ollama", providerConnectionId?: string) {
    if (!modelName) return;
    setModelBusy(agentId);
    setError("");
    try {
      const updated = await request<Agent>(`/api/v1/agents/${agentId}/model`, {
        method: "PUT",
        body: JSON.stringify({ model_provider: providerId, model_name: modelName, provider_connection_id: providerConnectionId || null }),
      });
      setAgents(current => current.map(agent => agent.id === agentId ? updated : agent));
      setNotice(`Model ${modelName} connected to ${updated.name}.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Model could not be connected.");
    } finally {
      setModelBusy("");
    }
  }

  async function toggleAgentStatus(agent: Agent) {
    const action = agent.status === "stopped" ? "start" : "stop";
    setModelBusy(agent.id);
    setError("");
    try {
      const updated = await request<Agent>(`/api/v1/agents/${agent.id}/${action}`, { method: "POST" });
      setAgents(current => current.map(item => item.id === agent.id ? updated : item));
      setActivityEvents(await request<ActivityEvent[]>("/api/v1/activity?limit=20"));
      setNotice(action === "start" ? `${agent.name} is ready for tasks.` : `${agent.name} has been stopped.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Agent status could not be changed.");
    } finally {
      setModelBusy("");
    }
  }

  async function submitAgentTask(agentId: string, instruction: string): Promise<TaskResult | null> {
    if (!agentId || !instruction.trim()) return null;
    setTaskTarget(agentId);
    setTaskBusy(true);
    setTaskResult(null);
    setError("");
    try {
      let result = await request<TaskResult>(`/api/v1/agents/${agentId}/tasks`, {
        method: "POST",
        body: JSON.stringify({ instruction: instruction.trim() }),
      });
      setTaskResult(result);
      setActivityEvents(await request<ActivityEvent[]>("/api/v1/activity?limit=20"));
      while (result.status === "queued" || result.status === "running") {
        await new Promise(resolve => window.setTimeout(resolve, 750));
        result = await request<TaskResult>(`/api/v1/tasks/${result.id}`);
        setTaskResult(result);
      }
      const history = await request<TaskResult[]>(`/api/v1/agents/${agentId}/tasks?limit=20`);
      setTaskHistory(history);
      setActivityEvents(await request<ActivityEvent[]>("/api/v1/activity?limit=20"));
      return result;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Task could not be submitted.");
      return null;
    } finally {
      setTaskBusy(false);
    }
  }

  async function toggleAgentFromCity(agentId: string, action: "start" | "stop"): Promise<boolean> {
    try {
      const updated = await request<Agent>(`/api/v1/agents/${agentId}/${action}`, { method: "POST" });
      setAgents(current => current.map(agent => agent.id === agentId ? updated : agent));
      setActivityEvents(await request<ActivityEvent[]>("/api/v1/activity?limit=20"));
      setNotice(action === "stop" ? "Agent stopped from the city." : "Agent resumed from the city.");
      return true;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Agent control request failed.");
      return false;
    }
  }

  async function runTask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!taskTarget || !taskPrompt.trim()) return;
    const instruction = taskPrompt.trim();
    setTaskPrompt("");
    await submitAgentTask(taskTarget, instruction);
  }

  async function cancelTask() {
    if (!taskResult || (taskResult.status !== "queued" && taskResult.status !== "running")) return;
    setError("");
    try {
      await request<{ cancel_requested: boolean }>(`/api/v1/tasks/${taskResult.id}/cancel`, { method: "POST" });
      setNotice("Task cancellation requested.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Task cancellation could not be requested.");
    }
  }

  async function savePermissions() {
    if (!taskTarget) return;
    setPermissionBusy(true);
    setError("");
    try {
      const updated = await request<Agent>(`/api/v1/agents/${taskTarget}/permissions`, {
        method: "PUT",
        body: JSON.stringify(permissionDraft),
      });
      setAgents(current => current.map(agent => agent.id === updated.id ? updated : agent));
      setPermissionDraft(updated.permissions);
      setNotice("Agent permission policy saved. Important external actions always require confirmation.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Agent permissions could not be saved.");
    } finally {
      setPermissionBusy(false);
    }
  }

  async function saveMemory(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!taskTarget || !memoryDraft.trim()) return;
    setMemoryBusy(true);
    setError("");
    try {
      const item = await request<MemoryItem>(`/api/v1/agents/${taskTarget}/memory`, {
        method: "POST",
        body: JSON.stringify({ content: memoryDraft.trim(), kind: memoryKind }),
      });
      setAgentMemories(current => [item, ...current]);
      setMemoryDraft("");
      setNotice("Memory saved for the selected agent.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Memory could not be saved.");
    } finally {
      setMemoryBusy(false);
    }
  }

  async function deleteMemory(item: MemoryItem) {
    if (!taskTarget) return;
    setMemoryBusy(true);
    setError("");
    try {
      await request<{ deleted: boolean }>(`/api/v1/agents/${taskTarget}/memory/${item.id}`, { method: "DELETE" });
      setAgentMemories(current => current.filter(memory => memory.id !== item.id));
      setActivityEvents(await request<ActivityEvent[]>("/api/v1/activity?limit=20"));
      setNotice("Memory item deleted.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Memory item could not be deleted.");
    } finally {
      setMemoryBusy(false);
    }
  }

  async function readAgentFile() {
    if (!taskTarget || !filePath.trim()) return;
    if (!fileReadEnabled) {
      setError("Enable Read files in the agent permission policy before loading a file.");
      return;
    }
    setFileBusy(true);
    setError("");
    try {
      const result = await request<{ path: string; content: string }>(
        `/api/v1/agents/${taskTarget}/files/read?path=${encodeURIComponent(filePath.trim())}`,
      );
      setFilePath(result.path);
      setFileContent(result.content);
      setPendingFileApproval(null);
      setNotice(`Loaded ${result.path} from this agent's private workspace.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The file could not be loaded.");
    } finally {
      setFileBusy(false);
    }
  }

  async function prepareFileWrite() {
    if (!taskTarget || !filePath.trim() || !fileContent.trim()) return;
    if (!fileWriteEnabled) {
      setError("Enable Write files in the agent permission policy before preparing a file write.");
      return;
    }
    if (fileContent.length > 4000) {
      setError("File writes are currently limited to 4,000 characters.");
      return;
    }
    setFileApprovalBusy(true);
    setError("");
    try {
      const approval = await request<ToolApproval>(`/api/v1/agents/${taskTarget}/tool-approvals`, {
        method: "POST",
        body: JSON.stringify({
          action: "file_write",
          summary: `Write ${filePath.trim()}`,
          target: filePath.trim(),
          payload_preview: fileContent,
        }),
      });
      setPendingFileApproval(approval);
      setNotice("Review the exact file path and content below, then confirm the write.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "A file-write approval could not be prepared.");
    } finally {
      setFileApprovalBusy(false);
    }
  }

  async function confirmFileWrite() {
    if (!taskTarget || !pendingFileApproval) return;
    setFileApprovalBusy(true);
    setError("");
    try {
      if (pendingFileApproval.status !== "pending") {
        throw new Error("This approval is no longer pending. Prepare a new write approval.");
      }
      const approval = await request<ToolApproval>(`/api/v1/tool-approvals/${pendingFileApproval.id}/confirm`, { method: "POST" });
      await request<{ written: boolean; path: string }>(`/api/v1/agents/${taskTarget}/files/write`, {
        method: "POST",
        body: JSON.stringify({
          path: approval.target,
          content: approval.payload_preview,
          approval_id: approval.id,
        }),
      });
      setPendingFileApproval(null);
      setActivityEvents(await request<ActivityEvent[]>("/api/v1/activity?limit=20"));
      setNotice(`Saved ${approval.target} in the agent's private workspace.`);
    } catch (e) {
      setPendingFileApproval(null);
      setError(e instanceof Error ? `${e.message} Prepare a new approval before trying again.` : "The approved file write could not be completed. Prepare a new approval before trying again.");
    } finally {
      setFileApprovalBusy(false);
    }
  }

  async function runFlagshipCompanyTask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (companyTaskBusy || !companyTaskDraft.trim()) return;
    setCompanyTaskBusy(true);
    setError("");
    try {
      const queued = await request<CompanyQueueResponse>("/api/v1/company/projects", {
        method: "POST",
        headers: { "Idempotency-Key": companyTaskIdempotencyKey.current || (companyTaskIdempotencyKey.current = window.crypto.randomUUID()) },
        body: JSON.stringify({ instruction: companyTaskDraft.trim() }),
      });
      const project: CompanyQueueProject = { ...queued.project, stages: queued.stages };
      setCompanyQueueProjects(current => [
        project,
        ...current.filter(item => item.id !== project.id),
      ]);
      setCompanyTaskDraft("");
      companyTaskIdempotencyKey.current = null;
      setNotice("Project added to the durable company queue. Its status will update automatically.");
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The company project could not be queued.");
    } finally {
      setCompanyTaskBusy(false);
    }
  }

  async function decideCompanyProject(projectId: string, decision: "accepted" | "revision_requested" | "rejected") {
    if (companyDecisionBusy) return;
    setCompanyDecisionBusy(projectId);
    setError("");
    try {
      const updated = await request<CompanyTaskResult>(`/api/v1/company/tasks/${projectId}/decision`, {
        method: "PUT", body: JSON.stringify({ decision, owner_note: companyDecisionNotes[projectId]?.trim() || "" }),
      });
      setCompanyProjects(current => current.map(item => item.id === projectId ? updated : item));
      setNotice(`Project marked: ${decision.replace("_", " ")}.`);
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The company project decision could not be saved.");
    } finally {
      setCompanyDecisionBusy("");
    }
  }

  async function cancelQueuedCompanyProject(projectId: string) {
    if (companyDecisionBusy) return;
    const project = companyQueueProjects.find(item => item.id === projectId);
    const wasRunning = project?.status === "running";
    const confirmation = wasRunning
      ? "Stop this company project? The current model request may finish, but no later employee stage will be started."
      : "Cancel this company project before it starts?";
    if (!window.confirm(confirmation)) return;
    setCompanyDecisionBusy(projectId);
    setError("");
    try {
      await request<{ project: CompanyQueueProject }>(`/api/v1/company/projects/${projectId}/cancel`, {
        method: "POST",
      });
      const queued = await request<CompanyQueueProject[]>("/api/v1/company/projects?limit=20");
      setCompanyQueueProjects(queued);
      setNotice(wasRunning
        ? "Project stopped. Any already-running model request may finish, but later employee stages are cancelled."
        : "Queued company project cancelled before execution.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "The company project could not be cancelled.");
    } finally {
      setCompanyDecisionBusy("");
    }
  }

  async function retryQueuedCompanyProject(projectId: string) {
    const ownerNote = companyDecisionNotes[projectId]?.trim() || "";
    if (companyDecisionBusy || ownerNote.length < 20) return;
    setCompanyDecisionBusy(projectId);
    setError("");
    try {
      await request<CompanyQueueResponse>(`/api/v1/company/projects/${projectId}/retry`, {
        method: "POST",
        body: JSON.stringify({ confirm_reviewed: true, owner_note: ownerNote }),
      });
      const queued = await request<CompanyQueueProject[]>("/api/v1/company/projects?limit=20");
      setCompanyQueueProjects(queued);
      setNotice("The reviewed company project has been returned to the queue.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "The company project could not be retried.");
    } finally {
      setCompanyDecisionBusy("");
    }
  }

  async function decideQueuedCompanyProject(projectId: string, decision: "accepted" | "rejected" | "revision_requested") {
    if (companyDecisionBusy) return;
    setCompanyDecisionBusy(projectId);
    setError("");
    try {
      await request<CompanyQueueResponse>(`/api/v1/company/projects/${projectId}/decision`, {
        method: "PUT",
        body: JSON.stringify({ decision, owner_note: companyDecisionNotes[projectId]?.trim() || "" }),
      });
      const queued = await request<CompanyQueueProject[]>("/api/v1/company/projects?limit=20");
      setCompanyQueueProjects(queued);
      setNotice(`Queued company project ${decision}.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The queue project decision could not be saved.");
    } finally {
      setCompanyDecisionBusy("");
    }
  }

  async function assignCompanyRole(roleId: string, agentId: string) {
    const roleItem = companyRoles.find(item => item.role_id === roleId);
    if (!roleItem || companyBusy) return;
    setCompanyBusy(roleId);
    setError("");
    try {
      if (agentId) {
        const updated = await request<CompanyRole>(`/api/v1/company/roles/${roleId}/assignment`, {
          method: "PUT", body: JSON.stringify({ agent_id: agentId }),
        });
        setCompanyRoles(current => current.map(item => item.role_id === roleId ? updated : item));
        setNotice(`${updated.agent_name} assigned as ${updated.title}.`);
      } else if (roleItem.agent_id) {
        await request<{ removed: boolean }>(`/api/v1/company/roles/${roleId}/assignment`, { method: "DELETE" });
        setCompanyRoles(current => current.map(item => item.role_id === roleId ? { ...item, agent_id: null, agent_name: null, agent_status: null } : item));
        setNotice(`${roleItem.title} assignment removed.`);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Company role assignment could not be saved.");
    } finally {
      setCompanyBusy("");
    }
  }
  async function runCollaboration(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (collabTeam.length < 2 || collabTeam.length > 5 || !collabPrompt.trim()) return;
    setCollabBusy(true);
    setCollabResult(null);
    setError("");
    try {
      const result = await request<CollaborationResult>("/api/v1/collaboration/tasks", {
        method: "POST",
        body: JSON.stringify({ agent_ids: collabTeam, instruction: collabPrompt.trim() }),
      });
      setCollabResult(result);
      setCollabPrompt("");
      setActivityEvents(await request<ActivityEvent[]>("/api/v1/activity?limit=20"));
      if (collabTeam.includes(taskTarget)) {
        const history = await request<TaskResult[]>(`/api/v1/agents/${taskTarget}/tasks?limit=20`);
        setTaskHistory(history);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Agent collaboration could not be completed.");
    } finally {
      setCollabBusy(false);
    }
  }

  const activeProviderName = providers.find(provider => provider.provider_id === selectedProvider)?.display_name || selectedProvider.toUpperCase();
  const running = agents.filter(agent => agent.status === "running").length;
  const configured = agents.filter(agent => agent.model_provider !== "unconfigured" && Boolean(agent.model_name)).length;
  const selectedAgent = agents.find(agent => agent.id === taskTarget);
  const activeCompanyProjects = companyQueueProjects.filter(project =>
    ["queued", "planning", "awaiting_approval", "running", "review", "revision_requested"].includes(project.status)
  );
  const companyProjectsNeedingAttention = companyQueueProjects.filter(project =>
    ["blocked", "failed"].includes(project.status)
  );
  const companyAssignedCount = companyRoles.filter(item => item.agent_id).length;
  const companyRunningEmployees = companyRoles.filter(item => item.agent_status === "running").length;
  const companyUnconfiguredEmployees = companyRoles.filter(item => {
    const employee = agents.find(agent => agent.id === item.agent_id);
    return employee && (!employee.model_name || employee.model_provider === "unconfigured");
  }).length;
  const fileReadEnabled = Boolean(selectedAgent?.permissions.file_read);
  const fileWriteEnabled = Boolean(selectedAgent?.permissions.file_write);

  if (!authReady) {
    return <main className="grid min-h-screen place-items-center bg-[#080b12] text-slate-300"><div className="text-xs tracking-[.2em] text-cyan-300">INITIALIZING WORKSPACE</div></main>;
  }

  if (!isAuthenticated) {
    return (
      <main className="relative grid min-h-screen place-items-center overflow-hidden bg-[#080b12] px-5 py-12 text-slate-100">
        <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_50%_25%,rgba(34,211,238,.13),transparent_48%)]"/>
        <div className="grid-bg pointer-events-none absolute inset-0 opacity-50"/>
        <div className="relative w-full max-w-md">
          <div className="mb-8 flex items-center justify-center gap-3">
            <div className="grid h-12 w-12 place-items-center rounded-2xl border border-cyan-300/20 bg-cyan-300/10 text-cyan-200"><Boxes size={24}/></div>
            <div><div className="font-display text-lg font-bold tracking-[.13em]">AGENT<span className="text-cyan-300"> WORLD</span></div><div className="text-[9px] tracking-[.25em] text-slate-500">INTELLIGENCE, IN MOTION</div></div>
          </div>
          <div className="glass glow rounded-3xl p-7 sm:p-8">
            <div className="mb-2 text-[10px] font-semibold tracking-[.22em] text-cyan-300">{authMode === "login" ? "YOUR WORKSPACE AWAITS" : authMode === "register" ? "START YOUR AGENT ECOSYSTEM" : "ACCOUNT RECOVERY"}</div>
            <h1 className="font-display text-2xl font-semibold">{authMode === "login" ? "Welcome back." : authMode === "register" ? "Create your account." : authMode === "reset" ? "Reset your password." : "Choose a new password."}</h1>
            <p className="mt-2 text-xs leading-relaxed text-slate-500">{authMode === "login" ? "Sign in to manage your agents, experiments and connected model providers." : authMode === "register" ? "Create an account to start building and managing your AI agents." : authMode === "reset" ? "Enter your email and we will send a one-time recovery link if an account exists." : "Your recovery link is valid for a limited time and can only be used once."}</p>
            {error && <div role="alert" className="mt-5 rounded-xl border border-rose-300/20 bg-rose-300/[.06] px-3 py-2.5 text-xs text-rose-200">{error}</div>}
            {notice && <div role="status" className="mt-5 rounded-xl border border-cyan-300/20 bg-cyan-300/[.06] px-3 py-2.5 text-xs text-cyan-100">{notice}</div>}
            <form onSubmit={submitAuth} className="mt-6 space-y-4">
              {authMode !== "reset_confirm" && <label className="block"><span className="mb-2 block text-[10px] font-semibold tracking-widest text-slate-500">EMAIL ADDRESS</span><input type="email" required maxLength={254} autoComplete="email" value={authEmail} onChange={event => setAuthEmail(event.target.value)} placeholder="you@example.com" className="w-full rounded-xl border border-white/10 bg-black/20 px-4 py-3 text-sm outline-none transition focus:border-cyan-300/40"/></label>}
              {(authMode === "login" || authMode === "register" || authMode === "reset_confirm") && <label className="block"><span className="mb-2 block text-[10px] font-semibold tracking-widest text-slate-500">{authMode === "reset_confirm" ? "NEW PASSWORD" : "PASSWORD"}</span><input type="password" required minLength={authMode === "login" ? 1 : 12} maxLength={128} autoComplete={authMode === "login" ? "current-password" : "new-password"} value={authPassword} onChange={event => setAuthPassword(event.target.value)} placeholder={authMode === "login" ? "Your password" : "At least 12 characters"} className="w-full rounded-xl border border-white/10 bg-black/20 px-4 py-3 text-sm outline-none transition focus:border-cyan-300/40"/></label>}
              <button disabled={authBusy} className="flex w-full items-center justify-center gap-2 rounded-xl bg-cyan-300 py-3.5 text-xs font-bold text-slate-950 transition hover:bg-cyan-200 disabled:opacity-50">{authBusy ? "Please wait…" : authMode === "login" ? "Sign in" : authMode === "register" ? "Create account" : authMode === "reset" ? "Send recovery link" : "Update password"} <ArrowUpRight size={14}/></button>
            </form>
            {authMode === "login" && <div className="mt-4 text-center"><button type="button" onClick={() => { setAuthMode("reset"); setError(""); setNotice(""); }} className="text-xs text-cyan-300 hover:text-cyan-200">Forgot password?</button></div>}
            {needsVerification && <div className="mt-4 text-center"><button type="button" disabled={authBusy} onClick={() => void resendVerification()} className="text-xs text-cyan-300 hover:text-cyan-200 disabled:opacity-50">Resend verification email</button></div>}
            <div className="mt-5 text-center text-xs text-slate-500">{authMode === "login" ? "New to AI Agent World?" : "Return to sign in?"} <button onClick={() => { setAuthMode(authMode === "login" ? "register" : "login"); setError(""); setNotice(""); }} className="ml-1 font-semibold text-cyan-300 hover:text-cyan-200">{authMode === "login" ? "Create an account" : "Sign in"}</button></div>
            <div className="mt-6 border-t border-white/[.07] pt-4 text-center text-[9px] leading-relaxed text-slate-600">Early development build · Secure account recovery requires configured SMTP delivery.</div>
          </div>
        </div>
      </main>
    );
  }

  return (
    <main className="min-h-screen bg-[#080b12] text-slate-100">
      <aside className="fixed inset-y-0 left-0 z-20 hidden w-[238px] border-r border-white/[.07] bg-[#0b1019]/95 px-4 py-6 lg:flex lg:flex-col">
        <div className="mb-10 flex items-center gap-3 px-2">
          <div className="grid h-10 w-10 place-items-center rounded-xl border border-cyan-300/20 bg-cyan-300/10 text-cyan-300"><Boxes size={21}/></div>
          <div><div className="font-display text-[15px] font-bold tracking-[.13em]">AGENT<span className="text-cyan-300"> WORLD</span></div><div className="text-[9px] tracking-[.25em] text-slate-500">INTELLIGENCE, IN MOTION</div></div>
        </div>
        <div className="mb-3 px-3 text-[10px] font-semibold tracking-[.2em] text-slate-600">WORKSPACE</div>
        <nav className="space-y-1">{nav.filter(item => item.name !== "Company" || companyAccess).map(item => <button key={item.name} onClick={() => { setActive(item.name); if (item.name === "Knowledge") document.getElementById("agent-files")?.scrollIntoView({ behavior: "smooth", block: "start" }); if (item.name === "Company") document.getElementById("flagship-company")?.scrollIntoView({ behavior: "smooth", block: "start" }); if (item.name === "Analytics") document.getElementById("usage-analytics")?.scrollIntoView({ behavior: "smooth", block: "start" }); }} className={`flex w-full items-center gap-3 rounded-xl px-3 py-3 text-left text-[13px] transition ${active === item.name ? "border border-cyan-300/15 bg-cyan-300/[.09] text-cyan-200" : "text-slate-400 hover:bg-white/[.04] hover:text-white"}`}><item.icon size={17}/>{item.name}{item.name === "World" && <span className="ml-auto h-1.5 w-1.5 rounded-full bg-cyan-300"/>}</button>)}</nav>
        <div className="mt-8 px-3 text-[10px] font-semibold tracking-[.2em] text-slate-600">YOUR SPACE</div>
        <div className="mt-3 flex items-center gap-3 rounded-xl px-3 py-3 text-[13px] text-slate-500"><Sparkles size={17}/> Marketplace <span className="ml-auto rounded-md border border-white/10 px-1.5 py-0.5 text-[9px]">SOON</span></div>
        <div className="mt-auto rounded-2xl border border-cyan-300/10 bg-gradient-to-br from-cyan-300/[.09] to-blue-500/[.03] p-4">
          <div className="mb-2 flex items-center gap-2 text-xs font-semibold text-cyan-200"><ShieldCheck size={15}/> Local-first workspace</div>
          <p className="text-[11px] leading-relaxed text-slate-500">Connect a built-in provider or your own secure API endpoint.</p>
          <div className="mt-3 text-[9px] text-slate-600">REGISTERED PROVIDERS</div>
        </div>
        <button onClick={() => setActive("Settings")} className="mt-5 flex items-center gap-3 px-3 text-xs text-slate-400"><Settings2 size={16}/> Settings <CircleHelp className="ml-auto" size={16}/></button>
      </aside>

      <section className="min-h-screen lg:ml-[238px]">
        <header className="sticky top-0 z-10 flex h-[68px] items-center justify-between border-b border-white/[.07] bg-[#080b12]/85 px-5 backdrop-blur-xl md:px-9">
          <div className="flex items-center gap-3"><button className="lg:hidden" aria-label="Menu"><Menu size={20}/></button><div className="text-xs text-slate-500">Workspace <span className="mx-2 text-slate-700">/</span><span className="text-slate-200">{active}</span></div></div>
          <div className="flex items-center gap-3">
            <div className="hidden items-center gap-2 rounded-full border border-white/10 px-3 py-1.5 text-[10px] text-slate-400 sm:flex"><span className={`h-1.5 w-1.5 rounded-full ${modelState.connected ? "bg-emerald-400" : "bg-amber-400"}`}/>{modelState.connected ? `${activeProviderName.toUpperCase()} CONNECTED` : `${activeProviderName.toUpperCase()} OFFLINE`}</div>
            <button onClick={() => setSimple(!simple)} className="rounded-full border border-white/10 px-3 py-1.5 text-[10px] text-slate-400 hover:border-cyan-300/30">{simple ? "SIMPLE MODE" : "ADVANCED MODE"} <ChevronDown className="ml-1 inline" size={12}/></button>
            <button onClick={signOut} className="flex items-center gap-2 rounded-full border border-white/10 px-3 py-2 text-[10px] text-slate-400 transition hover:border-rose-300/30 hover:text-rose-200"><LogOut size={13}/> Sign out</button>
          </div>
        </header>

        <div className="mx-auto max-w-[1440px] px-5 py-8 md:px-9 md:py-10">
          <div className="mb-5 flex flex-wrap items-end justify-between gap-5">
            <div><div className="mb-3 flex items-center gap-2 text-[10px] font-semibold tracking-[.22em] text-cyan-300"><span className="h-px w-6 bg-cyan-300"/> DIGITAL ECOSYSTEM · OVERVIEW</div><h1 className="font-display text-3xl font-semibold tracking-tight md:text-[38px]">A world of <span className="text-cyan-300">intelligence.</span></h1><p className="mt-2 max-w-xl text-sm text-slate-500">Create agents, direct their work and watch them move through a living 3D city.</p></div>
            <div className="flex gap-2"><button onClick={() => void refresh()} className="flex items-center gap-2 rounded-xl border border-white/10 px-3 py-3 text-xs text-slate-300 hover:border-cyan-300/30"><RefreshCw size={14}/> Refresh</button><button onClick={() => setShowCreate(true)} className="flex items-center gap-2 rounded-xl bg-cyan-300 px-4 py-3 text-xs font-bold text-slate-950 shadow-[0_8px_35px_rgba(34,211,238,.15)] transition hover:bg-cyan-200"><Plus size={16}/> Create an agent</button></div>
          </div>

          {error && <div role="alert" className="mb-5 rounded-xl border border-amber-300/20 bg-amber-300/[.06] px-4 py-3 text-xs text-amber-200">{error}<span className="mt-1 block text-[10px] text-amber-200/60">API endpoint: {API}</span></div>}
          {notice && <div role="status" className="mb-5 rounded-xl border border-emerald-300/20 bg-emerald-300/[.06] px-4 py-3 text-xs text-emerald-200">{notice}<button className="float-right text-emerald-200/70" onClick={() => setNotice("")}>Dismiss</button></div>}

          <div className="mb-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {[{label:"AGENTS CREATED",value:String(agents.length).padStart(2,"0"),sub:"Persisted in local SQLite",icon:Bot},{label:"RUNNING AGENTS",value:String(running).padStart(2,"0"),sub:"Live runtime status",icon:Zap},{label:"AVAILABLE MODELS",value:String(modelState.models.length).padStart(2,"0"),sub:modelState.connected ? `Available from ${activeProviderName}` : `Waiting for ${activeProviderName}`,icon:Cpu},{label:"MODEL-CONNECTED AGENTS",value:String(configured).padStart(2,"0"),sub:"Configured for inference",icon:Activity}].map(stat => <div key={stat.label} className="glass rounded-2xl p-4"><div className="mb-4 flex items-center justify-between"><span className="text-[9px] font-semibold tracking-[.16em] text-slate-500">{stat.label}</span><stat.icon size={16} className="text-slate-500"/></div><div className="font-display text-2xl font-semibold">{loading ? "—" : stat.value}</div><div className="mt-1 text-[10px] text-slate-500">{stat.sub}</div></div>)}
          </div>

          {companyAccess && <section id="team-control-center" className="glass mb-5 scroll-mt-24 rounded-2xl p-5">
            <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="mb-1 flex items-center gap-2"><Users size={16} className="text-cyan-300"/><h2 className="text-sm font-semibold">Team command center</h2></div>
                <p className="max-w-2xl text-[10px] leading-relaxed text-slate-500">One operational overview of the flagship company roster, employee readiness and durable project workload.</p>
              </div>
              <button type="button" onClick={() => document.getElementById("flagship-company")?.scrollIntoView({ behavior: "smooth", block: "start" })} className="rounded-lg border border-cyan-300/20 px-3 py-2 text-[10px] font-semibold text-cyan-200 hover:bg-cyan-300/[.06]">Open project operations <ArrowUpRight className="ml-1 inline" size={12}/></button>
            </div>
            <div className="mb-5 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
              <div className="rounded-xl border border-white/[.07] bg-black/10 p-3"><div className="text-[9px] uppercase tracking-wider text-slate-500">Assigned roles</div><div className="mt-1 text-xl font-semibold">{companyAssignedCount}<span className="ml-1 text-xs text-slate-500">/ 5</span></div></div>
              <div className="rounded-xl border border-white/[.07] bg-black/10 p-3"><div className="text-[9px] uppercase tracking-wider text-slate-500">Employees running</div><div className="mt-1 text-xl font-semibold">{companyRunningEmployees}</div></div>
              <div className="rounded-xl border border-white/[.07] bg-black/10 p-3"><div className="text-[9px] uppercase tracking-wider text-slate-500">Open projects</div><div className="mt-1 text-xl font-semibold">{activeCompanyProjects.length}</div></div>
              <div className="rounded-xl border border-white/[.07] bg-black/10 p-3"><div className="text-[9px] uppercase tracking-wider text-slate-500">Need attention</div><div className="mt-1 text-xl font-semibold">{companyProjectsNeedingAttention.length + companyUnconfiguredEmployees}</div><div className="mt-1 text-[9px] text-slate-600">{companyProjectsNeedingAttention.length} blocked/failed · {companyUnconfiguredEmployees} model setup</div></div>
            </div>
            <div className="mb-2 flex items-center justify-between"><div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Employee roster</div><span className="text-[9px] text-slate-600">Fixed flagship company roles</span></div>
            <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-5">
              {companyRoles.map(item => {
                const employee = agents.find(agent => agent.id === item.agent_id);
                const isReady = Boolean(employee?.model_name && employee.model_provider !== "unconfigured" && employee.status !== "stopped");
                const status = !employee ? "Unassigned" : employee.status === "stopped" ? "Stopped" : !employee.model_name || employee.model_provider === "unconfigured" ? "Model setup needed" : employee.status;
                return <div key={item.role_id} className="rounded-xl border border-white/[.07] bg-black/10 p-3">
                  <div className="mb-2 flex items-center justify-between gap-2"><span className="truncate text-[10px] font-semibold text-slate-200">{item.title}</span><span className={isReady ? "h-1.5 w-1.5 rounded-full bg-emerald-300" : "h-1.5 w-1.5 rounded-full bg-amber-300"}/></div>
                  <div className="truncate text-[10px] text-slate-400">{employee?.name || "No employee assigned"}</div>
                  <div className="mt-1 truncate text-[9px] text-slate-600">{employee?.model_name || "No model configured"}</div>
                  <div className={`mt-3 border-t border-white/[.06] pt-2 text-[9px] ${isReady ? "text-emerald-300" : "text-amber-300"}`}>{status}</div>
                  {employee && <div className="mt-3 flex gap-2">
                    <button type="button" disabled={modelBusy === employee.id} onClick={() => void toggleAgentStatus(employee)} className="flex-1 rounded-lg border border-white/[.08] px-2 py-2 text-[9px] text-slate-300 transition hover:bg-white/[.05] disabled:opacity-40">{modelBusy === employee.id ? "Updating…" : employee.status === "stopped" ? "Start employee" : "Stop employee"}</button>
                    <button type="button" disabled={!employee.model_name || employee.model_provider === "unconfigured"} onClick={() => { setTaskTarget(employee.id); document.getElementById("agent-task-composer")?.scrollIntoView({ behavior: "smooth", block: "center" }); }} className="flex-1 rounded-lg border border-cyan-300/20 bg-cyan-300/[.06] px-2 py-2 text-[9px] text-cyan-200 transition hover:bg-cyan-300/[.12] disabled:opacity-40">Assign task</button>
                  </div>}
                </div>;
              })}
            </div>
            <div className="mt-5 border-t border-white/[.06] pt-4">
              <div className="mb-3 flex items-center justify-between gap-3"><div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Project command queue</div><span className="text-[9px] text-slate-600">{companyQueueProjects.length} recent records</span></div>
              {companyQueueProjects.length === 0 ? <p className="rounded-xl border border-dashed border-white/10 px-4 py-5 text-center text-[10px] text-slate-500">No company projects have been submitted yet.</p> : <div className="grid gap-2 lg:grid-cols-3">
                {companyQueueProjects.slice(0, 3).map(project => {
                  const completedStages = project.stages.filter(stage => stage.status === "completed").length;
                  const currentStage = project.stages.find(stage => stage.status === "running") || project.stages.find(stage => stage.status === "queued");
                  const needsAttention = ["blocked", "failed"].includes(project.status);
                  return <div key={project.id} className="rounded-xl border border-white/[.07] bg-black/10 p-3">
                    <div className="mb-2 flex items-center justify-between gap-2"><span className={`text-[9px] uppercase tracking-wider ${needsAttention ? "text-amber-300" : "text-cyan-300"}`}>{project.status.replaceAll("_", " ")}</span><span className="text-[9px] text-slate-600">{completedStages}/{project.stages.length} stages</span></div>
                    <p className="line-clamp-2 text-[10px] leading-relaxed text-slate-300">{project.instruction}</p>
                    <div className="mt-2 text-[9px] text-slate-500">{currentStage ? `${companyQueueStageLabel(currentStage.role_id)} · ${currentStage.status}` : project.decision === "accepted" ? "Owner accepted" : project.decision === "rejected" ? "Owner rejected" : "No active employee stage"}</div>
                  </div>;
                })}
              </div>}
            </div>
          </section>}

          <div className="grid gap-5 xl:grid-cols-[1.55fr_1fr]">
            <div className="glass glow overflow-hidden rounded-2xl">
              <div className="flex items-center justify-between border-b border-white/[.07] px-5 py-4">
                <div><div className="text-sm font-semibold">Interactive city</div><div className="mt-1 text-[10px] text-slate-500">SELECT AN AGENT · INSPECT ACTIVITY · ASSIGN REAL TASKS</div></div>
                <div className="flex items-center gap-2 text-[10px] text-emerald-300"><span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-300"/> API-LINKED WORLD</div>
              </div>
              <AgentCity agents={agents} companyRoles={companyRoles} companyProject={companyQueueProjects.find(item => item.status === "running" || item.status === "queued") ?? companyQueueProjects[0] ?? null} activity={activityEvents} onSubmitTask={submitAgentTask} onToggleAgent={toggleAgentFromCity} onOpenChat={(agentId) => { setTaskTarget(agentId); document.getElementById("agent-chat")?.scrollIntoView({ behavior: "smooth", block: "start" }); }} taskBusy={taskBusy} taskResult={taskResult} />
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-white/[.07] px-5 py-3">
                <div className="flex items-center gap-2 text-[10px] text-slate-500"><span className="h-1.5 w-1.5 rounded-full bg-emerald-300"/> {agents.length} agents represented · {activityEvents.length} recent real events</div>
                <button onClick={() => setShowCreate(true)} className="flex items-center gap-1 text-[10px] text-cyan-300"><Plus size={12}/> Create agent</button>
              </div>
            </div>

            <div className="glass rounded-2xl">
              <div className="flex items-center justify-between border-b border-white/[.07] px-5 py-4"><div><div className="text-sm font-semibold">Your agents</div><div className="mt-1 text-[10px] text-slate-500">LIVE DATA FROM THE API</div></div><button onClick={() => setShowCreate(true)} className="text-[10px] text-cyan-300"><Plus className="mr-1 inline" size={13}/> Add</button></div>
              {loading ? <div className="px-5 py-8 text-center text-xs text-slate-500">Loading agents…</div> : agents.length === 0 ? <div className="px-5 py-8 text-center"><Bot className="mx-auto mb-3 text-slate-600" size={25}/><div className="text-xs text-slate-300">No agents yet</div><p className="mt-1 text-[10px] text-slate-500">Create an agent to start building your team.</p></div> : <div className="divide-y divide-white/[.06]">{agents.map(agent => <div key={agent.id} className="flex items-center gap-3 px-5 py-4"><div className="grid h-10 w-10 place-items-center rounded-xl border border-cyan-300/20 bg-cyan-300/10 text-cyan-200"><Bot size={19}/></div><div className="min-w-0 flex-1"><div className="truncate text-xs font-semibold">{agent.name}</div><div className="mt-1 truncate text-[10px] text-slate-500">{agent.role}</div><div className="mt-1 truncate text-[9px] text-slate-600">{agent.model_name || "No model selected"}</div>{modelState.models.length > 0 && (Boolean(selectedConnectionId) || agent.model_provider === selectedProvider || agent.model_provider === "unconfigured") && <select aria-label={`Model for ${agent.name}`} disabled={modelBusy === agent.id} value={agent.model_name || ""} onChange={event => void configureModel(agent.id, event.target.value, agent.model_provider === "unconfigured" ? selectedProvider : agent.model_provider, selectedConnectionId || undefined)} className="mt-2 max-w-full rounded-md border border-white/10 bg-[#101722] px-2 py-1 text-[9px] text-slate-300"><option value="" disabled>Connect model</option>{modelState.models.map(model => <option key={model.name} value={model.name}>{model.name}{model.parameter_size ? ` · ${model.parameter_size}` : ""}</option>)}</select>}</div><div className="text-right"><div className="text-[10px] capitalize text-slate-300">{agent.status}</div><div className={`mt-1 text-[9px] ${agent.model_provider !== "unconfigured" ? "text-emerald-300" : "text-amber-300"}`}>{agent.model_provider === "unconfigured" ? "UNCONFIGURED" : agent.model_provider.toUpperCase()}</div><button type="button" disabled={modelBusy === agent.id} onClick={() => void toggleAgentStatus(agent)} className="mt-2 rounded-md border border-white/10 px-2 py-1 text-[9px] text-slate-300 disabled:opacity-50">{modelBusy === agent.id ? "Saving…" : agent.status === "stopped" ? "Resume" : "Stop"}</button></div></div>)}</div>}
              <div className="border-t border-white/[.07] px-5 py-3 text-[10px] text-slate-500">Agent records, memories and task history are persisted in the local backend SQLite database.</div>
            </div>
          </div>

          <div className="mt-5 grid gap-5 lg:grid-cols-[1.2fr_1fr]">
            <div className="glass rounded-2xl p-5"><div className="mb-4 flex items-center justify-between"><div><div className="text-sm font-semibold">Workspace activity</div><div className="mt-1 text-[10px] text-slate-500">CURRENT CONNECTION STATE</div></div><Activity size={16} className="text-slate-500"/></div><div className="flex items-center justify-between border-t border-white/[.06] py-3"><div className="text-xs text-slate-300">API service</div><span className={`text-[10px] ${error ? "text-amber-300" : "text-emerald-300"}`}>{error ? "Unavailable" : "Responding"}</span></div><div className="flex items-center justify-between border-t border-white/[.06] py-3"><div className="text-xs text-slate-300">{activeProviderName} runtime</div><span className={`text-[10px] ${modelState.connected ? "text-emerald-300" : "text-amber-300"}`}>{modelState.connected ? "Connected" : "Not connected"}</span></div><div className="flex items-center justify-between border-t border-white/[.06] py-3"><div className="text-xs text-slate-300">Agent persistence</div><span className="text-[10px] text-emerald-300">SQLite database</span></div>{usageStats && <div className="mt-1 border-t border-white/[.06] pt-4"><div className="mb-2 flex items-center justify-between"><span className="text-xs font-semibold text-slate-200">Your AI usage today</span><span className="text-[10px] text-slate-500">UTC · {usageStats.usage_date_utc}</span></div><div className="mb-2 flex items-center justify-between text-[10px]"><span className="text-slate-400">Model run units</span><span className="text-slate-200">{usageStats.run_units_used} / {usageStats.run_units_limit}</span></div><div className="mb-3 h-1.5 overflow-hidden rounded-full bg-white/[.07]"><div className="h-full rounded-full bg-cyan-300" style={{ width: `${Math.min(100, usageStats.run_units_used / Math.max(1, usageStats.run_units_limit) * 100)}%` }}/></div><div className="flex items-center justify-between text-[10px]"><span className="text-slate-400">Active tasks</span><span className={usageStats.active_tasks >= usageStats.active_task_limit ? "text-amber-300" : "text-slate-200"}>{usageStats.active_tasks} / {usageStats.active_task_limit}</span></div><p className="mt-2 text-[9px] leading-relaxed text-slate-600">Run units are execution quotas, not a currency amount. Provider billing is controlled separately by each provider.</p></div>}</div>
            <div className="glass rounded-2xl p-5">
              <div className="mb-1 flex items-center gap-2"><Cpu size={16} className="text-cyan-300"/><div className="text-sm font-semibold">Connect an AI model</div></div>
              <p className="mb-4 text-[11px] leading-relaxed text-slate-500">Choose how you want to connect. We will discover available models and check the connection for you.</p>
              <div className="grid gap-2 sm:grid-cols-2">
                {providers.filter(provider => provider.requires_user_credentials && provider.provider_id !== "openai-compatible").map(provider => (
                  <button key={provider.provider_id} type="button" disabled={connectionBusy} onClick={() => void selectModelProvider(provider.provider_id)} className={`rounded-xl border p-3 text-left transition ${selectedProvider === provider.provider_id ? "border-cyan-300/40 bg-cyan-300/[.08]" : "border-white/[.08] bg-white/[.02] hover:border-cyan-300/20"}`}>
                    <div className="flex items-center justify-between gap-2"><span className="text-xs font-semibold text-slate-100">{provider.display_name}</span>{selectedProvider === provider.provider_id && <ShieldCheck size={14} className="text-cyan-300"/>}</div>
                    <div className="mt-1 text-[9px] text-slate-500">Connect provider and find models</div>
                  </button>
                ))}
                <button type="button" onClick={() => { setConnectionProvider("local-ollama"); setConnectionSetupOpen(true); void refreshLocalDevices(); }} className="rounded-xl border border-white/[.08] bg-white/[.02] p-3 text-left transition hover:border-cyan-300/20">
                  <div className="flex items-center gap-2"><Cpu size={14} className="text-cyan-300"/><span className="text-xs font-semibold text-slate-100">Local models</span></div>
                  <div className="mt-1 text-[9px] text-slate-500">Ollama or LM Studio on your computer</div>
                </button>
                <button type="button" onClick={() => { setConnectionProvider("openai-compatible"); setConnectionSetupOpen(true); }} className="rounded-xl border border-white/[.08] bg-white/[.02] p-3 text-left transition hover:border-cyan-300/20">
                  <div className="flex items-center gap-2"><Globe2 size={14} className="text-cyan-300"/><span className="text-xs font-semibold text-slate-100">Other API</span></div>
                  <div className="mt-1 text-[9px] text-slate-500">Custom and third-party compatible endpoints</div>
                </button>
              </div>
              {providers.find(provider => provider.provider_id === selectedProvider)?.requires_user_credentials && <div className="mt-4 rounded-xl border border-cyan-300/10 bg-cyan-300/[.035] p-3">
                <div className="mb-2 flex items-center justify-between"><span className="text-[10px] font-semibold text-slate-300">{providers.find(provider => provider.provider_id === selectedProvider)?.display_name} API key</span><span className={`text-[9px] ${credentialStatus?.configured ? "text-emerald-300" : "text-amber-300"}`}>{credentialLoading ? "Checking…" : credentialStatus?.configured ? "SAVED SECURELY" : "NOT CONNECTED"}</span></div>
                <p className="mb-3 text-[10px] leading-relaxed text-slate-500">Your key is encrypted and stored privately for your account.</p>
                {credentialStatus?.configured && <div className="mb-2 text-[9px] text-emerald-200">Saved key: {credentialStatus.masked_suffix || "••••"}</div>}
                <input type="password" autoComplete="off" spellCheck={false} value={credentialDraft} onChange={event => setCredentialDraft(event.target.value)} placeholder={credentialStatus?.configured ? "Enter a new key to replace" : "Paste API key"} aria-label="Provider API key" className="mb-2 w-full rounded-lg border border-white/10 bg-black/20 px-3 py-2.5 text-xs text-slate-200 outline-none focus:border-cyan-300/40"/>
                <div className="flex flex-wrap gap-2"><button type="button" disabled={credentialBusy || !credentialDraft.trim()} onClick={() => void saveProviderCredential()} className="rounded-lg bg-cyan-300 px-3 py-2 text-[10px] font-bold text-slate-950 disabled:opacity-40">{credentialBusy ? "Connecting…" : "Save and find models"}</button>{credentialStatus?.configured && <button type="button" disabled={credentialBusy} onClick={() => void deleteProviderCredential()} className="rounded-lg border border-rose-300/20 px-3 py-2 text-[10px] text-rose-200 disabled:opacity-40">Remove key</button>}</div>
              </div>}
              <details open={connectionSetupOpen} onToggle={event => setConnectionSetupOpen(event.currentTarget.open)} className="mt-4 rounded-xl border border-white/[.07] bg-black/10 p-3">
                <summary className="cursor-pointer text-[10px] font-semibold text-slate-300">Local setup and advanced API options</summary>
                <div className="mt-3 rounded-xl border border-cyan-300/10 bg-cyan-300/[.035] p-3">
                  <div className="mb-1 text-[10px] font-semibold text-slate-200">Connect a local computer</div>
                  <p className="mb-3 text-[9px] leading-relaxed text-slate-500">Pair your computer once. The companion makes a secure outbound connection; no router configuration is needed.</p>
                  <div className="flex flex-wrap gap-2">
                    <select value={localPairingRuntime} onChange={event => { setLocalPairingRuntime(event.target.value); setConnectionProvider(event.target.value === "ollama" ? "local-ollama" : "local-lm-studio"); }} className="min-w-0 flex-1 rounded-lg border border-white/10 bg-[#101722] px-3 py-2 text-[10px] text-slate-200"><option value="ollama">Ollama</option><option value="lm-studio">LM Studio</option></select>
                    <button type="button" disabled={localDeviceBusy} onClick={() => void createLocalPairingCode()} className="rounded-lg bg-cyan-300 px-3 py-2 text-[10px] font-bold text-slate-950 disabled:opacity-40">{localDeviceBusy ? "Working…" : "Pair computer"}</button>
                    <button type="button" disabled={localDeviceBusy} onClick={() => void refreshLocalDevices()} className="rounded-lg border border-white/10 px-3 py-2 text-[10px] text-slate-300 disabled:opacity-40">Refresh</button>
                  </div>
                  {localPairingCode && <div className="mt-3 rounded-lg border border-cyan-300/20 bg-black/20 p-3"><div className="mb-1 text-[9px] uppercase tracking-wider text-cyan-200">One-time pairing code · expires in 5 minutes</div><div className="font-mono text-xs text-slate-100">{localPairingCode}</div><div className="mt-2 break-all text-[9px] text-slate-500">{"cd companion && python ai_agent_world_companion.py pair --server " + API + " --code " + localPairingCode + " --runtime auto"}</div></div>}
                  <select value={selectedLocalDeviceId} onChange={event => setSelectedLocalDeviceId(event.target.value)} aria-label="Select paired computer" className="mt-3 w-full rounded-lg border border-white/10 bg-[#101722] px-3 py-2 text-[10px] text-slate-200"><option value="">Select a paired computer</option>{localDevices.filter(device => !device.revoked && device.runtime_kinds.includes(localPairingRuntime)).map(device => <option key={device.id} value={device.id}>{device.name} · {device.connected ? "Online" : "Offline"}</option>)}</select><button type="button" disabled={connectionBusy || !selectedLocalDeviceId} onClick={() => { setConnectionProvider(localPairingRuntime === "ollama" ? "local-ollama" : "local-lm-studio"); void createProviderConnection(localPairingRuntime === "ollama" ? "local-ollama" : "local-lm-studio"); }} className="mt-2 rounded-lg bg-cyan-300 px-3 py-2 text-[10px] font-bold text-slate-950 disabled:opacity-40">{connectionBusy ? "Connecting…" : "Connect local models"}</button>{localDevices.filter(device => !device.revoked).map(device => <div key={device.id} className="mt-2 flex items-center justify-between gap-2 rounded-lg border border-white/[.06] px-3 py-2"><div className="min-w-0"><div className="truncate text-[10px] text-slate-200">{device.name}</div><div className="text-[9px] text-slate-500">{device.runtime_kinds.join(", ")} · {device.connected ? "Online" : "Offline"}</div></div><button type="button" disabled={localDeviceBusy} onClick={() => void revokeLocalDevice(device.id)} className="text-[9px] text-rose-200">Disconnect</button></div>)}
                </div>
                <div className="mt-3 border-t border-white/[.07] pt-3">
                  <div className="mb-2 text-[10px] font-semibold text-slate-300">Custom API endpoint</div>
                  <p className="mb-2 text-[9px] text-slate-500">For OpenAI-compatible gateways and third-party services you are authorized to use.</p>
                  <input value={connectionName} onChange={event => setConnectionName(event.target.value)} placeholder="Connection name" aria-label="Connection name" className="mb-2 w-full rounded-lg border border-white/10 bg-black/20 px-3 py-2.5 text-xs text-slate-200"/>
                  <input value={connectionEndpoint} onChange={event => setConnectionEndpoint(event.target.value)} placeholder="https://api.example.com/v1" aria-label="HTTPS API endpoint" autoComplete="url" className="mb-2 w-full rounded-lg border border-white/10 bg-black/20 px-3 py-2.5 text-xs text-slate-200"/>
                  <input type="password" value={connectionApiKey} onChange={event => { setConnectionApiKey(event.target.value); setProviderDetection(null); }} placeholder="Paste API key (optional)" aria-label="Custom API key" autoComplete="off" className="mb-2 w-full rounded-lg border border-white/10 bg-black/20 px-3 py-2.5 text-xs text-slate-200"/>
                  <div className="mb-2 flex flex-wrap items-center gap-2">
                    <button type="button" disabled={providerDetectionBusy || !connectionApiKey.trim()} onClick={() => void detectConnectionProvider()} className="rounded-lg border border-cyan-300/25 px-3 py-2 text-[10px] font-semibold text-cyan-200 disabled:opacity-40">{providerDetectionBusy ? "Detecting…" : "Detect provider automatically"}</button>
                    {providerDetection && <span className="text-[9px] text-emerald-300">{providerDetection.display_name} · {providerDetection.confidence} confidence</span>}
                  </div>
                  {providerDetection && <p className="mb-2 text-[9px] leading-relaxed text-slate-500">{providerDetection.message}</p>}
                  {connectionProvider === "openai-compatible" && <>
                    <label className="mb-1 block text-[9px] text-slate-500">API authentication</label>
                    <select value={connectionAuthMode} onChange={event => setConnectionAuthMode(event.target.value as "bearer" | "api-key-header" | "custom-header")} className="mb-2 w-full rounded-lg border border-white/10 bg-[#101722] px-3 py-2.5 text-xs text-slate-200"><option value="bearer">Bearer token</option><option value="api-key-header">x-api-key header</option><option value="custom-header">Custom header</option></select>
                    {connectionAuthMode === "custom-header" && <input value={connectionAuthHeaderName} onChange={event => setConnectionAuthHeaderName(event.target.value)} placeholder="X-Client-Token" aria-label="Custom authentication header" className="mb-2 w-full rounded-lg border border-white/10 bg-black/20 px-3 py-2.5 text-xs text-slate-200"/>}
                  </>}
                  <button type="button" disabled={connectionBusy || !connectionName.trim() || !connectionEndpoint.trim() || (connectionAuthMode === "custom-header" && !connectionAuthHeaderName.trim())} onClick={() => void createProviderConnection()} className="rounded-lg bg-cyan-300 px-3 py-2 text-[10px] font-bold text-slate-950 disabled:opacity-40">{connectionBusy ? "Connecting…" : "Connect and discover models"}</button>
                </div>
                {providerConnections.length > 0 && <div className="mt-3 space-y-2">{providerConnections.map(connection => <div key={connection.id} className={`flex items-center gap-2 rounded-lg border px-3 py-2 ${selectedConnectionId === connection.id ? "border-cyan-300/30 bg-cyan-300/[.06]" : "border-white/[.06] bg-black/10"}`}><div className="min-w-0 flex-1"><div className="truncate text-[10px] font-semibold text-slate-200">{connection.name}</div><div className="truncate text-[9px] text-slate-500">{connection.provider_id.toUpperCase()} · {connection.endpoint_url || "Local device"}</div></div><button type="button" disabled={connectionBusy} onClick={() => void selectProviderConnection(connection.id)} className="rounded-md border border-cyan-300/20 px-2 py-1 text-[9px] text-cyan-200 disabled:opacity-40">Use</button><button type="button" disabled={connectionBusy} onClick={() => void deleteProviderConnection(connection.id)} aria-label={`Delete ${connection.name}`} className="rounded-md border border-rose-300/20 px-2 py-1 text-[9px] text-rose-200 disabled:opacity-40">Delete</button></div>)}</div>}
              </details>
              <div className="mt-4 flex items-center justify-between rounded-xl border border-white/[.06] bg-white/[.02] px-3 py-3"><span className="text-[10px] text-slate-400">Connection status</span><span className={`text-[10px] ${modelState.connected ? "text-emerald-300" : "text-amber-300"}`}>{modelState.connected ? "Connected" : "Not connected"}</span></div>
              {modelState.message && <p className="mt-2 text-[10px] text-amber-300">{modelState.message}</p>}
              {modelState.models.length > 0 && <div className="mt-3"><div className="mb-2 text-[10px] font-semibold text-slate-300">{modelState.models.length} models found</div><div className="max-h-40 space-y-1 overflow-auto">{modelState.models.map(model => <button key={model.name} type="button" onClick={() => setSelectedModel(model.name)} className={`flex w-full items-center justify-between gap-2 rounded-lg px-3 py-2 text-left text-[10px] ${selectedModel === model.name ? "bg-cyan-300/10 text-cyan-100" : "text-slate-400 hover:bg-white/[.03]"}`}><span className="truncate">{model.name}</span><span className="shrink-0 text-slate-600">{model.parameter_size || model.size || ""}</span></button>)}</div></div>}
            </div>
          </div>
          <section id="usage-analytics" className="glass mt-5 scroll-mt-24 rounded-2xl p-5 md:p-6">
            <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
              <div><div className="mb-1 flex items-center gap-2"><Gauge size={17} className="text-cyan-300"/><h2 className="text-sm font-semibold">Resource & cost control</h2></div><p className="text-[10px] leading-relaxed text-slate-500">Owner-scoped usage from completed model calls and current agent runtime state.</p></div>
              <button type="button" onClick={() => void refresh()} className="rounded-lg border border-white/10 px-3 py-2 text-[10px] text-slate-300 hover:border-cyan-300/30"><RefreshCw className="mr-1 inline" size={12}/> Refresh metrics</button>
            </div>
            <div className="mb-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <div className="rounded-xl border border-white/[.07] bg-black/10 p-4"><div className="text-[9px] uppercase tracking-wider text-slate-500">Total tokens reported</div><div className="mt-2 font-display text-2xl font-semibold text-slate-100">{(usageStats?.model_usage?.total_tokens ?? 0).toLocaleString()}</div><div className="mt-1 text-[9px] text-slate-500">{usageStats?.model_usage?.reported_tasks ?? 0} completed calls with provider usage</div></div>
              <div className="rounded-xl border border-white/[.07] bg-black/10 p-4"><div className="text-[9px] uppercase tracking-wider text-slate-500">Input / output tokens</div><div className="mt-2 font-display text-xl font-semibold text-slate-100">{(usageStats?.model_usage?.prompt_tokens ?? 0).toLocaleString()} <span className="text-slate-600">/</span> {(usageStats?.model_usage?.completion_tokens ?? 0).toLocaleString()}</div><div className="mt-1 text-[9px] text-slate-500">Prompt tokens / completion tokens</div></div>
              <div className="rounded-xl border border-white/[.07] bg-black/10 p-4"><div className="text-[9px] uppercase tracking-wider text-slate-500">Estimated model cost</div><div className="mt-2 font-display text-2xl font-semibold text-slate-100">{usageStats?.cost_estimate_usd == null ? "Not available" : "$" + usageStats.cost_estimate_usd.toFixed(6)}</div><div className="mt-1 text-[9px] text-slate-500">{usageStats?.cost_estimate_status === "estimated_from_configured_provider_rates" ? "Estimate from configured model rates" : usageStats?.cost_estimate_status === "pricing_missing_for_one_or_more_models" ? "Missing rates for one or more models" : usageStats?.cost_estimate_status === "pricing_configuration_invalid" ? "Pricing configuration needs correction" : "Operator pricing rates not configured"}</div></div>
              <div className="rounded-xl border border-white/[.07] bg-black/10 p-4"><div className="text-[9px] uppercase tracking-wider text-slate-500">Agents / active tasks</div><div className="mt-2 font-display text-2xl font-semibold text-slate-100">{agents.filter(agent => agent.status === "running").length} <span className="text-slate-600">/</span> {usageStats?.active_tasks ?? 0}</div><div className="mt-1 text-[9px] text-slate-500">Running agents / queued or running tasks</div></div>
            </div>
            <div className="grid gap-5 xl:grid-cols-[1.05fr_1fr]">
              <div className="rounded-xl border border-white/[.07] bg-black/10 p-4">
                <div className="mb-3 flex items-center justify-between"><div className="text-[11px] font-semibold text-slate-200">Consumption by model</div><span className="text-[9px] text-slate-500">Provider-reported</span></div>
                {Object.entries(usageStats?.model_usage?.by_model ?? {}).length === 0 ? <p className="rounded-lg border border-dashed border-white/10 px-3 py-5 text-center text-[10px] text-slate-500">No provider token usage has been reported yet. Completed supported model calls will appear here.</p> : <div className="space-y-3">{Object.entries(usageStats?.model_usage?.by_model ?? {}).sort((a,b) => b[1].total_tokens-a[1].total_tokens).map(([key,bucket]) => {
                  const max = Math.max(1,...Object.values(usageStats?.model_usage?.by_model ?? {}).map(item=>item.total_tokens));
                  return <div key={key}><div className="mb-1 flex flex-wrap items-center justify-between gap-2"><span className="min-w-0 truncate text-[10px] text-slate-300">{key}</span><span className="text-[10px] tabular-nums text-slate-200">{bucket.total_tokens.toLocaleString()} tokens</span></div><div className="h-1.5 overflow-hidden rounded-full bg-white/[.06]"><div className="h-full rounded-full bg-cyan-300" style={{width:(bucket.total_tokens/max*100)+"%"}}/></div><div className="mt-1 text-[9px] text-slate-600">{bucket.tasks} calls · {bucket.prompt_tokens.toLocaleString()} input · {bucket.completion_tokens.toLocaleString()} output</div></div>;
                })}</div>}
              </div>
              <div className="rounded-xl border border-white/[.07] bg-black/10 p-4"><div className="mb-3 flex items-center justify-between"><div className="text-[11px] font-semibold text-slate-200">Agent resource status</div><span className="text-[9px] text-slate-500">{agents.length} agents</span></div>
                {agents.length === 0 ? <p className="text-[10px] text-slate-500">No agents configured.</p> : <div className="space-y-2">{agents.map(agent => <div key={agent.id} className="flex items-center gap-3 rounded-lg border border-white/[.05] px-3 py-2"><span className={"h-2 w-2 shrink-0 rounded-full " + (agent.status === "running" ? "bg-emerald-300" : agent.status === "stopped" ? "bg-slate-600" : "bg-amber-300")}/><div className="min-w-0 flex-1"><div className="truncate text-[10px] text-slate-200">{agent.name}</div><div className="truncate text-[9px] text-slate-600">{agent.model_provider} · {agent.model_name || "No model selected"}</div></div><span className="text-[9px] capitalize text-slate-400">{agent.status}</span></div>)}</div>}
              </div>
            </div>
            <div className="mt-5 grid gap-5 xl:grid-cols-2">
              <div className="rounded-xl border border-white/[.07] bg-black/10 p-4">
                <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
                  <div><div className="text-[11px] font-semibold text-slate-200">Usage over time</div><div className="mt-1 text-[9px] text-slate-500">UTC daily totals · provider-reported tokens</div></div>
                  <select aria-label="Analytics period" value={analyticsDays} onChange={event => { const next = Number(event.target.value); setAnalyticsDays(next); void request<UsageAnalytics>("/api/v1/usage/analytics?days=" + next).then(setUsageAnalytics).catch(e => setError(e instanceof Error ? e.message : "Could not load analytics.")); }} className="rounded-lg border border-white/10 bg-slate-950 px-2 py-1.5 text-[10px] text-slate-300"><option value={7}>7 days</option><option value={30}>30 days</option><option value={90}>90 days</option></select>
                </div>
                {!usageAnalytics?.daily?.length ? <p className="py-8 text-center text-[10px] text-slate-500">No daily usage data available.</p> : <div className="flex h-32 items-end gap-1">
                  {usageAnalytics.daily.map((point,index) => { const peak = Math.max(1,...usageAnalytics.daily.map(item => item.total_tokens)); const height = point.total_tokens ? Math.max(4,point.total_tokens/peak*100) : 2; return <div key={point.date} title={point.date + ": " + point.total_tokens.toLocaleString() + " tokens"} className="group flex min-w-0 flex-1 flex-col items-center justify-end gap-1"><div className="w-full rounded-t-sm bg-cyan-300/80 transition hover:bg-cyan-200" style={{height:height+"%"}}/><span className="hidden text-[7px] text-slate-600 sm:block">{index % Math.max(1,Math.ceil(usageAnalytics.daily.length/7)) === 0 ? point.date.slice(5) : ""}</span></div>; })}
                </div>}
                <div className="mt-3 flex items-center justify-between border-t border-white/[.05] pt-3 text-[9px] text-slate-500"><span>{usageAnalytics?.from ?? "—"} to {usageAnalytics?.to ?? "—"}</span><span>{(usageAnalytics?.daily ?? []).reduce((sum,item)=>sum+item.total_tokens,0).toLocaleString()} tokens</span></div>
                <p className="mt-2 text-[8px] leading-relaxed text-slate-600">Dates use task creation day (UTC). Only provider-reported token counts are included; missing counts are not estimated.</p>
              </div>
              <div className="rounded-xl border border-white/[.07] bg-black/10 p-4">
                <div className="mb-3 flex items-center justify-between"><div className="text-[11px] font-semibold text-slate-200">AI employee efficiency</div><span className="text-[9px] text-slate-500">{usageAnalytics?.agents.length ?? 0} employees with tasks in period</span></div>
                {!usageAnalytics?.agents.length ? <p className="py-8 text-center text-[10px] text-slate-500">No employee task history in this period.</p> : <div className="space-y-3">{usageAnalytics.agents.map(employee => <div key={employee.agent_id} className="rounded-lg border border-white/[.05] p-3"><div className="mb-2 flex items-center justify-between gap-2"><span className="truncate text-[10px] font-medium text-slate-200">{employee.agent_name}</span><span className="text-[9px] text-slate-400">{employee.success_rate == null ? "—" : employee.success_rate + "% success"}</span></div><div className="grid grid-cols-3 gap-2"><div><div className="text-[8px] text-slate-600">Tasks</div><div className="text-[11px] text-slate-300">{employee.tasks}</div></div><div><div className="text-[8px] text-slate-600">Tokens</div><div className="text-[11px] text-slate-300">{employee.total_tokens.toLocaleString()}</div></div><div><div className="text-[8px] text-slate-600">Est. cost</div><div className="text-[11px] text-slate-300">{employee.cost_estimate_usd == null ? "N/A" : "$"+employee.cost_estimate_usd.toFixed(6)}</div></div></div><div className="mt-2 h-1 overflow-hidden rounded-full bg-white/[.06]"><div className="h-full rounded-full bg-emerald-300/80" style={{width:Math.min(100,employee.success_rate ?? 0)+"%"}}/></div><div className="mt-1 text-[8px] text-slate-600">{employee.completed_tasks} completed · {employee.failed_tasks} failed · {employee.blocked_tasks} blocked · {employee.cancelled_tasks} cancelled · {employee.reported_tasks} metered</div></div>)}</div>}
              </div>
            </div>
            <div className="mt-5 rounded-xl border border-white/[.07] bg-black/10 p-4">
              <div className="mb-3 flex items-center justify-between"><div className="text-[11px] font-semibold text-slate-200">Model usage history</div><span className="text-[9px] text-slate-500">Latest 20 reported calls</span></div>
              {(usageStats?.model_usage?.recent_usage ?? []).length === 0 ? <p className="text-[10px] text-slate-500">No completed calls with provider-reported token usage yet.</p> : <div className="overflow-x-auto"><table className="w-full min-w-[560px] text-left"><thead><tr className="border-b border-white/[.06] text-[8px] uppercase tracking-wider text-slate-600"><th className="pb-2 pr-3 font-medium">Run</th><th className="pb-2 pr-3 font-medium">Model</th><th className="pb-2 pr-3 text-right font-medium">Input</th><th className="pb-2 pr-3 text-right font-medium">Output</th><th className="pb-2 text-right font-medium">Total</th></tr></thead><tbody>{usageStats?.model_usage?.recent_usage?.map(item => <tr key={item.task_id} className="border-b border-white/[.04] last:border-0"><td className="max-w-[230px] py-2 pr-3"><div className="truncate text-[9px] text-slate-200">{item.instruction}</div><div className="mt-1 text-[8px] text-slate-600">{new Date(item.created_at).toLocaleString()} · {item.status}</div></td><td className="py-2 pr-3"><div className="text-[9px] text-slate-300">{item.model}</div><div className="text-[8px] text-slate-600">{item.provider}</div></td><td className="py-2 pr-3 text-right text-[9px] tabular-nums text-slate-400">{item.prompt_tokens.toLocaleString()}</td><td className="py-2 pr-3 text-right text-[9px] tabular-nums text-slate-400">{item.completion_tokens.toLocaleString()}</td><td className="py-2 text-right text-[9px] tabular-nums text-slate-200">{item.total_tokens.toLocaleString()}</td></tr>)}</tbody></table></div>}
            </div>
            <p className="mt-3 text-[9px] leading-relaxed text-slate-600">Token totals include only provider-reported usage. Cost is an estimate, not an invoice, and remains unavailable until the operator configures current rates for every model in use. Run units are separate execution quotas. Daily usage and per-agent attribution are shown for the selected period; task dates are based on creation timestamps.</p>
          </section>

          <div id="agent-task-composer" className="glass mt-5 scroll-mt-24 rounded-2xl p-5">
            <div className="mb-4 flex items-center gap-2"><Zap size={16} className="text-cyan-300"/><div><div className="text-sm font-semibold">Run an agent task</div><div className="mt-1 text-[10px] text-slate-500">Send a real prompt to the model selected for this agent.</div></div></div>
            <form onSubmit={runTask} className="grid gap-3 md:grid-cols-[190px_1fr_auto]">
              <select aria-label="Select agent" required value={taskTarget} onChange={event => setTaskTarget(event.target.value)} className="rounded-xl border border-white/10 bg-[#101722] px-3 py-3 text-xs text-slate-200 outline-none focus:border-cyan-300/40"><option value="">Select agent</option>{agents.map(agent => <option key={agent.id} value={agent.id}>{agent.name} · {agent.model_name || "No model"}</option>)}</select>
              <input aria-label="Task instruction" required maxLength={2000} value={taskPrompt} onChange={event => setTaskPrompt(event.target.value)} placeholder="Describe what the agent should do…" className="min-w-0 rounded-xl border border-white/10 bg-black/20 px-4 py-3 text-xs outline-none focus:border-cyan-300/40"/>
              <button disabled={taskBusy || !agents.length} className="rounded-xl bg-cyan-300 px-5 py-3 text-xs font-bold text-slate-950 disabled:opacity-50">{taskBusy ? "Running…" : "Run task"}</button>
            </form>
            {taskResult && <div className="mt-4 rounded-xl border border-white/[.08] bg-black/20 p-4"><div className="mb-2 flex items-center justify-between gap-3"><div className={`text-[10px] font-semibold uppercase tracking-wider ${taskResult.status === "completed" ? "text-emerald-300" : taskResult.status === "blocked" || taskResult.status === "cancelled" ? "text-amber-300" : taskResult.status === "running" || taskResult.status === "queued" ? "text-cyan-300" : "text-rose-300"}`}>Task {taskResult.status}</div>{(taskResult.status === "running" || taskResult.status === "queued") && <button type="button" onClick={() => void cancelTask()} className="rounded-lg border border-rose-300/20 px-3 py-1.5 text-[10px] text-rose-200 hover:bg-rose-300/10">Cancel task</button>}</div><p className="whitespace-pre-wrap text-xs leading-relaxed text-slate-300">{taskResult.output}</p></div>}
            <div className="mt-5 border-t border-white/[.07] pt-4">
              <div className="mb-3 flex items-center justify-between"><div><div className="text-xs font-semibold">Task history</div><div className="mt-1 text-[10px] text-slate-500">Latest 20 runs for the selected agent</div></div><span className="text-[10px] text-slate-500">{taskHistory.length} records</span></div>
              {historyLoading ? <div className="py-4 text-center text-[10px] text-slate-500">Loading task history…</div> : taskHistory.length === 0 ? <div className="rounded-xl border border-dashed border-white/10 px-4 py-5 text-center text-[10px] text-slate-500">No saved tasks for this agent yet.</div> : <div className="max-h-72 space-y-2 overflow-y-auto pr-1">{taskHistory.map(item => <div key={item.id} className="rounded-xl border border-white/[.07] bg-black/15 p-3"><div className="mb-2 flex items-center justify-between gap-3"><span className="min-w-0 truncate text-[11px] text-slate-200">{item.instruction}</span><span className={`shrink-0 text-[9px] uppercase tracking-wider ${item.status === "completed" ? "text-emerald-300" : item.status === "blocked" ? "text-amber-300" : "text-rose-300"}`}>{item.status}</span></div><p className="whitespace-pre-wrap text-[10px] leading-relaxed text-slate-500">{item.output}</p><div className="mt-2 text-[9px] text-slate-600">{new Date(item.created_at).toLocaleString()}</div></div>)}</div>}
            </div>
            {!modelState.connected && <p className="mt-3 text-[10px] text-amber-300">Tasks require the API backend to reach the selected model provider.</p>}
          </div>

          <AgentChat agent={selectedAgent} />

          <div className="glass mt-5 rounded-2xl p-5">
            <div className="mb-4 flex items-center justify-between"><div><div className="text-sm font-semibold">Agent activity stream</div><div className="mt-1 text-[10px] text-slate-500">PERSISTED EVENTS · LATEST 20</div></div><button onClick={() => void refresh()} className="text-[10px] text-cyan-300">Refresh</button></div>
            {activityLoading ? <div className="py-4 text-center text-[10px] text-slate-500">Loading activity…</div> : activityEvents.length === 0 ? <div className="rounded-xl border border-dashed border-white/10 px-4 py-5 text-center text-[10px] text-slate-500">No agent events yet. Create an agent or run a task to begin the activity stream.</div> : <div className="max-h-72 space-y-2 overflow-y-auto pr-1">{activityEvents.map(event => <div key={event.id} className="flex gap-3 rounded-xl border border-white/[.07] bg-black/15 p-3"><div className="mt-1 h-2 w-2 shrink-0 rounded-full bg-cyan-300"/><div className="min-w-0 flex-1"><div className="flex flex-wrap items-center justify-between gap-2"><span className="text-[10px] font-semibold text-slate-200">{event.title}</span><span className="text-[9px] text-slate-600">{new Date(event.created_at).toLocaleString()}</span></div>{event.detail && <p className="mt-1 text-[10px] leading-relaxed text-slate-500">{event.detail}</p>}<div className="mt-1 text-[9px] uppercase tracking-wider text-cyan-300/70">{event.event_type}</div></div></div>)}</div>}
          </div>

          <div className="glass mt-5 rounded-2xl p-5">
            <div className="mb-4 flex items-center gap-2"><BrainCircuit size={16} className="text-cyan-300"/><div><div className="text-sm font-semibold">Agent memory</div><div className="mt-1 text-[10px] text-slate-500">Save facts, notes and experiences for the selected agent. Saved items are included as reference context in future tasks.</div></div></div>
            {!taskTarget ? <div className="text-[10px] text-slate-500">Create an agent to start building its memory.</div> : <form onSubmit={saveMemory} className="grid gap-3 md:grid-cols-[150px_1fr_auto]">
              <select aria-label="Memory type" value={memoryKind} onChange={event => setMemoryKind(event.target.value as MemoryItem["kind"])} className="rounded-xl border border-white/10 bg-[#101722] px-3 py-3 text-xs text-slate-200"><option value="note">Note</option><option value="fact">Fact</option><option value="experience">Experience</option></select>
              <input required maxLength={4000} value={memoryDraft} onChange={event => setMemoryDraft(event.target.value)} placeholder="Add something this agent should remember…" className="min-w-0 rounded-xl border border-white/10 bg-black/20 px-4 py-3 text-xs outline-none focus:border-cyan-300/40"/>
              <button disabled={memoryBusy || !memoryDraft.trim()} className="rounded-xl border border-cyan-300/20 bg-cyan-300/10 px-4 py-3 text-xs font-semibold text-cyan-200 disabled:opacity-50">{memoryBusy ? "Saving…" : "Save memory"}</button>
            </form>}
            <div className="mt-4 border-t border-white/[.07] pt-4">
              <div className="mb-3 flex items-center justify-between"><div className="text-xs font-semibold">Saved memory</div><span className="text-[10px] text-slate-500">{agentMemories.length} items</span></div>
              {memoryLoading ? <div className="py-4 text-center text-[10px] text-slate-500">Loading memory…</div> : agentMemories.length === 0 ? <div className="rounded-xl border border-dashed border-white/10 px-4 py-5 text-center text-[10px] text-slate-500">No memory saved for this agent yet.</div> : <div className="max-h-64 space-y-2 overflow-y-auto pr-1">{agentMemories.map(item => <div key={item.id} className="rounded-xl border border-white/[.07] bg-black/15 p-3"><div className="mb-1 flex items-center justify-between"><span className="text-[9px] uppercase tracking-wider text-cyan-300">{item.kind}</span><div className="flex items-center gap-2"><span className="text-[9px] text-slate-600">{new Date(item.created_at).toLocaleString()}</span><button type="button" aria-label="Delete memory item" title="Delete memory item" disabled={memoryBusy} onClick={() => void deleteMemory(item)} className="rounded-md p-1 text-slate-500 hover:bg-rose-400/10 hover:text-rose-300 disabled:opacity-40"><Trash2 size={12}/></button></div></div><p className="whitespace-pre-wrap text-[10px] leading-relaxed text-slate-400">{item.content}</p></div>)}</div>}
            </div>
          </div>


          <div id="agent-files" className="glass mt-5 scroll-mt-24 rounded-2xl p-5">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2"><FileText size={17} className="text-cyan-300"/><div><div className="text-sm font-semibold">Agent file workspace</div><div className="mt-1 text-[10px] text-slate-500">Read and write UTF-8 files inside the selected agent's private sandbox.</div></div></div>
              <span className="rounded-full border border-cyan-300/15 bg-cyan-300/[.05] px-3 py-1 text-[9px] tracking-wider text-cyan-200">PRIVATE WORKSPACE</span>
            </div>
            {!taskTarget ? <div className="rounded-xl border border-dashed border-white/10 px-4 py-5 text-center text-[10px] text-slate-500">Create or select an agent to access its private files.</div> : <>
              <div className="mb-3 grid gap-2 sm:grid-cols-[1fr_auto]">
                <input aria-label="Relative file path" maxLength={500} value={filePath} onChange={event => { setFilePath(event.target.value); setPendingFileApproval(null); }} placeholder="Relative path, e.g. notes/brief.txt" className="min-w-0 rounded-xl border border-white/10 bg-black/20 px-4 py-3 text-xs outline-none focus:border-cyan-300/40"/>
                <button type="button" onClick={() => void readAgentFile()} disabled={fileBusy || !fileReadEnabled || !filePath.trim()} className="flex items-center justify-center gap-2 rounded-xl border border-white/10 px-4 py-3 text-xs text-slate-200 disabled:opacity-40"><Eye size={14}/>{fileBusy ? "Loading…" : "Load file"}</button>
              </div>
              <textarea aria-label="File content" maxLength={4000} rows={7} value={fileContent} onChange={event => { setFileContent(event.target.value); setPendingFileApproval(null); }} placeholder="File content appears here after loading, or enter new content to create a file…" className="w-full resize-y rounded-xl border border-white/10 bg-black/20 px-4 py-3 font-mono text-[11px] leading-relaxed text-slate-200 outline-none focus:border-cyan-300/40"/>
              <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                <span className="text-[9px] text-slate-500">{fileContent.length.toLocaleString()} / 4,000 characters · UTF-8 text only</span>
                <button type="button" onClick={() => void prepareFileWrite()} disabled={fileApprovalBusy || !fileWriteEnabled || !filePath.trim() || !fileContent.trim() || fileContent.length > 4000} className="flex items-center gap-2 rounded-xl bg-cyan-300 px-4 py-2.5 text-xs font-bold text-slate-950 disabled:opacity-40"><FileCheck2 size={14}/>{fileApprovalBusy ? "Preparing…" : "Prepare write approval"}</button>
              </div>
              {!fileReadEnabled && <p className="mt-3 text-[10px] text-amber-300">File reading is not enabled in the saved policy. Enable it and save the policy below.</p>}
              {!fileWriteEnabled && <p className="mt-1 text-[10px] text-amber-300">File writing is not enabled in the saved policy. Enable it and save the policy below.</p>}
              <p className="mt-3 text-[9px] leading-relaxed text-slate-600">Enter a relative path manually. Directory browsing and binary files are not supported yet. A write request expires after five minutes and must be confirmed separately.</p>
              {pendingFileApproval && <div className="mt-4 rounded-xl border border-amber-300/20 bg-amber-300/[.04] p-4">
                <div className="mb-3 flex items-center justify-between gap-3"><div className="flex items-center gap-2 text-xs font-semibold text-amber-200"><LockKeyhole size={14}/> Review file write</div><span className="text-[9px] uppercase tracking-wider text-amber-200/70">{pendingFileApproval.status}</span></div>
                <div className="grid gap-2 text-[10px] sm:grid-cols-2"><div><span className="text-slate-500">Target path</span><div className="mt-1 break-all font-mono text-slate-200">{pendingFileApproval.target}</div></div><div><span className="text-slate-500">Exact content</span><div className="mt-1 text-slate-200">{pendingFileApproval.payload_preview.length} characters · approval expires {new Date(pendingFileApproval.expires_at).toLocaleTimeString()}</div></div></div>
                <pre className="mt-3 max-h-40 overflow-auto whitespace-pre-wrap break-words rounded-lg border border-white/[.07] bg-black/30 p-3 font-mono text-[10px] leading-relaxed text-slate-300">{pendingFileApproval.payload_preview}</pre>
                <div className="mt-3 flex flex-wrap gap-2"><button type="button" onClick={() => void confirmFileWrite()} disabled={fileApprovalBusy || !["pending","approved"].includes(pendingFileApproval.status)} className="rounded-lg bg-amber-300 px-4 py-2 text-[10px] font-bold text-slate-950 disabled:opacity-40">{fileApprovalBusy ? "Working…" : "Confirm & write file"}</button><button type="button" onClick={() => setPendingFileApproval(null)} disabled={fileApprovalBusy} className="rounded-lg border border-white/10 px-4 py-2 text-[10px] text-slate-400 disabled:opacity-40">Dismiss</button></div>
                <p className="mt-2 text-[9px] text-slate-500">Confirm only if both the path and content above are exactly what you intend. Dismissing hides this request; an unconfirmed approval expires automatically.</p>
              </div>}
            </>}
          </div>

          <div className="glass mt-5 rounded-2xl p-5">
            <div className="mb-4 flex items-center gap-2"><ShieldCheck size={16} className="text-cyan-300"/><div><div className="text-sm font-semibold">Agent permission policy</div><div className="mt-1 text-[10px] text-slate-500">Control which capabilities are enabled for this agent. File access is confined to its private workspace.</div></div></div>
            {!taskTarget ? <div className="text-[10px] text-slate-500">Select an agent to manage its permissions.</div> : <div className="grid gap-3 sm:grid-cols-2">
              {([
                ["browser_access", "Browser access", "Read web pages and browse approved sites."],
                ["file_read", "Read files", "Read UTF-8 text files inside this agent's private workspace."],
                ["file_write", "Write files", "Write UTF-8 text files in this private workspace after your confirmation."],
                ["external_api", "External APIs", "Connect to explicitly configured services."],
                ["scheduled_automation", "Scheduled automation", "Run tasks on a schedule when a scheduler is available."],
              ] as const).map(([key, title, detail]) => <label key={key} className="flex cursor-pointer items-start gap-3 rounded-xl border border-white/[.08] bg-black/10 p-3">
                <input type="checkbox" checked={permissionDraft[key]} disabled={permissionBusy} onChange={event => setPermissionDraft(current => ({...current, [key]: event.target.checked}))} className="mt-0.5 accent-cyan-300"/>
                <span><span className="block text-xs font-semibold text-slate-200">{title}</span><span className="mt-1 block text-[10px] leading-relaxed text-slate-500">{detail}</span></span>
              </label>)}
              <div className="rounded-xl border border-emerald-300/15 bg-emerald-300/[.04] p-3 sm:col-span-2"><div className="flex items-center gap-2 text-xs font-semibold text-emerald-200"><LockKeyhole size={13}/> Confirmation is always required</div><p className="mt-1 text-[10px] leading-relaxed text-slate-500">Important external actions cannot be configured to bypass owner confirmation.</p></div>
              <div className="flex flex-wrap items-center justify-between gap-3 sm:col-span-2"><span className="text-[9px] text-slate-600">File read/write are active in the private sandbox; browser, external API and scheduler tools are not yet implemented.</span><button type="button" onClick={() => void savePermissions()} disabled={permissionBusy} className="rounded-xl border border-cyan-300/20 bg-cyan-300/10 px-4 py-2.5 text-xs font-semibold text-cyan-200 disabled:opacity-50">{permissionBusy ? "Saving…" : "Save permission policy"}</button></div>
            </div>}
          </div>

          {companyAccess && <div id="flagship-company" className="glass mt-5 scroll-mt-24 rounded-2xl p-5">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2"><Building2 size={17} className="text-cyan-300"/><div><div className="text-sm font-semibold">Flagship AI company</div><div className="mt-1 text-[10px] text-slate-500">ONE OWNER-OPERATED COMPANY · FIXED EMPLOYEE ROLES</div></div></div>
              <span className="rounded-full border border-emerald-300/15 bg-emerald-300/[.04] px-3 py-1 text-[9px] tracking-wider text-emerald-200">PRIVATE OWNER CONTROL</span>
            </div>
            <p className="mb-4 max-w-3xl text-[11px] leading-relaxed text-slate-500">Assign your existing AI agents to the company’s five real job roles. This is the roster for the project’s single flagship company, not a company-creation feature.</p>
            <div className="grid gap-3 lg:grid-cols-2">
              {companyRoles.map(companyRole => <div key={companyRole.role_id} className="rounded-xl border border-white/[.08] bg-black/10 p-4">
                <div className="mb-2 flex items-center justify-between gap-3"><div className="text-xs font-semibold text-slate-200">{companyRole.title}</div><span className="text-[9px] uppercase tracking-wider text-cyan-300">{companyRole.role_id}</span></div>
                <p className="mb-3 text-[10px] leading-relaxed text-slate-500">{companyRole.mission}</p>
                <label className="mb-2 block text-[9px] uppercase tracking-widest text-slate-500">Assigned employee</label>
                <select aria-label={`Employee for ${companyRole.title}`} disabled={Boolean(companyBusy)} value={companyRole.agent_id || ""} onChange={event => void assignCompanyRole(companyRole.role_id, event.target.value)} className="w-full rounded-lg border border-white/10 bg-[#101722] px-3 py-2.5 text-[10px] text-slate-200">
                  <option value="">Unassigned</option>
                  {agents.map(agent => { const occupied = companyRoles.some(item => item.agent_id === agent.id && item.role_id !== companyRole.role_id); return <option key={agent.id} value={agent.id} disabled={occupied}>{agent.name}{occupied ? " · already assigned" : ""}</option>; })}
                </select>
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-[9px] text-slate-500">
                  <span>{companyRole.agent_name ? `Employee status: ${companyRole.agent_status}` : "No employee assigned"}</span>
                  {companyBusy === companyRole.role_id && <span className="text-cyan-300">Saving…</span>}
                </div>
                <details className="mt-3 border-t border-white/[.06] pt-3">
                  <summary className="cursor-pointer text-[9px] text-cyan-300">Role responsibilities and outputs</summary>
                  <ul className="mt-2 list-disc space-y-1 pl-4 text-[9px] leading-relaxed text-slate-500">{companyRole.responsibilities.map(item => <li key={item}>{item}</li>)}</ul>
                  <div className="mt-2 text-[9px] text-slate-400">Outputs: {companyRole.expected_outputs.join(" · ")}</div>
                  <div className="mt-2 text-[9px] leading-relaxed text-amber-200/70">Escalates: {companyRole.escalation_rules.join(" ")}</div>
                </details>
              </div>)}
            </div>
            <div className="mt-5 border-t border-white/[.06] pt-5">
              <div className="mb-3"><div className="text-xs font-semibold text-slate-200">Add a project to the company queue</div><p className="mt-1 text-[10px] leading-relaxed text-slate-500">The project is saved first, then the background worker runs the coordinator-led team workflow. You can follow its status here; final acceptance stays with you.</p></div>
              <form onSubmit={runFlagshipCompanyTask} className="grid gap-3">
                <textarea required minLength={1} maxLength={2000} value={companyTaskDraft} onChange={event => { companyTaskIdempotencyKey.current = null; setCompanyTaskDraft(event.target.value); }} placeholder="Describe a real project or task for the company…" className="min-h-24 w-full resize-y rounded-xl border border-white/10 bg-black/20 px-4 py-3 text-xs leading-relaxed outline-none focus:border-cyan-300/40"/>
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <span className="text-[9px] text-slate-500">{companyRoles.filter(item => item.agent_id).length}/5 employees assigned · every employee needs a connected model</span>
                  <button disabled={companyTaskBusy || companyRoles.length !== 5 || companyRoles.some(item => !item.agent_id || !agents.find(agent => agent.id === item.agent_id)?.model_name || agents.find(agent => agent.id === item.agent_id)?.status === "stopped")} className="rounded-xl bg-cyan-300 px-5 py-3 text-xs font-bold text-slate-950 disabled:opacity-50">{companyTaskBusy ? "Submitting…" : "Queue company project"}</button>
                </div>
              </form>
              <p className="mt-2 text-[9px] leading-relaxed text-slate-500">Execution requires the backend company worker to be enabled. Queued projects can be cancelled before execution. Running projects can be stopped; an already-started model request may finish, but later employee stages are cancelled.</p>
              <div className="mt-6 border-t border-white/[.06] pt-5">
                <div className="mb-3 flex items-center justify-between gap-3">
                  <div className="text-xs font-semibold text-slate-200">Durable work queue</div>
                  <span className="text-[9px] text-slate-500">{companyQueueProjects.length} recent projects</span>
                </div>
                <div className="mb-3 text-[9px] text-slate-500">
                  {companyQueueWorkerStatus?.running ? "Background worker active." : companyQueueWorkerStatus?.enabled ? "Worker enabled but not running." : "Backend worker disabled; projects remain queued."}
                </div>
                {companyQueueProjects.map(project => (
                  <div key={project.id} className="mb-2 rounded-xl border border-white/[.08] bg-black/10 p-3">
                    <div className="text-xs text-slate-200">{project.instruction}</div>
                    <div className="mt-2 text-[9px] uppercase text-slate-400">{project.status} · attempt {project.attempt} · revisions {project.revision_count}/3</div>
                    {project.stages.map(stage => (
                      <div key={stage.id} className="mt-1 rounded-lg border border-white/[.04] px-2 py-1">
                        <div className="flex items-center justify-between gap-2 text-[9px] text-slate-500">
                          <span>{stage.sequence}. {companyQueueStageLabel(stage.role_id)}</span>
                          <span className={stage.status === "completed" ? "text-emerald-300" : stage.status === "running" ? "text-cyan-300" : stage.status === "failed" || stage.status === "blocked" ? "text-amber-300" : "text-slate-500"}>{stage.status}</span>
                        </div>
                        {stage.error_summary && <p className="mt-1 text-[9px] text-amber-300">{stage.error_summary}</p>}
                        {stage.output && <details className="mt-1">
                          <summary className="cursor-pointer text-[9px] text-cyan-300">Inspect saved employee output</summary>
                          <p className="mt-2 whitespace-pre-wrap text-[10px] leading-relaxed text-slate-300">{companyQueueStageOutput(stage)}</p>
                        </details>}
                      </div>
                    ))}
                    {companyQueueResult(project)?.collaboration && <details className="mt-3">
                      <summary className="cursor-pointer text-[9px] text-cyan-300">View company deliverable</summary>
                      <p className="mt-2 whitespace-pre-wrap text-[10px] leading-relaxed text-slate-300">{companyQueueResult(project)?.collaboration?.output}</p>
                    </details>}
                    {companyQueueResult(project)?.review && <details className="mt-2">
                      <summary className="cursor-pointer text-[9px] text-cyan-300">View independent quality review</summary>
                      <p className="mt-2 whitespace-pre-wrap text-[10px] leading-relaxed text-slate-300">{companyQueueResult(project)?.review?.output}</p>
                    </details>}
                    {(project.status === "queued" || project.status === "running") && <div className="mt-2">
                      <button type="button" disabled={Boolean(companyDecisionBusy)} onClick={() => void cancelQueuedCompanyProject(project.id)} className="rounded-lg border border-rose-300/20 px-3 py-2 text-[9px] text-rose-200 disabled:opacity-50">
                        {project.status === "running" ? "Stop project" : "Cancel before execution"}
                      </button>
                      {project.status === "running" && <p className="mt-1 text-[9px] text-slate-500">The active model request may finish; later employee stages will not start.</p>}
                    </div>}
                    {project.status === "completed" && project.decision === "pending" && <div className="mt-3 border-t border-white/[.06] pt-3">
                      <div className="mb-2 text-[9px] text-slate-500">Revision attempts: {project.revision_count}/3</div>
                      <textarea maxLength={1000} value={companyDecisionNotes[project.id] ?? project.owner_note ?? ""} onChange={event => setCompanyDecisionNotes(current => ({ ...current, [project.id]: event.target.value }))} placeholder="Optional decision note; use at least 20 characters to request a revision." className="min-h-12 w-full rounded-lg border border-white/10 bg-black/20 px-3 py-2 text-[10px] text-slate-200"/>
                      <div className="mt-2 flex flex-wrap gap-2">
                        <button type="button" disabled={Boolean(companyDecisionBusy)} onClick={() => void decideQueuedCompanyProject(project.id, "accepted")} className="rounded-lg bg-emerald-300 px-3 py-2 text-[9px] font-bold text-slate-950 disabled:opacity-50">Accept</button>
                        <button type="button" disabled={Boolean(companyDecisionBusy)} onClick={() => void decideQueuedCompanyProject(project.id, "rejected")} className="rounded-lg border border-rose-300/20 px-3 py-2 text-[9px] text-rose-200 disabled:opacity-50">Reject</button>
                        <button type="button" disabled={Boolean(companyDecisionBusy) || project.revision_count >= 3 || (companyDecisionNotes[project.id] ?? project.owner_note ?? "").trim().length < 20} onClick={() => void decideQueuedCompanyProject(project.id, "revision_requested")} className="rounded-lg border border-amber-300/20 px-3 py-2 text-[9px] text-amber-200 disabled:opacity-50">Request revision</button>
                      </div>
                    </div>}
                    {(project.status === "blocked" || project.status === "failed") && <div className="mt-2">
                      <textarea maxLength={1000} value={companyDecisionNotes[project.id] || ""} onChange={event => setCompanyDecisionNotes(current => ({ ...current, [project.id]: event.target.value }))} placeholder="Review note (at least 20 characters)" className="min-h-12 w-full rounded-lg border border-white/10 bg-black/20 px-3 py-2 text-[10px] text-slate-200"/>
                      <button type="button" disabled={Boolean(companyDecisionBusy) || (companyDecisionNotes[project.id] || "").trim().length < 20} onClick={() => void retryQueuedCompanyProject(project.id)} className="mt-2 rounded-lg border border-amber-300/20 px-3 py-2 text-[9px] text-amber-200 disabled:opacity-50">Retry after review</button>
                    </div>}
                  </div>
                ))}
              </div>
              <div className="mt-6 border-t border-white/[.06] pt-5">
                <div className="mb-3 flex items-center justify-between gap-3"><div className="text-xs font-semibold text-slate-200">Company project history</div><span className="text-[9px] text-slate-500">{companyProjects.length} saved projects</span></div>
                {companyProjects.length === 0 ? <p className="rounded-xl border border-dashed border-white/10 px-4 py-5 text-center text-[10px] text-slate-500">Completed company projects will appear here with their review and your final decision.</p> : <div className="grid gap-3">
                  {companyProjects.map(project => <div key={project.id} className="rounded-xl border border-white/[.08] bg-black/10 p-4">
                    <div className="flex flex-wrap items-start justify-between gap-2"><div className="min-w-0 flex-1"><div className="text-xs font-semibold text-slate-200">{project.instruction}</div><div className="mt-1 text-[9px] text-slate-500">{new Date(project.created_at).toLocaleString()}</div></div><span className={`rounded-full border px-2 py-1 text-[9px] uppercase ${project.decision === "accepted" ? "border-emerald-300/20 bg-emerald-300/10 text-emerald-200" : project.decision === "revision_requested" ? "border-amber-300/20 bg-amber-300/10 text-amber-200" : project.decision === "rejected" ? "border-rose-300/20 bg-rose-300/10 text-rose-200" : "border-white/10 text-slate-400"}`}>{project.decision.replace("_", " ")}</span></div>
                    <div className="mt-3 flex flex-wrap items-center gap-2 text-[9px] text-slate-400"><span>Execution: {project.status}</span>{project.review && <span>· Review: {project.review.status}</span>}</div>
                    {project.collaboration && <details className="mt-3"><summary className="cursor-pointer text-[9px] text-cyan-300">View company deliverable</summary><p className="mt-2 whitespace-pre-wrap text-[10px] leading-relaxed text-slate-300">{project.collaboration.output}</p></details>}
                    {project.review && <details className="mt-2"><summary className="cursor-pointer text-[9px] text-cyan-300">View quality review</summary><p className="mt-2 whitespace-pre-wrap text-[10px] leading-relaxed text-slate-300">{project.review.output}</p></details>}
                    {project.owner_note && <p className="mt-2 text-[9px] text-slate-500">Owner note: {project.owner_note}</p>}
                    {project.decision === "pending" && project.status === "completed" && <>
                      <label className="mt-3 block text-[9px] uppercase tracking-wider text-slate-500">Decision note / revision instructions</label>
                      <textarea maxLength={1000} value={companyDecisionNotes[project.id] || ""} onChange={event => setCompanyDecisionNotes(current => ({ ...current, [project.id]: event.target.value }))} placeholder="Explain what should be changed before requesting a revision…" className="mt-2 min-h-16 w-full resize-y rounded-lg border border-white/10 bg-black/20 px-3 py-2 text-[10px] leading-relaxed text-slate-200 outline-none focus:border-cyan-300/40"/>
                      <div className="mt-3 flex flex-wrap gap-2">
                      <button type="button" disabled={Boolean(companyDecisionBusy)} onClick={() => void decideCompanyProject(project.id, "accepted")} className="rounded-lg border border-emerald-300/20 bg-emerald-300/10 px-3 py-2 text-[9px] font-semibold text-emerald-200 disabled:opacity-50">{companyDecisionBusy === project.id ? "Saving…" : "Accept project"}</button>
                      <button type="button" disabled={Boolean(companyDecisionBusy)} onClick={() => void decideCompanyProject(project.id, "revision_requested")} className="rounded-lg border border-amber-300/20 bg-amber-300/10 px-3 py-2 text-[9px] font-semibold text-amber-200 disabled:opacity-50">Request revision</button>
                      <button type="button" disabled={Boolean(companyDecisionBusy)} onClick={() => void decideCompanyProject(project.id, "rejected")} className="rounded-lg border border-rose-300/20 bg-rose-300/10 px-3 py-2 text-[9px] font-semibold text-rose-200 disabled:opacity-50">Reject</button>
                      </div>
                    </>}
                  </div>)}
                </div>}
              </div>
            </div>
          </div>}

          <div className="glass mt-5 rounded-2xl p-5">
            <div className="mb-4 flex items-center gap-2"><Users size={16} className="text-cyan-300"/><div><div className="text-sm font-semibold">Coordinated agent team</div><div className="mt-1 text-[10px] text-slate-500">Choose 2–5 agents. The first selected agent coordinates; the others receive specialist subtasks and handoffs.</div></div></div>
            {agents.length < 2 ? <div className="rounded-xl border border-dashed border-white/10 px-4 py-5 text-center text-[10px] text-slate-500">Create at least two agents to start a team.</div> : <form onSubmit={runCollaboration} className="grid gap-3">
              <div className="grid gap-2 sm:grid-cols-2">
                {agents.map(agent => {
                  const selected = collabTeam.includes(agent.id);
                  const teamIndex = collabTeam.indexOf(agent.id);
                  return <label key={agent.id} className={`flex cursor-pointer items-center gap-3 rounded-xl border px-3 py-3 ${selected ? "border-cyan-300/30 bg-cyan-300/[.06]" : "border-white/[.08] bg-black/10"}`}>
                    <input type="checkbox" checked={selected} disabled={collabBusy || (!selected && collabTeam.length >= 5)} onChange={event => setCollabTeam(current => event.target.checked ? [...current, agent.id] : current.filter(id => id !== agent.id))} className="accent-cyan-300"/>
                    <span className="min-w-0 flex-1"><span className="block truncate text-xs text-slate-200">{agent.name}</span><span className="block truncate text-[9px] text-slate-500">{agent.role} · {agent.model_name || "No model connected"}</span></span>
                    {selected && <span className="text-[9px] font-semibold uppercase tracking-wider text-cyan-300">{teamIndex === 0 ? "Coordinator" : `Worker ${teamIndex}`}</span>}
                  </label>;
                })}
              </div>
              <div className="text-[9px] text-slate-500">{collabTeam.length}/5 selected · Selection order determines the coordinator and worker handoff order.</div>
              <input required maxLength={2000} value={collabPrompt} onChange={event => setCollabPrompt(event.target.value)} placeholder="Describe the shared task…" className="min-w-0 rounded-xl border border-white/10 bg-black/20 px-4 py-3 text-xs outline-none focus:border-cyan-300/40"/>
              <button disabled={collabBusy || collabTeam.length < 2 || collabTeam.length > 5} className="rounded-xl bg-cyan-300 px-5 py-3 text-xs font-bold text-slate-950 disabled:opacity-50">{collabBusy ? "Team working…" : "Start team task"}</button>
            </form>}
            {collabResult && <div className="mt-4 rounded-xl border border-white/[.08] bg-black/20 p-4">
              <div className="mb-3 flex items-center justify-between"><span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Collaboration result</span><span className={`text-[10px] uppercase ${collabResult.status === "completed" ? "text-emerald-300" : collabResult.status === "blocked" ? "text-amber-300" : "text-rose-300"}`}>{collabResult.status}</span></div>
              <div className="mb-3 grid gap-2 sm:grid-cols-2">{collabResult.runs.map((run, index) => <div key={run.id} className="rounded-lg border border-white/[.06] p-3"><div className="mb-1 text-[9px] uppercase tracking-wider text-cyan-300">{index === 0 ? "COORDINATOR · PLAN" : run.agent_id === collabTeam[0] ? "COORDINATOR · SYNTHESIS" : `WORKER ${index} · ASSIGNMENT`}</div><div className="text-[10px] text-slate-400">{run.status}</div><p className="mt-2 whitespace-pre-wrap text-[10px] leading-relaxed text-slate-400">{run.output}</p></div>)}</div>
              <div className="text-[10px] font-semibold text-slate-300">Final response</div><p className="mt-2 whitespace-pre-wrap text-xs leading-relaxed text-slate-300">{collabResult.output}</p>
            </div>}
          </div>

          <div className="mt-7 flex flex-wrap items-center justify-between gap-2 border-t border-white/[.06] pt-5 text-[9px] tracking-wide text-slate-600"><span>AI AGENT WORLD · EARLY FOUNDATION BUILD</span><span>PROVIDER-AGNOSTIC · HUMAN CONTROL ALWAYS</span></div>
        </div>
      </section>

      {showCreate && <div className="fixed inset-0 z-50 grid place-items-center bg-black/70 p-4 backdrop-blur-sm"><form onSubmit={createAgent} className="glass w-full max-w-md rounded-2xl p-6 shadow-2xl"><div className="mb-5 flex items-center justify-between"><div><div className="font-display text-lg font-semibold">Create your agent</div><p className="mt-1 text-xs text-slate-500">Set its identity and choose from the providers registered by this server.</p></div><button type="button" onClick={() => setShowCreate(false)} className="rounded-lg p-2 text-slate-400 hover:bg-white/10" aria-label="Close"><X size={18}/></button></div><label className="mb-2 block text-[10px] tracking-widest text-slate-500">AGENT NAME</label><input required maxLength={60} value={name} onChange={event => setName(event.target.value)} placeholder="e.g. Researcher One" className="mb-4 w-full rounded-xl border border-white/10 bg-black/20 px-4 py-3 text-sm outline-none focus:border-cyan-300/40"/><label className="mb-2 block text-[10px] tracking-widest text-slate-500">ROLE</label><input maxLength={240} value={role} onChange={event => setRole(event.target.value)} className="mb-4 w-full rounded-xl border border-white/10 bg-black/20 px-4 py-3 text-sm outline-none focus:border-cyan-300/40"/><label className="mb-2 block text-[10px] tracking-widest text-slate-500">MODEL PROVIDER</label><select value={selectedProvider} onChange={event => { const connection = providerConnections.find(item => item.id === selectedConnectionId && item.provider_id === event.target.value); if (connection) void selectProviderConnection(connection.id); else void selectModelProvider(event.target.value); }} className="mb-4 w-full rounded-xl border border-white/10 bg-[#101722] px-4 py-3 text-sm text-slate-200"><option value="">Choose provider</option>{providers.map(provider => <option key={provider.provider_id} value={provider.provider_id}>{provider.display_name}</option>)}{selectedConnectionId && providerConnections.find(connection => connection.id === selectedConnectionId) && <option value={providerConnections.find(connection => connection.id === selectedConnectionId)!.provider_id}>{providerConnections.find(connection => connection.id === selectedConnectionId)!.name} · connection</option>}</select><label className="mb-2 block text-[10px] tracking-widest text-slate-500">MODEL</label><select value={selectedModel} onChange={event => setSelectedModel(event.target.value)} className="mb-2 w-full rounded-xl border border-white/10 bg-[#101722] px-4 py-3 text-sm text-slate-200 outline-none focus:border-cyan-300/40"><option value="">Create without a model</option>{modelState.models.map(model => <option key={model.name} value={model.name}>{model.name}{model.parameter_size ? ` · ${model.parameter_size}` : ""}</option>)}</select>{!modelState.connected && <p className="mb-4 text-[10px] text-amber-300">The selected provider is offline. You can create the agent now and connect a model later.</p>}<button disabled={saving} className="mt-4 w-full rounded-xl bg-cyan-300 py-3 text-xs font-bold text-slate-950 disabled:opacity-50">{saving ? "Creating…" : "Create agent"}</button></form></div>}
    </main>
  );
}
