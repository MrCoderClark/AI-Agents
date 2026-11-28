from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Protocol
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field
from sqlalchemy import delete, insert, select, text
from sqlalchemy import update as sql_update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from agents_api.auth import AccessToken, require_access_token
from agents_api.db import get_sessionmaker
from agents_api.graph import (
    GraphDoc,
    RuntimeNode,
    ValidationReport,
    document_json,
    empty_graph,
    parse_graph,
)
from agents_api.models import (
    AgentRow,
    AuditLogRow,
    RunRow,
    RunStepRow,
    WorkspaceMemberRow,
)
from agents_runtime.sandbox import (
    DockerSandbox,
    Sandbox,
    SandboxRequest,
    SandboxResult,
)

DRAFT = "draft"
_NAME_MAX = 80
_DESCRIPTION_MAX = 2000
_pending_graphs: dict[UUID, GraphDoc] = {}
_drivers: set[UUID] = set()
_driver_guard = asyncio.Lock()


def _strip_text(value: object) -> object:
    if isinstance(value, str):
        return value.strip()
    return value


class AgentCreate(BaseModel):
    name: Annotated[
        str,
        BeforeValidator(_strip_text),
        Field(min_length=1, max_length=_NAME_MAX),
    ]
    description: Annotated[
        str,
        BeforeValidator(_strip_text),
        Field(max_length=_DESCRIPTION_MAX),
    ] = ""


class AgentUpdate(BaseModel):
    name: (
        Annotated[
            str,
            BeforeValidator(_strip_text),
            Field(min_length=1, max_length=_NAME_MAX),
        ]
        | None
    ) = None
    description: (
        Annotated[
            str,
            BeforeValidator(_strip_text),
            Field(max_length=_DESCRIPTION_MAX),
        ]
        | None
    ) = None
    status: Literal["draft", "paused"] | None = None


class Agent(BaseModel):
    id: UUID
    workspace_id: UUID
    name: str
    description: str
    status: str
    current_version_id: UUID | None
    created_at: datetime


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input: dict[str, Any] = Field(default_factory=dict)


class RunSummary(BaseModel):
    id: UUID
    agent_id: UUID
    status: str
    trigger: str
    started_at: datetime
    finished_at: datetime | None
    cost_usd: float | None


class RunStep(BaseModel):
    id: UUID
    ordinal: int
    node_id: str
    title: str
    kind: Literal["agent", "runtime"]
    runtime: Literal["python", "node"] | None
    status: str
    attempt: int
    stdout: str = ""
    stderr: str = ""
    exit_code: int | None = None
    duration_ms: int | None = None
    error_message: str | None = None


class RunDetail(RunSummary):
    version_id: UUID | None
    input: dict[str, Any]
    steps: list[RunStep]


class RunAccepted(BaseModel):
    run_id: UUID


class MissingWorkspace(Exception):
    pass


class EmptyGraph(Exception):
    pass


class AgentStore(Protocol):
    async def create(
        self, *, user_id: str, workspace_id: UUID, name: str, description: str
    ) -> Agent: ...

    async def list_for_workspace(
        self, *, user_id: str, workspace_id: UUID
    ) -> list[Agent]: ...

    async def get(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID
    ) -> Agent | None: ...

    async def update(
        self,
        *,
        user_id: str,
        workspace_id: UUID,
        agent_id: UUID,
        changes: dict[str, str],
    ) -> Agent | None: ...

    async def delete(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID
    ) -> bool: ...

    async def get_graph(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID
    ) -> GraphDoc | None: ...

    async def save_graph(
        self,
        *,
        user_id: str,
        workspace_id: UUID,
        agent_id: UUID,
        graph: GraphDoc,
    ) -> GraphDoc | None: ...

    async def create_run(
        self,
        *,
        user_id: str,
        workspace_id: UUID,
        agent_id: UUID,
        run_input: dict[str, Any],
    ) -> RunDetail | None: ...

    def drive_run(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID, run_id: UUID
    ) -> AsyncIterator[str]: ...

    async def get_run(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID, run_id: UUID
    ) -> RunDetail | None: ...

    async def list_runs(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID
    ) -> list[RunSummary] | None: ...


