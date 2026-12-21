"use client";

import { FormEvent, useMemo, useRef, useState } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import { Float, Html, OrbitControls, Stars } from "@react-three/drei";
import { Group, Vector3 } from "three";
import { Activity, Bot, CheckCircle2, CircleDot, Compass, Loader2, MessageCircle, Send, Shield, Sparkles, X } from "lucide-react";

type Agent = {
  id: string;
  name: string;
  role: string;
  companyRole?: string | null;
  model_provider: string;
  model_name: string | null;
  status: "idle" | "running" | "stopped";
};

type ActivityEvent = {
  id: string;
  agent_id: string | null;
  project_id?: string | null;
  stage_id?: string | null;
  role_id?: string | null;
  sequence?: number | null;
  event_type: string;
  title: string;
  detail: string;
  created_at: string;
};

type TaskResult = {
  id: string;
  agent_id: string;
  instruction: string;
  status: "queued" | "running" | "completed" | "blocked" | "failed" | "cancelled";
  output: string;
  created_at: string;
};

type CompanyRole = { role_id: string; agent_id: string | null; title: string };
type CompanyStage = {
  id: string;
  sequence: number;
  role_id: string;
  agent_id: string;
  objective: string;
  status: "queued" | "running" | "completed" | "blocked" | "failed" | "cancelled";
  output: string;
  error_summary: string;
};
type CompanyProject = {
  instruction: string;
  status: string;
  stages: CompanyStage[];
};

type Props = {
  agents: Agent[];
  companyRoles: CompanyRole[];
  companyProject: CompanyProject | null;
  activity: ActivityEvent[];
  onSubmitTask: (agentId: string, instruction: string) => Promise<TaskResult | null>;
  onToggleAgent: (agentId: string, action: "start" | "stop") => Promise<boolean>;
  onOpenChat: (agentId: string) => void;
  taskBusy: boolean;
  taskResult: TaskResult | null;
};

function companyStageLabel(roleId: string): string {
  const labels: Record<string, string> = {
    coordinator_plan: "Coordinator · planning",
    research: "Research specialist",
    analyst: "Analyst",
    builder: "Builder",
    coordinator_synthesis: "Coordinator · synthesis",
    reviewer: "Independent reviewer",
  };
  return labels[roleId] ?? roleId;
}

function companyStageOutput(stage: CompanyStage | null): string {
  if (!stage?.output) return "";
  try {
    const value = JSON.parse(stage.output) as { output?: unknown };
    return typeof value.output === "string" ? value.output : "";
  } catch {
    return "";
  }
}

const DISTRICTS = [
  { id: "hub", name: "CENTRAL HUB", subtitle: "Command & overview", position: [0, 0] as [number, number], color: "#25c6d8" },
  { id: "training", name: "TRAINING", subtitle: "Learning & skills", position: [-10, 7] as [number, number], color: "#648cff" },
  { id: "research", name: "RESEARCH", subtitle: "Experiments & discovery", position: [-10, -7] as [number, number], color: "#a78bfa" },
  { id: "work", name: "WORK DISTRICT", subtitle: "Projects & execution", position: [10, -7] as [number, number], color: "#34d399" },
  { id: "collaboration", name: "COLLABORATION", subtitle: "Teams & coordination", position: [10, 7] as [number, number], color: "#38bdf8" },
];

function districtForRole(role: string, activeTask = "", companyRole = "") {
  const task = activeTask.toLowerCase();
  if (task) {
    if (/research|investigat|analy[sz]|science|исслед|аналит|изуч/.test(task)) return "research";
    if (/train|learn|coach|teach|обуч|учеб|тренир/.test(task)) return "training";
    if (/team|coordinat|collab|команд|координ|совмест/.test(task)) return "collaboration";
    if (/build|code|develop|implement|write|create|созда|разраб|код|напис|сдела/.test(task)) return "work";
  }
  if (companyRole === "coordinator") return "collaboration";
  if (companyRole === "research" || companyRole === "analyst") return "research";
  if (companyRole === "builder") return "work";
  if (companyRole === "reviewer") return "hub";
  const value = role.toLowerCase();
  if (/research|researcher|analyst|analysis|science|исслед|аналит/.test(value)) return "research";
  if (/train|learn|coach|teacher|обуч|учител/.test(value)) return "training";
  if (/team|coordinator|collab|команд|координ/.test(value)) return "collaboration";
  return "work";
}

