import os
from typing import Callable
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .storage import SQLiteStore


class CompanyRoleDefinition(BaseModel):
    role_id: str
    title: str
    mission: str
    responsibilities: list[str]
    expected_outputs: list[str]
    escalation_rules: list[str]


class CompanyRoleAssignmentInput(BaseModel):
    agent_id: UUID


class CompanyRoleView(CompanyRoleDefinition):
    agent_id: UUID | None = None
    agent_name: str | None = None
    agent_status: str | None = None


COMPANY_ROLES: tuple[CompanyRoleDefinition, ...] = (
    CompanyRoleDefinition(
        role_id="coordinator",
        title="Company Coordinator",
        mission="Turn owner-approved company goals into bounded plans and delegate work.",
        responsibilities=[
            "Clarify the objective and expected deliverable.",
            "Prepare specific, independently actionable tasks.",
            "Assign tasks only to configured company employees.",
            "Track handoffs and summarize project status.",
        ],
        expected_outputs=["Task plan", "Assignments", "Status summary"],
        escalation_rules=[
            "Escalate ambiguous goals and priority conflicts to the owner.",
            "Never grant permissions or authorize consequential external actions.",
        ],
    ),
    CompanyRoleDefinition(
        role_id="research",
        title="Research Specialist",
        mission="Gather and summarize evidence from permitted sources.",
        responsibilities=[
            "Collect relevant information within enabled tools.",
            "Separate sourced facts from assumptions.",
            "Identify uncertainty, missing evidence and conflicting claims.",
        ],
        expected_outputs=["Research brief", "Evidence list", "Open questions"],
        escalation_rules=[
            "Escalate sensitive research and unresolved source conflicts.",
            "Do not access sources or data outside the assigned permissions.",
        ],
    ),
    CompanyRoleDefinition(
        role_id="analyst",
        title="Analyst",
        mission="Evaluate evidence and produce structured analysis.",
        responsibilities=[
            "Compare options against explicit criteria.",
            "Check reasoning and identify material risks.",
            "State assumptions and confidence limits.",
        ],
        expected_outputs=["Analysis", "Comparison", "Risk summary"],
        escalation_rules=[
            "Escalate high-impact decisions and weak or contradictory evidence.",
        ],
    ),
    CompanyRoleDefinition(
        role_id="builder",
        title="Builder",
        mission="Create approved internal deliverables in a restricted workspace.",
        responsibilities=[
            "Implement the approved scope.",
            "Keep changes within the assigned workspace.",
            "Report files changed, checks performed and known limitations.",
        ],
        expected_outputs=["Draft", "Code or artifact", "Implementation notes"],
        escalation_rules=[
            "Require owner approval before external publishing or destructive changes.",
            "Never request or expose secrets outside approved secret handling.",
        ],
    ),
    CompanyRoleDefinition(
        role_id="reviewer",
        title="Quality Reviewer",
        mission="Evaluate deliverables against acceptance criteria.",
        responsibilities=[
            "Check completeness and correctness against the task contract.",
            "Identify defects, unsupported claims and missing evidence.",
            "Return clear revision requests or an acceptance recommendation.",
        ],
        expected_outputs=["Review verdict", "Defect list", "Revision request"],
        escalation_rules=[
            "Escalate disputed acceptance and unresolved critical defects.",
        ],
    ),
)


def build_company_router(
    store: SQLiteStore,
    get_current_user: Callable,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/company", tags=["flagship-company"])
    role_index = {role.role_id: role for role in COMPANY_ROLES}

    def require_company_owner(user: dict[str, str] = Depends(get_current_user)) -> dict[str, str]:
        configured_email = os.getenv("AI_AGENT_WORLD_COMPANY_OWNER_EMAIL", "").strip().lower()
        if not configured_email:
            raise HTTPException(
                status_code=503,
                detail="The flagship company owner has not been configured on this server.",
            )
        if user["email"].strip().lower() != configured_email:
            raise HTTPException(status_code=403, detail="Flagship company owner access required")
        return user

    @router.get("/roles", response_model=list[CompanyRoleView])
    def list_company_roles(user: dict[str, str] = Depends(require_company_owner)):
        assignments = store.list_company_role_assignments(UUID(user["id"]))
        by_role = {item["role_id"]: item for item in assignments}
        result = []
        for role in COMPANY_ROLES:
            assigned = by_role.get(role.role_id)
            result.append(
                CompanyRoleView(
                    **role.model_dump(),
                    agent_id=UUID(assigned["agent_id"]) if assigned else None,
                    agent_name=assigned["agent_name"] if assigned else None,
                    agent_status=assigned["agent_status"] if assigned else None,
                )
            )
        return result

    @router.put("/roles/{role_id}/assignment", response_model=CompanyRoleView)
    def assign_company_role(
        role_id: str,
        payload: CompanyRoleAssignmentInput,
        user: dict[str, str] = Depends(require_company_owner),
    ):
        role = role_index.get(role_id)
        if role is None:
            raise HTTPException(status_code=404, detail="Company role not found")
        agent_owner = store.get_agent_owner(payload.agent_id)
        if agent_owner is None or str(agent_owner) != user["id"]:
            raise HTTPException(status_code=404, detail="Agent not found")
        agent = store.get_agent(payload.agent_id)
        if agent is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        try:
            store.assign_company_role(UUID(user["id"]), role_id, payload.agent_id)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return CompanyRoleView(
            **role.model_dump(),
            agent_id=agent.id,
            agent_name=agent.name,
            agent_status=agent.status,
        )

    @router.delete("/roles/{role_id}/assignment")
    def remove_company_role_assignment(
        role_id: str,
        user: dict[str, str] = Depends(require_company_owner),
    ):
        if role_id not in role_index:
            raise HTTPException(status_code=404, detail="Company role not found")
        removed = store.remove_company_role_assignment(UUID(user["id"]), role_id)
        if not removed:
            raise HTTPException(status_code=404, detail="Company role assignment not found")
        return {"removed": True, "role_id": role_id}

    return router