class InMemoryAgentStore:
    def __init__(self, sandbox: Sandbox | None = None) -> None:
        self._members: set[tuple[UUID, str]] = set()
        self._agents: dict[UUID, Agent] = {}
        self._graphs: dict[UUID, GraphDoc] = {}
        self._runs: dict[UUID, RunDetail] = {}
        self.audits: list[tuple[str, str, str, str]] = []
        self._sandbox: Sandbox = sandbox if sandbox is not None else _MemorySandbox()
        self._lock = asyncio.Lock()

    def grant(self, *, user_id: str, workspace_id: UUID) -> None:
        self._members.add((workspace_id, user_id))

    async def create(
        self, *, user_id: str, workspace_id: UUID, name: str, description: str
    ) -> Agent:
        async with self._lock:
            _require_member(self._members, user_id, workspace_id)
            agent = Agent(
                id=uuid4(),
                workspace_id=workspace_id,
                name=name,
                description=description,
                status=DRAFT,
                current_version_id=None,
                created_at=datetime.now(UTC),
            )
            self._agents[agent.id] = agent
            self._audit(user_id, workspace_id, "agent.created", agent.id)
            return agent

    async def list_for_workspace(
        self, *, user_id: str, workspace_id: UUID
    ) -> list[Agent]:
        async with self._lock:
            _require_member(self._members, user_id, workspace_id)
            found = [
                agent
                for agent in self._agents.values()
                if agent.workspace_id == workspace_id
            ]
        found.sort(key=lambda item: item.created_at, reverse=True)
        return found

    async def get(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID
    ) -> Agent | None:
        async with self._lock:
            _require_member(self._members, user_id, workspace_id)
            agent = self._agents.get(agent_id)
            if agent is None or agent.workspace_id != workspace_id:
                return None
            return agent

    async def update(
        self,
        *,
        user_id: str,
        workspace_id: UUID,
        agent_id: UUID,
        changes: dict[str, str],
    ) -> Agent | None:
        async with self._lock:
            _require_member(self._members, user_id, workspace_id)
            current = self._agents.get(agent_id)
            if current is None or current.workspace_id != workspace_id:
                return None
            updated = current.model_copy(update=changes)
            self._agents[agent_id] = updated
            self._audit(user_id, workspace_id, "agent.updated", agent_id)
            return updated

    async def delete(self, *, user_id: str, workspace_id: UUID, agent_id: UUID) -> bool:
        async with self._lock:
            _require_member(self._members, user_id, workspace_id)
            current = self._agents.get(agent_id)
            if current is None or current.workspace_id != workspace_id:
                return False
            del self._agents[agent_id]
            self._graphs.pop(agent_id, None)
            self._runs = {
                run_id: run
                for run_id, run in self._runs.items()
                if run.agent_id != agent_id
            }
            self._audit(user_id, workspace_id, "agent.deleted", agent_id)
            return True

    async def get_graph(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID
    ) -> GraphDoc | None:
        async with self._lock:
            _require_member(self._members, user_id, workspace_id)
            current = self._agents.get(agent_id)
            if current is None or current.workspace_id != workspace_id:
                return None
            return self._graphs.get(agent_id, empty_graph())

    async def save_graph(
        self,
        *,
        user_id: str,
        workspace_id: UUID,
        agent_id: UUID,
        graph: GraphDoc,
    ) -> GraphDoc | None:
        async with self._lock:
            _require_member(self._members, user_id, workspace_id)
            current = self._agents.get(agent_id)
            if current is None or current.workspace_id != workspace_id:
                return None
            self._graphs[agent_id] = graph
            self._audit(user_id, workspace_id, "agent.graph_saved", agent_id)
            return graph

    async def create_run(
        self,
        *,
        user_id: str,
        workspace_id: UUID,
        agent_id: UUID,
        run_input: dict[str, Any],
    ) -> RunDetail | None:
        async with self._lock:
            _require_member(self._members, user_id, workspace_id)
            current = self._agents.get(agent_id)
            if current is None or current.workspace_id != workspace_id:
                return None
            graph = self._graphs.get(agent_id, empty_graph())
            if not graph.nodes:
                raise EmptyGraph
            run = _queued_run(agent_id, run_input, _queued_steps(graph))
            self._runs[run.id] = run
            _pending_graphs[run.id] = graph
            self._audit(user_id, workspace_id, "run.created", run.id)
            return run

    def drive_run(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID, run_id: UUID
    ) -> AsyncIterator[str]:
        return _drive_run(
            user_id=user_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            run_id=run_id,
            load=self.get_run,
            publish=self._publish_run,
            sandbox=self._sandbox,
        )

    async def _publish_run(self, updated: RunDetail) -> None:
        async with self._lock:
            self._runs[updated.id] = updated

    async def get_run(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID, run_id: UUID
    ) -> RunDetail | None:
        async with self._lock:
            _require_member(self._members, user_id, workspace_id)
            run = self._runs.get(run_id)
            if run is None or run.agent_id != agent_id:
                return None
            agent = self._agents.get(agent_id)
            if agent is None or agent.workspace_id != workspace_id:
                return None
            return run

    async def list_runs(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID
    ) -> list[RunSummary] | None:
        async with self._lock:
            _require_member(self._members, user_id, workspace_id)
            agent = self._agents.get(agent_id)
            if agent is None or agent.workspace_id != workspace_id:
                return None
            found = [run for run in self._runs.values() if run.agent_id == agent_id]
        found.sort(key=lambda item: (item.started_at, str(item.id)), reverse=True)
        return [_summary(run) for run in found[:10]]

    def _audit(
        self, user_id: str, workspace_id: UUID, action: str, agent_id: UUID
    ) -> None:
        self.audits.append((action, user_id, str(workspace_id), str(agent_id)))