function DistrictBlock({ district }: { district: (typeof DISTRICTS)[number] }) {
  const [x, z] = district.position;
  return (
    <group position={[x, 0, z]}>
      <mesh position={[0, 0.06, 0]} receiveShadow>
        <cylinderGeometry args={[4.2, 4.5, 0.18, 8]} />
        <meshStandardMaterial color="#102334" metalness={0.45} roughness={0.55} />
      </mesh>
      <mesh position={[0, 0.17, 0]} rotation={[-Math.PI / 2, 0, 0]}>
        <ringGeometry args={[3.75, 3.9, 8]} />
        <meshBasicMaterial color={district.color} transparent opacity={0.7} side={2} />
      </mesh>
      {[-1.45, 1.35].map((offset, index) => (
        <group key={index} position={[offset, 0, index === 0 ? -1.05 : 1.05]}>
          <mesh position={[0, 1.15, 0]} castShadow receiveShadow>
            <boxGeometry args={[1.45, 2.3 + index * 0.55, 1.35]} />
            <meshStandardMaterial color={index === 0 ? "#142d40" : "#1b3549"} metalness={0.5} roughness={0.42} />
          </mesh>
          <mesh position={[0, 2.35 + index * 0.55, 0]}>
            <boxGeometry args={[1.52, 0.08, 1.42]} />
            <meshBasicMaterial color={district.color} />
          </mesh>
          {Array.from({ length: 3 }).map((_, row) => (
            <mesh key={row} position={[0, 0.65 + row * 0.55, 0.681]}>
              <boxGeometry args={[0.72, 0.12, 0.025]} />
              <meshBasicMaterial color={district.color} transparent opacity={0.65} />
            </mesh>
          ))}
        </group>
      ))}
      <mesh position={[0, 0.35, 0]} castShadow>
        <cylinderGeometry args={[0.55, 0.8, 0.7, 8]} />
        <meshStandardMaterial color="#1c4054" metalness={0.55} roughness={0.35} />
      </mesh>
      <mesh position={[0, 0.74, 0]}>
        <sphereGeometry args={[0.22, 16, 16]} />
        <meshBasicMaterial color={district.color} />
      </mesh>
      <Html position={[0, 3.35, 0]} center distanceFactor={13} style={{ pointerEvents: "none" }}>
        <div className="whitespace-nowrap rounded-lg border border-white/10 bg-[#07111d]/85 px-3 py-1.5 text-center shadow-xl backdrop-blur-md">
          <div className="text-[9px] font-bold tracking-[.2em]" style={{ color: district.color }}>{district.name}</div>
          <div className="mt-0.5 text-[8px] text-slate-400">{district.subtitle}</div>
        </div>
      </Html>
    </group>
  );
}