class SqlAgentStore:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        sandbox: Sandbox | None = None,
    ) -> None:
        self._sessions = sessions
        self._sandbox: Sandbox = sandbox if sandbox is not None else DockerSandbox()

    async def create(
        self, *, user_id: str, workspace_id: UUID, name: str, description: str
    ) -> Agent:
        now = datetime.now(UTC)
        agent_id = uuid4()
        async with self._sessions() as session, session.begin():
            await _bind_user(session, user_id)
            await _require_member_row(session, user_id, workspace_id)
            await session.execute(
                insert(AgentRow).values(
                    id=agent_id,
                    workspace_id=workspace_id,
                    name=name,
                    description=description,
                    status=DRAFT,
                    current_version_id=None,
                    created_at=now,
                )
            )
            await _audit(
                session,
                user_id=user_id,
                workspace_id=workspace_id,
                action="agent.created",
                agent_id=agent_id,
                ts=now,
            )
        return _agent(
            agent_id=agent_id,
            workspace_id=workspace_id,
            name=name,
            description=description,
            status=DRAFT,
            current_version_id=None,
            created_at=now,
        )

    async def list_for_workspace(
        self, *, user_id: str, workspace_id: UUID
    ) -> list[Agent]:
        async with self._sessions() as session, session.begin():
            await _bind_user(session, user_id)
            await _require_member_row(session, user_id, workspace_id)
            rows = (
                await session.scalars(
                    select(AgentRow)
                    .where(AgentRow.workspace_id == workspace_id)
                    .order_by(AgentRow.created_at.desc())
                )
            ).all()
            return [_agent_from_row(row) for row in rows]

    async def get(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID
    ) -> Agent | None:
        async with self._sessions() as session, session.begin():
            await _bind_user(session, user_id)
            await _require_member_row(session, user_id, workspace_id)
            row = await _owned_row(session, workspace_id, agent_id)
            if row is None:
                return None
            return _agent_from_row(row)

    async def update(
        self,
        *,
        user_id: str,
        workspace_id: UUID,
        agent_id: UUID,
        changes: dict[str, str],
    ) -> Agent | None:
        now = datetime.now(UTC)
        async with self._sessions() as session, session.begin():
            await _bind_user(session, user_id)
            await _require_member_row(session, user_id, workspace_id)
            row = await _owned_row(session, workspace_id, agent_id)
            if row is None:
                return None
            await session.execute(
                sql_update(AgentRow).where(AgentRow.id == agent_id).values(**changes)
            )
            await _audit(
                session,
                user_id=user_id,
                workspace_id=workspace_id,
                action="agent.updated",
                agent_id=agent_id,
                ts=now,
            )
            await session.refresh(row)
            return _agent_from_row(row)

    async def delete(self, *, user_id: str, workspace_id: UUID, agent_id: UUID) -> bool:
        now = datetime.now(UTC)
        async with self._sessions() as session, session.begin():
            await _bind_user(session, user_id)
            await _require_member_row(session, user_id, workspace_id)
            row = await _owned_row(session, workspace_id, agent_id)
            if row is None:
                return False
            await _audit(
                session,
                user_id=user_id,
                workspace_id=workspace_id,
                action="agent.deleted",
                agent_id=agent_id,
                ts=now,
            )
            await session.execute(delete(AgentRow).where(AgentRow.id == agent_id))
            return True

    async def get_graph(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID
    ) -> GraphDoc | None:
        async with self._sessions() as session, session.begin():
            await _bind_user(session, user_id)
            await _require_member_row(session, user_id, workspace_id)
            row = await _owned_row(session, workspace_id, agent_id)
            if row is None:
                return None
            if row.draft_graph is None:
                return empty_graph()
            return GraphDoc.model_validate(row.draft_graph)

    async def save_graph(
        self,
        *,
        user_id: str,
        workspace_id: UUID,
        agent_id: UUID,
        graph: GraphDoc,
    ) -> GraphDoc | None:
        now = datetime.now(UTC)
        async with self._sessions() as session, session.begin():
            await _bind_user(session, user_id)
            await _require_member_row(session, user_id, workspace_id)
            row = await _owned_row(session, workspace_id, agent_id)
            if row is None:
                return None
            await session.execute(
                sql_update(AgentRow)
                .where(AgentRow.id == agent_id)
                .values(draft_graph=document_json(graph))
            )
            await _audit(
                session,
                user_id=user_id,
                workspace_id=workspace_id,
                action="agent.graph_saved",
                agent_id=agent_id,
                ts=now,
            )
            return graph

    async def create_run(
        self,
        *,
        user_id: str,
        workspace_id: UUID,
        agent_id: UUID,
        run_input: dict[str, Any],
    ) -> RunDetail | None:
        now = datetime.now(UTC)
        async with self._sessions() as session, session.begin():
            await _bind_user(session, user_id)
            await _require_member_row(session, user_id, workspace_id)
            row = await _owned_row(session, workspace_id, agent_id)
            if row is None:
                return None
            graph = (
                empty_graph()
                if row.draft_graph is None
                else GraphDoc.model_validate(row.draft_graph)
            )
            if not graph.nodes:
                raise EmptyGraph
            run = _queued_run(agent_id, run_input, _queued_steps(graph), now=now)
            await session.execute(
                insert(RunRow).values(
                    id=run.id,
                    workspace_id=workspace_id,
                    agent_id=agent_id,
                    version_id=None,
                    status=run.status,
                    trigger=run.trigger,
                    started_at=run.started_at,
                    finished_at=run.finished_at,
                    cost_usd=None,
                    input=run.input,
                )
            )
            await session.execute(
                insert(RunStepRow).values(
                    [_step_row(step, run.id, workspace_id) for step in run.steps]
                )
            )
            await _audit(
                session,
                user_id=user_id,
                workspace_id=workspace_id,
                action="run.created",
                agent_id=run.id,
                ts=now,
            )
        _pending_graphs[run.id] = graph
        return run

    def drive_run(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID, run_id: UUID
    ) -> AsyncIterator[str]:
        return _drive_run(
            user_id=user_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            run_id=run_id,
            load=self.get_run,
            publish=lambda updated: self._publish_run(
                user_id=user_id, workspace_id=workspace_id, updated=updated
            ),
            sandbox=self._sandbox,
        )

    async def _publish_run(
        self, *, user_id: str, workspace_id: UUID, updated: RunDetail
    ) -> None:
        async with self._sessions() as session, session.begin():
            await _bind_user(session, user_id)
            await session.execute(
                sql_update(RunRow)
                .where(
                    RunRow.id == updated.id,
                    RunRow.workspace_id == workspace_id,
                )
                .values(status=updated.status, finished_at=updated.finished_at)
            )
            for step in updated.steps:
                await session.execute(
                    sql_update(RunStepRow)
                    .where(RunStepRow.id == step.id)
                    .values(
                        status=step.status,
                        stdout=step.stdout,
                        stderr=step.stderr,
                        exit_code=step.exit_code,
                        duration_ms=step.duration_ms,
                        error=(
                            None
                            if step.error_message is None
                            else {"message": step.error_message}
                        ),
                    )
                )

    async def get_run(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID, run_id: UUID
    ) -> RunDetail | None:
        async with self._sessions() as session, session.begin():
            await _bind_user(session, user_id)
            await _require_member_row(session, user_id, workspace_id)
            if await _owned_row(session, workspace_id, agent_id) is None:
                return None
            row = await session.get(RunRow, run_id)
            if (
                row is None
                or row.agent_id != agent_id
                or row.workspace_id != workspace_id
            ):
                return None
            steps = (
                await session.scalars(
                    select(RunStepRow)
                    .where(RunStepRow.run_id == run_id)
                    .order_by(RunStepRow.ordinal)
                )
            ).all()
            return _detail_from_row(row, list(steps))

    async def list_runs(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID
    ) -> list[RunSummary] | None:
        async with self._sessions() as session, session.begin():
            await _bind_user(session, user_id)
            await _require_member_row(session, user_id, workspace_id)
            if await _owned_row(session, workspace_id, agent_id) is None:
                return None
            rows = (
                await session.scalars(
                    select(RunRow)
                    .where(
                        RunRow.agent_id == agent_id,
                        RunRow.workspace_id == workspace_id,
                    )
                    .order_by(RunRow.started_at.desc(), RunRow.id.desc())
                    .limit(10)
                )
            ).all()
            return [_summary_from_row(row) for row in rows]


def get_agent_store() -> AgentStore:
    try:
        sessions = get_sessionmaker()
    except RuntimeError as exc:
        raise HTTPException(
            status_code=500, detail="Database is not configured"
        ) from exc
    return SqlAgentStore(sessions)


router = APIRouter(tags=["agents"])


@router.get("/workspaces/{workspace_id}/agents")
async def list_agents(
    workspace_id: UUID,
    token: AccessToken = Depends(require_access_token),
    store: AgentStore = Depends(get_agent_store),
) -> list[Agent]:
    try:
        return await store.list_for_workspace(
            user_id=token.subject, workspace_id=workspace_id
        )
    except MissingWorkspace:
        raise HTTPException(status_code=404, detail="Workspace not found") from None


@router.post("/workspaces/{workspace_id}/agents", status_code=201)
async def create_agent(
    workspace_id: UUID,
    body: AgentCreate,
    token: AccessToken = Depends(require_access_token),
    store: AgentStore = Depends(get_agent_store),
) -> Agent:
    try:
        return await store.create(
            user_id=token.subject,
            workspace_id=workspace_id,
            name=body.name,
            description=body.description,
        )
    except MissingWorkspace:
        raise HTTPException(status_code=404, detail="Workspace not found") from None


@router.get("/workspaces/{workspace_id}/agents/{agent_id}")
async def get_agent(
    workspace_id: UUID,
    agent_id: UUID,
    token: AccessToken = Depends(require_access_token),
    store: AgentStore = Depends(get_agent_store),
) -> Agent:
    try:
        agent = await store.get(
            user_id=token.subject,
            workspace_id=workspace_id,
            agent_id=agent_id,
        )
    except MissingWorkspace:
        raise HTTPException(status_code=404, detail="Workspace not found") from None
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return agent