function AgentAvatar({
  agent,
  position,
  state,
  selected,
  onSelect,
}: {
  agent: Agent;
  position: [number, number, number];
  state: "working" | "idle" | "stopped" | "attention";
  selected: boolean;
  onSelect: () => void;
}) {
  const color = state === "working" ? "#34d399" : state === "attention" ? "#f59e0b" : state === "stopped" ? "#64748b" : "#54d9ed";
  const avatarRef = useRef<Group>(null);
  const targetPosition = useMemo(() => new Vector3(position[0], position[1], position[2]), [position]);
  useFrame((_frame, delta) => {
    if (avatarRef.current) avatarRef.current.position.lerp(targetPosition, 1 - Math.exp(-delta * 2.4));
  });
  return (
    <Float speed={state === "working" ? 2 : 1} rotationIntensity={0.08} floatIntensity={state === "working" ? 0.3 : 0.12}>
      <group ref={avatarRef} onClick={(event) => { event.stopPropagation(); onSelect(); }}>
        <mesh position={[0, 0.1, 0]} rotation={[-Math.PI / 2, 0, 0]}>
          <torusGeometry args={[selected ? 0.9 : 0.72, selected ? 0.045 : 0.025, 8, 32]} />
          <meshBasicMaterial color={selected ? "#f8d477" : color} transparent opacity={0.9} />
        </mesh>
        <mesh position={[0, 0.85, 0]} castShadow>
          <capsuleGeometry args={[0.28, 0.52, 5, 12]} />
          <meshStandardMaterial color="#17374b" metalness={0.65} roughness={0.3} emissive={color} emissiveIntensity={0.16} />
        </mesh>
        <mesh position={[0, 1.48, 0]} castShadow>
          <sphereGeometry args={[0.29, 20, 20]} />
          <meshStandardMaterial color="#b9e8ef" metalness={0.25} roughness={0.25} emissive={color} emissiveIntensity={0.38} />
        </mesh>
        <mesh position={[0, 1.5, 0.255]}>
          <boxGeometry args={[0.28, 0.075, 0.035]} />
          <meshBasicMaterial color={color} />
        </mesh>
        <mesh position={[0, 0.1, 0]}>
          <cylinderGeometry args={[0.5, 0.62, 0.035, 24]} />
          <meshBasicMaterial color={color} transparent opacity={0.12} />
        </mesh>
        <Html position={[0, 2.05, 0]} center distanceFactor={10} style={{ pointerEvents: "none" }}>
          <div className={`whitespace-nowrap rounded-md border px-2 py-1 text-center shadow-lg backdrop-blur-md ${selected ? "border-amber-300/60 bg-amber-300/15" : "border-white/10 bg-[#07111d]/85"}`}>
            <div className="text-[9px] font-semibold text-white">{agent.name}</div>
            {agent.companyRole && <div className="mt-0.5 text-[7px] text-cyan-200/80">{agent.companyRole}</div>}
            <div className="mt-0.5 flex items-center justify-center gap-1 text-[7px] uppercase tracking-wider" style={{ color }}>
              <span className="h-1 w-1 rounded-full" style={{ backgroundColor: color }} />
              {state === "working" ? "Working" : state === "attention" ? "Needs attention" : state === "stopped" ? "Stopped" : "Available"}
            </div>
          </div>
        </Html>
      </group>
    </Float>
  );
}

function districtForCompanyRole(roleId: string): string {
  switch (roleId) {
    case "coordinator_plan":
    case "coordinator_synthesis":
      return "collaboration";
    case "research":
    case "analyst":
      return "research";
    case "builder":
      return "work";
    case "reviewer":
    case "company_summary":
    default:
      return "hub";
  }
}

function CityScene({
  agents,
  activity,
  companyRoles,
  selectedId,
  onSelect,
}: {
  agents: Agent[];
  activity: ActivityEvent[];
  companyRoles: CompanyRole[];
  selectedId: string;
  onSelect: (id: string) => void;
}) {
  const positionedAgents = useMemo(() => {
    const companyRoleByAgent = new Map(
      companyRoles.filter(item => item.agent_id).map(item => [item.agent_id as string, item.role_id] as const),
    );
    return agents.map((agent, index) => {
      const companyRoleId = companyRoleByAgent.get(agent.id) || "";
      const companyRoleTitle = companyRoles.find(item => item.agent_id === agent.id)?.title || null;
      const latestWorkEvent = activity
        .filter(event =>
          event.agent_id === agent.id &&
          (event.event_type.startsWith("task.") || event.event_type.startsWith("company.stage."))
        )
        .sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime())[0];
      const activeTaskContext = latestWorkEvent?.event_type === "task.started" ? latestWorkEvent.detail : "";
      const companyStageRole = latestWorkEvent?.event_type.startsWith("company.stage.")
        ? latestWorkEvent.role_id
        : null;
      const districtId = companyStageRole
        ? districtForCompanyRole(companyStageRole)
        : districtForRole(agent.role, activeTaskContext, companyRoleId);
      const district = DISTRICTS.find(item => item.id === districtId) || DISTRICTS[3];
      const angle = (index / Math.max(agents.length, 1)) * Math.PI * 2 + 0.4;
      const needsAttention = latestWorkEvent?.event_type === "task.failed"
        || latestWorkEvent?.event_type === "task.blocked"
        || latestWorkEvent?.event_type === "company.stage.failed"
        || latestWorkEvent?.event_type === "company.stage.blocked";
      const isWorking = !needsAttention && (
        latestWorkEvent?.event_type === "task.started"
        || latestWorkEvent?.event_type === "company.stage.started"
      );
      const state: "working" | "idle" | "stopped" | "attention" = agent.status === "stopped"
        ? "stopped"
        : needsAttention ? "attention" : isWorking ? "working" : "idle";
      return {
        agent: { ...agent, companyRole: companyRoleTitle },
        state,
        position: [district.position[0] + Math.cos(angle) * (1.8 + (index % 2) * 0.45), 0.35, district.position[1] + Math.sin(angle) * (1.8 + (index % 2) * 0.45)] as [number, number, number],
      };
    });
  }, [agents, activity, companyRoles]);

  return (
    <>
      <color attach="background" args={["#07111d"]} />
      <fog attach="fog" args={["#07111d", 24, 58]} />
      <ambientLight intensity={0.8} />
      <directionalLight position={[8, 16, 10]} intensity={1.6} castShadow />
      <pointLight position={[0, 5, 0]} intensity={35} color="#1b91b8" distance={22} />
      <Stars radius={70} depth={45} count={850} factor={3} saturation={0.2} fade speed={0.35} />
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.18, 0]} receiveShadow>
        <planeGeometry args={[58, 46]} />
        <meshStandardMaterial color="#091724" metalness={0.25} roughness={0.85} />
      </mesh>
      <gridHelper args={[56, 56, "#17445a", "#10283a"]} position={[0, 0.015, 0]} />
      <mesh position={[0, 0.01, 0]}>
        <boxGeometry args={[1.25, 0.035, 37]} />
        <meshBasicMaterial color="#16445a" />
      </mesh>
      <mesh position={[0, 0.015, 0]}>
        <boxGeometry args={[48, 0.035, 1.25]} />
        <meshBasicMaterial color="#16445a" />
      </mesh>
      {DISTRICTS.map(district => <DistrictBlock key={district.id} district={district} />)}
      {positionedAgents.map(({ agent, position, state }) => (
        <AgentAvatar key={agent.id} agent={agent} position={position} state={state} selected={selectedId === agent.id} onSelect={() => onSelect(agent.id)} />
      ))}
      <OrbitControls makeDefault enableDamping dampingFactor={0.08} minDistance={15} maxDistance={46} maxPolarAngle={Math.PI / 2.08} />
    </>
  );
}