@router.patch("/workspaces/{workspace_id}/agents/{agent_id}")
async def update_agent(
    workspace_id: UUID,
    agent_id: UUID,
    body: AgentUpdate,
    token: AccessToken = Depends(require_access_token),
    store: AgentStore = Depends(get_agent_store),
) -> Agent:
    changes = {
        key: value
        for key, value in body.model_dump(exclude_unset=True).items()
        if isinstance(value, str)
    }
    if not changes:
        raise HTTPException(status_code=422, detail="No changes")
    try:
        agent = await store.update(
            user_id=token.subject,
            workspace_id=workspace_id,
            agent_id=agent_id,
            changes=changes,
        )
    except MissingWorkspace:
        raise HTTPException(status_code=404, detail="Workspace not found") from None
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return agent


@router.get("/workspaces/{workspace_id}/agents/{agent_id}/graph")
async def get_graph(
    workspace_id: UUID,
    agent_id: UUID,
    token: AccessToken = Depends(require_access_token),
    store: AgentStore = Depends(get_agent_store),
) -> GraphDoc:
    try:
        graph = await store.get_graph(
            user_id=token.subject,
            workspace_id=workspace_id,
            agent_id=agent_id,
        )
    except MissingWorkspace:
        raise HTTPException(status_code=404, detail="Workspace not found") from None
    if graph is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return graph


@router.put("/workspaces/{workspace_id}/agents/{agent_id}/graph")
async def put_graph(
    workspace_id: UUID,
    agent_id: UUID,
    body: dict[str, Any],
    token: AccessToken = Depends(require_access_token),
    store: AgentStore = Depends(get_agent_store),
) -> GraphDoc:
    doc, issues = parse_graph(body)
    if doc is None:
        report = ValidationReport(ok=False, issues=issues)
        raise HTTPException(status_code=422, detail=report.model_dump())
    try:
        saved = await store.save_graph(
            user_id=token.subject,
            workspace_id=workspace_id,
            agent_id=agent_id,
            graph=doc,
        )
    except MissingWorkspace:
        raise HTTPException(status_code=404, detail="Workspace not found") from None
    if saved is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return saved


@router.post("/workspaces/{workspace_id}/agents/{agent_id}/graph/validate")
async def validate_graph_route(
    workspace_id: UUID,
    agent_id: UUID,
    body: dict[str, Any],
    token: AccessToken = Depends(require_access_token),
    store: AgentStore = Depends(get_agent_store),
) -> ValidationReport:
    try:
        existing = await store.get_graph(
            user_id=token.subject,
            workspace_id=workspace_id,
            agent_id=agent_id,
        )
    except MissingWorkspace:
        raise HTTPException(status_code=404, detail="Workspace not found") from None
    if existing is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    doc, issues = parse_graph(body)
    return ValidationReport(ok=doc is not None, issues=issues)


@router.post("/workspaces/{workspace_id}/agents/{agent_id}/runs", status_code=202)
async def create_run(
    workspace_id: UUID,
    agent_id: UUID,
    body: RunCreate,
    token: AccessToken = Depends(require_access_token),
    store: AgentStore = Depends(get_agent_store),
) -> RunAccepted:
    try:
        run = await store.create_run(
            user_id=token.subject,
            workspace_id=workspace_id,
            agent_id=agent_id,
            run_input=body.input,
        )
    except MissingWorkspace:
        raise HTTPException(status_code=404, detail="Workspace not found") from None
    except EmptyGraph:
        raise HTTPException(
            status_code=422, detail="Add a node before running"
        ) from None
    if run is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return RunAccepted(run_id=run.id)