export default function AgentCity({ agents, activity, companyRoles, companyProject, onSubmitTask, onToggleAgent, onOpenChat, taskBusy, taskResult }: Props) {
  const [selectedId, setSelectedId] = useState("");
  const [instruction, setInstruction] = useState("");
  const [showInspector, setShowInspector] = useState(true);
  const [controlBusy, setControlBusy] = useState(false);
  const selectedAgent = agents.find(agent => agent.id === selectedId) || agents[0] || null;
  const latestEvent = selectedAgent ? activity
    .filter(event => event.agent_id === selectedAgent.id)
    .sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime())[0] : null;
  const latestWorkEvent = selectedAgent ? activity
    .filter(event => event.agent_id === selectedAgent.id
      && (event.event_type.startsWith("task.") || event.event_type.startsWith("company.stage.")))
    .sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime())[0] : null;
  const needsAttention = latestWorkEvent?.event_type === "task.failed"
    || latestWorkEvent?.event_type === "task.blocked"
    || latestWorkEvent?.event_type === "company.stage.failed"
    || latestWorkEvent?.event_type === "company.stage.blocked";
  const isWorking = !needsAttention && (
    latestWorkEvent?.event_type === "task.started"
    || latestWorkEvent?.event_type === "company.stage.started"
  );
  const resultForAgent = taskResult?.agent_id === selectedAgent?.id ? taskResult : null;
  const recentEvents = selectedAgent ? activity
    .filter(event => event.agent_id === selectedAgent.id)
    .sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime())
    .slice(0, 4) : [];
  const activeAssignment = latestWorkEvent?.event_type === "task.started"
    || latestWorkEvent?.event_type === "company.stage.started" ? latestWorkEvent : null;
  const employeeStages = companyProject?.stages.filter(stage => stage.role_id !== "company_summary") ?? [];
  const companyStage = selectedAgent
    ? employeeStages
      .filter(stage => stage.agent_id === selectedAgent.id)
      .sort((a, b) => b.sequence - a.sequence)[0] ?? null
    : null;
  const completedCompanyStages = employeeStages.filter(stage => stage.status === "completed").length;
  const companyStageResult = companyStageOutput(companyStage);

  async function toggleAgent() {
    if (!selectedAgent || controlBusy) return;
    setControlBusy(true);
    try {
      await onToggleAgent(selectedAgent.id, selectedAgent.status === "stopped" ? "start" : "stop");
    } finally {
      setControlBusy(false);
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedAgent || !instruction.trim() || taskBusy) return;
    const prompt = instruction.trim();
    const result = await onSubmitTask(selectedAgent.id, prompt);
    if (result) setInstruction("");
  }

  return (
    <div className="relative min-h-[570px] overflow-hidden bg-[#07111d]">
      <div className="absolute left-4 top-4 z-10 flex items-center gap-2 rounded-full border border-cyan-300/15 bg-[#07111d]/80 px-3 py-2 text-[9px] tracking-[.12em] text-cyan-100 backdrop-blur-xl">
        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-300" /> LIVE AGENT CITY
      </div>
      <div className="absolute right-4 top-4 z-10 flex items-center gap-2 rounded-full border border-white/10 bg-[#07111d]/80 px-3 py-2 text-[9px] text-slate-300 backdrop-blur-xl">
        <Compass size={12} /> DRAG TO ORBIT · SCROLL TO ZOOM
      </div>
      <Canvas camera={{ position: [0, 19, 28], fov: 42 }} dpr={[1, 1.5]} shadows>
        <CityScene agents={agents} activity={activity} companyRoles={companyRoles} selectedId={selectedAgent?.id || ""} onSelect={(id) => { setSelectedId(id); setShowInspector(true); }} />
      </Canvas>
      {agents.length === 0 && (
        <div className="pointer-events-none absolute inset-0 z-10 grid place-items-center">
          <div className="rounded-2xl border border-white/10 bg-[#0b1825]/90 px-6 py-5 text-center backdrop-blur-xl">
            <Bot className="mx-auto mb-2 text-cyan-200" size={25} />
            <div className="text-sm font-semibold text-white">Your city is waiting</div>
            <p className="mt-1 text-[10px] text-slate-400">Create your first agent and it will appear here.</p>
          </div>
        </div>
      )}
      {selectedAgent && showInspector && (
        <div className="absolute bottom-4 right-4 z-20 w-[min(360px,calc(100%-2rem))] rounded-2xl border border-cyan-200/15 bg-[#081521]/95 p-4 shadow-2xl shadow-black/40 backdrop-blur-xl">
          <div className="mb-3 flex items-start justify-between gap-3">
            <div className="flex items-center gap-3">
              <div className="grid h-10 w-10 place-items-center rounded-xl border border-cyan-200/20 bg-cyan-300/10 text-cyan-100"><Bot size={19} /></div>
              <div className="min-w-0">
                <div className="truncate text-sm font-semibold text-white">{selectedAgent.name}</div>
                <div className="mt-0.5 truncate text-[9px] text-slate-400">{selectedAgent.role}</div>
              </div>
            </div>
            <button type="button" aria-label="Hide agent details" onClick={() => setShowInspector(false)} className="rounded-lg p-1 text-slate-500 hover:bg-white/10 hover:text-white"><X size={15} /></button>
          </div>
          <div className="mb-3 flex flex-wrap items-center gap-2 text-[9px]">
            <span className={`rounded-full border px-2 py-1 ${needsAttention ? "border-amber-300/20 bg-amber-300/10 text-amber-200" : isWorking ? "border-emerald-300/20 bg-emerald-300/10 text-emerald-200" : selectedAgent.status === "stopped" ? "border-slate-500/20 bg-slate-500/10 text-slate-400" : "border-cyan-300/20 bg-cyan-300/10 text-cyan-200"}`}>
              {needsAttention ? "Needs attention" : isWorking ? "Working on a task" : selectedAgent.status === "stopped" ? "Stopped" : "Available"}
            </span>
            <span className="rounded-full border border-white/10 px-2 py-1 text-slate-400">{selectedAgent.model_name || "No model connected"}</span>
          </div>
          {activeAssignment && <div className="mb-3 rounded-xl border border-emerald-300/15 bg-emerald-300/[.06] p-3"><div className="mb-1 flex items-center gap-1.5 text-[9px] uppercase tracking-wider text-emerald-200"><Activity size={11} /> Current assignment</div><p className="line-clamp-3 text-[10px] leading-relaxed text-slate-200">{activeAssignment.detail}</p></div>}
          {latestEvent && <div className="mb-3 rounded-xl border border-white/[.07] bg-white/[.03] p-3"><div className="mb-1 flex items-center gap-1.5 text-[9px] uppercase tracking-wider text-cyan-200"><Activity size={11} /> Latest activity</div><div className="text-[10px] font-medium text-slate-200">{latestEvent.title}</div><p className="mt-1 line-clamp-2 text-[9px] leading-relaxed text-slate-400">{latestEvent.detail || "No additional details."}</p></div>}
          {companyProject && <div className="mb-3 rounded-xl border border-violet-300/15 bg-violet-300/[.05] p-3">
            <div className="mb-2 flex items-center justify-between gap-2">
              <div className="text-[9px] font-semibold uppercase tracking-wider text-violet-200">Flagship company project</div>
              <span className="rounded-full border border-white/10 px-2 py-0.5 text-[8px] text-slate-300">{companyProject.status}</span>
            </div>
            <p className="line-clamp-2 text-[9px] leading-relaxed text-slate-300">{companyProject.instruction}</p>
            <div className="mt-2 text-[8px] text-slate-500">{completedCompanyStages}/{employeeStages.length} employee stages completed</div>
            {companyStage ? <div className="mt-2 rounded-lg border border-white/[.06] bg-black/20 p-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[9px] font-medium text-slate-200">{companyStageLabel(companyStage.role_id)}</span>
                <span className={`text-[8px] ${companyStage.status === "completed" ? "text-emerald-300" : companyStage.status === "running" ? "text-cyan-300" : companyStage.status === "failed" || companyStage.status === "blocked" ? "text-amber-300" : "text-slate-500"}`}>{companyStage.status}</span>
              </div>
              <p className="mt-1 line-clamp-3 text-[8px] leading-relaxed text-slate-400">{companyStage.objective}</p>
              {companyStageResult && <details className="mt-2">
                <summary className="cursor-pointer text-[8px] text-violet-200">View this employee's saved result</summary>
                <p className="mt-1 max-h-28 overflow-y-auto whitespace-pre-wrap text-[8px] leading-relaxed text-slate-300">{companyStageResult}</p>
              </details>}
              {companyStage.error_summary && <p className="mt-1 text-[8px] text-amber-300">{companyStage.error_summary}</p>}
            </div> : <p className="mt-2 text-[8px] text-slate-500">This agent has no recorded stage in the latest company project.</p>}
          </div>}
          <div className="mb-3 grid grid-cols-2 gap-2"><button type="button" onClick={() => onOpenChat(selectedAgent.id)} disabled={!selectedAgent.model_name || selectedAgent.status === "stopped"} className="flex items-center justify-center gap-1.5 rounded-xl border border-cyan-200/20 bg-cyan-300/[.06] px-3 py-2 text-[9px] font-semibold text-cyan-100 transition hover:bg-cyan-300/[.12] disabled:cursor-not-allowed disabled:opacity-40"><MessageCircle size={11}/> Talk to employee</button><button type="button" onClick={() => void toggleAgent()} disabled={controlBusy} className="flex items-center justify-center gap-1.5 rounded-xl border border-white/10 bg-white/[.04] px-3 py-2 text-[9px] font-semibold text-slate-200 transition hover:border-cyan-200/30 disabled:cursor-not-allowed disabled:opacity-40">{controlBusy ? <Loader2 className="animate-spin" size={11} /> : selectedAgent.status === "stopped" ? <Sparkles size={11} /> : <X size={11} />}{selectedAgent.status === "stopped" ? "Resume agent" : "Stop agent"}</button></div>
          <form onSubmit={submit} className="space-y-2">
            <textarea value={instruction} onChange={event => setInstruction(event.target.value)} maxLength={2000} rows={2} placeholder={`Give ${selectedAgent.name} a task directly in the city…`} className="w-full resize-none rounded-xl border border-white/10 bg-black/25 px-3 py-2.5 text-[10px] leading-relaxed text-white outline-none placeholder:text-slate-600 focus:border-cyan-300/40" />
            <button type="submit" disabled={taskBusy || !instruction.trim() || !selectedAgent.model_name || selectedAgent.status === "stopped"} className="flex w-full items-center justify-center gap-2 rounded-xl bg-cyan-300 px-3 py-2.5 text-[10px] font-bold text-slate-950 transition hover:bg-cyan-200 disabled:cursor-not-allowed disabled:opacity-40">
              {taskBusy ? <Loader2 className="animate-spin" size={13} /> : <Send size={13} />}
              {taskBusy ? "Sending task…" : "Assign task to agent"}
            </button>
          </form>
          {recentEvents.length > 0 && <div className="mt-3 rounded-xl border border-white/[.07] bg-white/[.025] p-3"><div className="mb-2 text-[9px] font-semibold uppercase tracking-wider text-slate-400">Recent activity timeline</div><div className="space-y-2">{recentEvents.map(event => <div key={event.id} className="flex gap-2"><span className={`mt-1 h-1.5 w-1.5 shrink-0 rounded-full ${event.event_type.endsWith(".failed") || event.event_type.endsWith(".blocked") ? "bg-amber-300" : event.event_type.endsWith(".started") ? "bg-emerald-300" : event.event_type.startsWith("task.") || event.event_type.startsWith("company.stage.") ? "bg-cyan-300" : "bg-slate-500"}`} /><div className="min-w-0 flex-1"><div className="flex items-start justify-between gap-2"><span className="text-[9px] font-medium text-slate-200">{event.title}</span><span className="shrink-0 text-[8px] text-slate-600">{new Date(event.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span></div>{event.detail && <p className="mt-0.5 line-clamp-2 text-[8px] leading-relaxed text-slate-500">{event.detail}</p>}</div></div>)}</div></div>}
          {resultForAgent && <div className="mt-3 rounded-xl border border-white/10 bg-black/25 p-3"><div className="mb-1 flex items-center gap-1.5 text-[9px] font-semibold uppercase tracking-wider text-cyan-200">{resultForAgent.status === "completed" ? <CheckCircle2 size={11} /> : <CircleDot size={11} />} Latest task · {resultForAgent.status}</div><p className="max-h-24 overflow-y-auto whitespace-pre-wrap text-[9px] leading-relaxed text-slate-300">{resultForAgent.output}</p></div>}
          <div className="mt-3 flex items-center gap-1.5 text-[8px] text-slate-500"><Shield size={10} /> Tasks use the same authenticated API and agent permissions as the dashboard.</div>
        </div>
      )}
      {!showInspector && selectedAgent && (
        <button type="button" onClick={() => setShowInspector(true)} className="absolute bottom-4 right-4 z-20 flex items-center gap-2 rounded-full border border-cyan-200/20 bg-[#081521]/95 px-4 py-2.5 text-[10px] text-cyan-100 shadow-xl backdrop-blur-xl"><Sparkles size={13} /> {selectedAgent.name}</button>
      )}
      <div className="pointer-events-none absolute bottom-4 left-4 z-10 rounded-lg border border-white/10 bg-[#07111d]/80 px-3 py-2 text-[8px] text-slate-400 backdrop-blur-xl">
        {agents.length} AGENTS IN CITY <span className="mx-1 text-slate-600">·</span> {activity.length} RECENT EVENTS
      </div>
    </div>
  );
}