@router.get("/workspaces/{workspace_id}/agents/{agent_id}/runs")
async def list_runs(
    workspace_id: UUID,
    agent_id: UUID,
    token: AccessToken = Depends(require_access_token),
    store: AgentStore = Depends(get_agent_store),
) -> list[RunSummary]:
    try:
        runs = await store.list_runs(
            user_id=token.subject,
            workspace_id=workspace_id,
            agent_id=agent_id,
        )
    except MissingWorkspace:
        raise HTTPException(status_code=404, detail="Workspace not found") from None
    if runs is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return runs


@router.get("/workspaces/{workspace_id}/agents/{agent_id}/runs/{run_id}")
async def get_run(
    workspace_id: UUID,
    agent_id: UUID,
    run_id: UUID,
    token: AccessToken = Depends(require_access_token),
    store: AgentStore = Depends(get_agent_store),
) -> RunDetail:
    try:
        run = await store.get_run(
            user_id=token.subject,
            workspace_id=workspace_id,
            agent_id=agent_id,
            run_id=run_id,
        )
    except MissingWorkspace:
        raise HTTPException(status_code=404, detail="Workspace not found") from None
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


@router.get("/workspaces/{workspace_id}/agents/{agent_id}/runs/{run_id}/stream")
async def stream_run(
    workspace_id: UUID,
    agent_id: UUID,
    run_id: UUID,
    token: AccessToken = Depends(require_access_token),
    store: AgentStore = Depends(get_agent_store),
) -> StreamingResponse:
    try:
        run = await store.get_run(
            user_id=token.subject,
            workspace_id=workspace_id,
            agent_id=agent_id,
            run_id=run_id,
        )
    except MissingWorkspace:
        raise HTTPException(status_code=404, detail="Workspace not found") from None
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return StreamingResponse(
        store.drive_run(
            user_id=token.subject,
            workspace_id=workspace_id,
            agent_id=agent_id,
            run_id=run_id,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.delete("/workspaces/{workspace_id}/agents/{agent_id}", status_code=204)
async def delete_agent(
    workspace_id: UUID,
    agent_id: UUID,
    token: AccessToken = Depends(require_access_token),
    store: AgentStore = Depends(get_agent_store),
) -> None:
    try:
        deleted = await store.delete(
            user_id=token.subject,
            workspace_id=workspace_id,
            agent_id=agent_id,
        )
    except MissingWorkspace:
        raise HTTPException(status_code=404, detail="Workspace not found") from None
    if not deleted:
        raise HTTPException(status_code=404, detail="Agent not found")


def _queued_steps(graph: GraphDoc) -> list[RunStep]:
    steps: list[RunStep] = []
    for ordinal, node in enumerate(graph.nodes, start=1):
        runtime: Literal["python", "node"] | None = None
        if isinstance(node, RuntimeNode):
            runtime = node.runtime
        steps.append(
            RunStep(
                id=uuid4(),
                ordinal=ordinal,
                node_id=node.id,
                title=node.title,
                kind=node.kind,
                runtime=runtime,
                status="queued",
                attempt=0,
            )
        )
    return steps


def _queued_run(
    agent_id: UUID,
    run_input: dict[str, Any],
    steps: list[RunStep],
    now: datetime | None = None,
) -> RunDetail:
    return RunDetail(
        id=uuid4(),
        agent_id=agent_id,
        status="queued",
        trigger="test",
        started_at=datetime.now(UTC) if now is None else now,
        finished_at=None,
        cost_usd=None,
        version_id=None,
        input=run_input,
        steps=steps,
    )


def _summary(run: RunDetail) -> RunSummary:
    return RunSummary(
        id=run.id,
        agent_id=run.agent_id,
        status=run.status,
        trigger=run.trigger,
        started_at=run.started_at,
        finished_at=run.finished_at,
        cost_usd=run.cost_usd,
    )


def _cost_usd(value: Decimal | None) -> float | None:
    if value is None:
        return None
    return float(value)


def _summary_from_row(row: RunRow) -> RunSummary:
    return RunSummary(
        id=row.id,
        agent_id=row.agent_id,
        status=row.status,
        trigger=row.trigger,
        started_at=row.started_at,
        finished_at=row.finished_at,
        cost_usd=_cost_usd(row.cost_usd),
    )


def _detail_from_row(row: RunRow, steps: list[RunStepRow]) -> RunDetail:
    return RunDetail(
        id=row.id,
        agent_id=row.agent_id,
        status=row.status,
        trigger=row.trigger,
        started_at=row.started_at,
        finished_at=row.finished_at,
        cost_usd=_cost_usd(row.cost_usd),
        version_id=row.version_id,
        input=row.input,
        steps=[
            RunStep(
                id=step.id,
                ordinal=step.ordinal,
                node_id=step.node_id,
                title=step.title,
                kind=_kind(step.kind),
                runtime=_runtime(step.runtime),
                status=step.status,
                attempt=step.attempt,
                stdout=step.stdout or "",
                stderr=step.stderr or "",
                exit_code=step.exit_code,
                duration_ms=step.duration_ms,
                error_message=_error_message(step.error),
            )
            for step in steps
        ],
    )


def _error_message(value: dict[str, object] | None) -> str | None:
    if value is None:
        return None
    message = value.get("message")
    if isinstance(message, str):
        return message
    return None


def _kind(value: str) -> Literal["agent", "runtime"]:
    if value == "agent":
        return "agent"
    if value == "runtime":
        return "runtime"
    message = "Stored step kind is not supported"
    raise ValueError(message)


def _runtime(value: str | None) -> Literal["python", "node"] | None:
    if value is None:
        return None
    if value == "python":
        return "python"
    if value == "node":
        return "node"
    message = "Stored step runtime is not supported"
    raise ValueError(message)


def _step_row(step: RunStep, run_id: UUID, workspace_id: UUID) -> dict[str, Any]:
    return {
        "id": step.id,
        "run_id": run_id,
        "workspace_id": workspace_id,
        "ordinal": step.ordinal,
        "node_id": step.node_id,
        "title": step.title,
        "kind": step.kind,
        "runtime": step.runtime,
        "status": step.status,
        "attempt": step.attempt,
        "stdout": step.stdout,
        "stderr": step.stderr,
        "exit_code": step.exit_code,
        "duration_ms": step.duration_ms,
        "tokens": None,
        "error": (
            None if step.error_message is None else {"message": step.error_message}
        ),
        "artefact_ref": None,
    }


def _sse(event: str, payload: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload)}\n\n"


def _step_event(run: RunDetail, step: RunStep) -> dict[str, object]:
    return {
        "run_id": str(run.id),
        "step_id": str(step.id),
        "node_id": step.node_id,
        "node_title": step.title,
        "status": step.status,
        "stdout": step.stdout,
        "stderr": step.stderr,
        "exit_code": step.exit_code,
        "duration_ms": step.duration_ms,
        "error_message": step.error_message,
    }


def _run_event(run: RunDetail) -> dict[str, object]:
    finished = None if run.finished_at is None else run.finished_at.isoformat()
    return {"run_id": str(run.id), "status": run.status, "finished_at": finished}


def _replay(run: RunDetail) -> list[str]:
    events: list[str] = []
    for step in run.steps:
        name = "step.failed" if step.status == "failed" else "step.finished"
        events.append(_sse(name, _step_event(run, step)))
    events.append(_sse("run.finished", _run_event(run)))
    return events


def _other_step(step: RunStep, node: object) -> RunStep:
    if not isinstance(node, RuntimeNode):
        return step.model_copy(
            update={
                "status": "skipped",
                "stderr": "Model steps are not executed in this section.",
                "duration_ms": 0,
            }
        )
    return step.model_copy(
        update={
            "status": "failed",
            "error_message": "Only a strict sandbox can run.",
            "duration_ms": 0,
        }
    )


def _runtime_step(step: RunStep, node: RuntimeNode, sandbox: Sandbox) -> RunStep:
    result = sandbox.run(
        SandboxRequest(
            runtime=node.runtime,
            version=node.version,
            entry=node.entry,
            timeout_ms=min(max(node.timeoutMs, 1), 120_000),
            source=node.source,
        )
    )
    failed = result.error_message is not None or result.exit_code != 0
    return step.model_copy(
        update={
            "status": "failed" if failed else "success",
            "stdout": result.stdout,
            "stderr": result.stderr,
            "exit_code": result.exit_code,
            "duration_ms": result.duration_ms,
            "error_message": result.error_message,
        }
    )


async def _drive(
    run: RunDetail,
    graph: GraphDoc,
    sandbox: Sandbox,
    publish: Callable[[RunDetail], Awaitable[None]],
) -> AsyncIterator[str]:
    if len(run.steps) != len(graph.nodes):
        failed = run.model_copy(
            update={"status": "failed", "finished_at": datetime.now(UTC)}
        )
        await publish(failed)
        yield _sse("run.finished", _run_event(failed))
        return
    steps = list(run.steps)
    for index, node in enumerate(graph.nodes):
        step = steps[index]
        if isinstance(node, RuntimeNode) and node.sandbox == "strict":
            running = step.model_copy(update={"status": "running"})
            steps[index] = running
            current = run.model_copy(update={"status": "running", "steps": steps})
            await publish(current)
            yield _sse("step.started", _step_event(current, running))
            done = await asyncio.to_thread(_runtime_step, step, node, sandbox)
        else:
            done = _other_step(step, node)
        steps[index] = done
        holding = run.model_copy(update={"status": "running", "steps": steps})
        await publish(holding)
        name = "step.failed" if done.status == "failed" else "step.finished"
        yield _sse(name, _step_event(holding, done))
    status = "failed" if any(item.status == "failed" for item in steps) else "success"
    final = run.model_copy(
        update={
            "status": status,
            "finished_at": datetime.now(UTC),
            "steps": steps,
        }
    )
    await publish(final)
    yield _sse("run.finished", _run_event(final))


async def _drive_run(
    *,
    user_id: str,
    workspace_id: UUID,
    agent_id: UUID,
    run_id: UUID,
    load: Callable[..., Awaitable[RunDetail | None]],
    publish: Callable[[RunDetail], Awaitable[None]],
    sandbox: Sandbox,
) -> AsyncIterator[str]:
    run = await load(
        user_id=user_id,
        workspace_id=workspace_id,
        agent_id=agent_id,
        run_id=run_id,
    )
    if run is None:
        return
    if run.status in {"success", "failed"}:
        for event in _replay(run):
            yield event
        return
    async with _driver_guard:
        if run_id in _drivers:
            watching = True
        else:
            _drivers.add(run_id)
            watching = False
    try:
        if watching:
            async for event in _watch(load, user_id, workspace_id, agent_id, run_id):
                yield event
            return
        graph = _pending_graphs.get(run_id)
        if graph is None:
            failed = run.model_copy(
                update={"status": "failed", "finished_at": datetime.now(UTC)}
            )
            await publish(failed)
            yield _sse("run.finished", _run_event(failed))
            return
        async for event in _drive(run, graph, sandbox, publish):
            yield event
    finally:
        if not watching:
            _drivers.discard(run_id)
            _pending_graphs.pop(run_id, None)


async def _watch(
    load: Callable[..., Awaitable[RunDetail | None]],
    user_id: str,
    workspace_id: UUID,
    agent_id: UUID,
    run_id: UUID,
) -> AsyncIterator[str]:
    seen: dict[UUID, str] = {}
    for _ in range(700):
        run = await load(
            user_id=user_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            run_id=run_id,
        )
        if run is None:
            return
        for step in run.steps:
            if seen.get(step.id) == step.status:
                continue
            seen[step.id] = step.status
            if step.status == "queued":
                continue
            name = "step.started" if step.status == "running" else "step.finished"
            if step.status == "failed":
                name = "step.failed"
            yield _sse(name, _step_event(run, step))
        if run.status in {"success", "failed"}:
            yield _sse("run.finished", _run_event(run))
            return
        await asyncio.sleep(0.2)


class _MemorySandbox:
    def run(self, request: SandboxRequest) -> SandboxResult:
        return SandboxResult(
            exit_code=0,
            stdout="ok",
            stderr="",
            duration_ms=1,
            error_message=None,
        )


def _require_member(
    members: set[tuple[UUID, str]], user_id: str, workspace_id: UUID
) -> None:
    if (workspace_id, user_id) not in members:
        raise MissingWorkspace


def _agent(
    *,
    agent_id: UUID,
    workspace_id: UUID,
    name: str,
    description: str,
    status: str,
    current_version_id: UUID | None,
    created_at: datetime,
) -> Agent:
    return Agent(
        id=agent_id,
        workspace_id=workspace_id,
        name=name,
        description=description,
        status=status,
        current_version_id=current_version_id,
        created_at=created_at,
    )


def _agent_from_row(row: AgentRow) -> Agent:
    return _agent(
        agent_id=row.id,
        workspace_id=row.workspace_id,
        name=row.name,
        description=row.description,
        status=row.status,
        current_version_id=row.current_version_id,
        created_at=row.created_at,
    )


async def _bind_user(session: AsyncSession, user_id: str) -> None:
    await session.execute(
        text("SELECT set_config('app.user_id', :user_id, true)"),
        {"user_id": user_id},
    )


async def _require_member_row(
    session: AsyncSession, user_id: str, workspace_id: UUID
) -> None:
    member = await session.get(WorkspaceMemberRow, (workspace_id, user_id))
    if member is None:
        raise MissingWorkspace


async def _owned_row(
    session: AsyncSession, workspace_id: UUID, agent_id: UUID
) -> AgentRow | None:
    row = await session.get(AgentRow, agent_id)
    if row is None or row.workspace_id != workspace_id:
        return None
    return row


async def _audit(
    session: AsyncSession,
    *,
    user_id: str,
    workspace_id: UUID,
    action: str,
    agent_id: UUID,
    ts: datetime,
) -> None:
    await session.execute(
        insert(AuditLogRow).values(
            id=uuid4(),
            workspace_id=workspace_id,
            actor=user_id,
            action=action,
            target=str(agent_id),
            ts=ts,
        )
    )
