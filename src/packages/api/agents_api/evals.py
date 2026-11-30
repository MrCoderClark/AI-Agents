from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from agents_api.agents import (
    AgentStore,
    MissingWorkspace,
    _bind_user,
    _owned_row,
    _require_member_row,
    get_agent_store,
)
from agents_api.auth import AccessToken, require_access_token
from agents_api.db import get_sessionmaker
from agents_api.graph import GraphDoc, RuntimeNode
from agents_api.models import (
    AuditLogRow,
    EvalCaseRow,
    EvalResultRow,
    EvalRunRow,
    EvalSuiteRow,
)
from agents_runtime.sandbox import DockerSandbox, Sandbox, SandboxRequest

_SUITE_NAME = "Suite"
_THRESHOLD = Decimal("1.000")
_JSON_CAP = 20_000
_TAG_CAP = 8
_TAG_LENGTH = 40


class EvalCaseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input: dict[str, Any]
    expected: dict[str, Any]
    tags: list[str] = Field(default_factory=list)


class EvalResult(BaseModel):
    passed: bool
    actual: dict[str, Any]
    duration_ms: int


class EvalCase(BaseModel):
    id: UUID
    suite_id: UUID
    input: dict[str, Any]
    expected: dict[str, Any]
    tags: list[str]
    result: EvalResult | None = None


class EvalSuite(BaseModel):
    id: UUID | None
    agent_id: UUID
    name: str
    threshold: float
    cases: list[EvalCase]
    last_run_at: datetime | None = None
    duration_ms: int | None = None


@dataclass(frozen=True)
class CaseScore:
    case_id: UUID
    passed: bool
    actual: dict[str, Any]
    duration_ms: int


class EvalStore(Protocol):
    async def get_suite(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID
    ) -> EvalSuite | None: ...

    async def add_case(
        self,
        *,
        user_id: str,
        workspace_id: UUID,
        agent_id: UUID,
        case: EvalCaseCreate,
    ) -> EvalCase | None: ...

    async def save_run(
        self,
        *,
        user_id: str,
        workspace_id: UUID,
        agent_id: UUID,
        scores: list[CaseScore],
    ) -> EvalSuite | None: ...


class InMemoryEvalStore:
    def __init__(self) -> None:
        self._suites: dict[UUID, EvalSuite] = {}
        self.audits: list[tuple[str, str, str, str]] = []
        self._lock = asyncio.Lock()

    async def get_suite(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID
    ) -> EvalSuite | None:
        del user_id, workspace_id
        async with self._lock:
            found = self._suites.get(agent_id)
            if found is None:
                return _empty_suite(agent_id)
            return found

    async def add_case(
        self,
        *,
        user_id: str,
        workspace_id: UUID,
        agent_id: UUID,
        case: EvalCaseCreate,
    ) -> EvalCase | None:
        async with self._lock:
            current = self._suites.get(agent_id)
            if current is None or current.id is None:
                current = EvalSuite(
                    id=uuid4(),
                    agent_id=agent_id,
                    name=_SUITE_NAME,
                    threshold=float(_THRESHOLD),
                    cases=[],
                )
            suite_id = current.id
            if suite_id is None:
                return None
            saved = EvalCase(
                id=uuid4(),
                suite_id=suite_id,
                input=case.input,
                expected=case.expected,
                tags=list(case.tags),
            )
            self._suites[agent_id] = current.model_copy(
                update={"cases": [*current.cases, saved]}
            )
            self.audits.append(
                ("eval.case_created", user_id, str(workspace_id), str(saved.id))
            )
            return saved

    async def save_run(
        self,
        *,
        user_id: str,
        workspace_id: UUID,
        agent_id: UUID,
        scores: list[CaseScore],
    ) -> EvalSuite | None:
        async with self._lock:
            current = self._suites.get(agent_id)
            if current is None or current.id is None:
                return None
            by_id = {score.case_id: score for score in scores}
            cases: list[EvalCase] = []
            for case in current.cases:
                score = by_id.get(case.id)
                if score is None:
                    cases.append(case)
                    continue
                cases.append(
                    case.model_copy(
                        update={
                            "result": EvalResult(
                                passed=score.passed,
                                actual=score.actual,
                                duration_ms=score.duration_ms,
                            )
                        }
                    )
                )
            duration = sum(score.duration_ms for score in scores)
            updated = current.model_copy(
                update={
                    "cases": cases,
                    "last_run_at": datetime.now(UTC),
                    "duration_ms": duration,
                }
            )
            self._suites[agent_id] = updated
            self.audits.append(
                ("eval.run_finished", user_id, str(workspace_id), str(current.id))
            )
            return updated


class SqlEvalStore:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def get_suite(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID
    ) -> EvalSuite | None:
        async with self._sessions() as session, session.begin():
            await _bind_user(session, user_id)
            await _require_member_row(session, user_id, workspace_id)
            return await _load_suite(session, workspace_id, agent_id)

    async def add_case(
        self,
        *,
        user_id: str,
        workspace_id: UUID,
        agent_id: UUID,
        case: EvalCaseCreate,
    ) -> EvalCase | None:
        now = datetime.now(UTC)
        case_id = uuid4()
        suite_id: UUID | None = None
        async with self._sessions() as session, session.begin():
            await _bind_user(session, user_id)
            await _require_member_row(session, user_id, workspace_id)
            agent = await _owned_row(session, workspace_id, agent_id)
            if agent is None:
                return None
            suite = await _suite_row(session, workspace_id, agent_id)
            if suite is None:
                suite_id = uuid4()
                await session.execute(
                    insert(EvalSuiteRow).values(
                        id=suite_id,
                        workspace_id=workspace_id,
                        agent_id=agent_id,
                        name=_SUITE_NAME,
                        threshold=_THRESHOLD,
                    )
                )
            else:
                suite_id = suite.id
            await session.execute(
                insert(EvalCaseRow).values(
                    id=case_id,
                    suite_id=suite_id,
                    workspace_id=workspace_id,
                    input=case.input,
                    expected=case.expected,
                    tags=list(case.tags),
                    created_at=now,
                )
            )
            await session.execute(
                insert(AuditLogRow).values(
                    id=uuid4(),
                    workspace_id=workspace_id,
                    actor=user_id,
                    action="eval.case_created",
                    target=str(case_id),
                    ts=now,
                )
            )
        if suite_id is None:
            return None
        return EvalCase(
            id=case_id,
            suite_id=suite_id,
            input=case.input,
            expected=case.expected,
            tags=list(case.tags),
        )

    async def save_run(
        self,
        *,
        user_id: str,
        workspace_id: UUID,
        agent_id: UUID,
        scores: list[CaseScore],
    ) -> EvalSuite | None:
        now = datetime.now(UTC)
        run_id = uuid4()
        async with self._sessions() as session, session.begin():
            await _bind_user(session, user_id)
            await _require_member_row(session, user_id, workspace_id)
            suite = await _suite_row(session, workspace_id, agent_id)
            if suite is None:
                return None
            rows = await _case_rows(session, workspace_id, suite.id)
            known = {row.id for row in rows}
            if any(score.case_id not in known for score in scores):
                return None
            duration = sum(score.duration_ms for score in scores)
            failed = any(not score.passed for score in scores)
            status = "failed" if failed else "success"
            await session.execute(
                insert(EvalRunRow).values(
                    id=run_id,
                    workspace_id=workspace_id,
                    agent_id=agent_id,
                    suite_id=suite.id,
                    status=status,
                    started_at=now,
                    finished_at=now,
                    duration_ms=duration,
                )
            )
            for score in scores:
                await session.execute(
                    insert(EvalResultRow).values(
                        id=uuid4(),
                        workspace_id=workspace_id,
                        eval_run_id=run_id,
                        case_id=score.case_id,
                        passed=score.passed,
                        actual=score.actual,
                        duration_ms=score.duration_ms,
                    )
                )
            await session.execute(
                insert(AuditLogRow).values(
                    id=uuid4(),
                    workspace_id=workspace_id,
                    actor=user_id,
                    action="eval.run_finished",
                    target=str(run_id),
                    ts=now,
                )
            )
            return await _load_suite(session, workspace_id, agent_id)


def get_eval_store() -> EvalStore:
    try:
        sessions = get_sessionmaker()
    except RuntimeError as exc:
        raise HTTPException(
            status_code=500, detail="Database is not configured"
        ) from exc
    return SqlEvalStore(sessions)


router = APIRouter(tags=["evals"])


@router.get("/workspaces/{workspace_id}/agents/{agent_id}/evals")
async def get_evals(
    workspace_id: UUID,
    agent_id: UUID,
    token: AccessToken = Depends(require_access_token),
    agents: AgentStore = Depends(get_agent_store),
    store: EvalStore = Depends(get_eval_store),
) -> EvalSuite:
    await _require_agent(agents, token.subject, workspace_id, agent_id)
    suite = await store.get_suite(
        user_id=token.subject, workspace_id=workspace_id, agent_id=agent_id
    )
    if suite is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return suite


@router.post(
    "/workspaces/{workspace_id}/agents/{agent_id}/evals/cases",
    status_code=201,
)
async def create_eval_case(
    workspace_id: UUID,
    agent_id: UUID,
    body: EvalCaseCreate,
    token: AccessToken = Depends(require_access_token),
    agents: AgentStore = Depends(get_agent_store),
    store: EvalStore = Depends(get_eval_store),
) -> EvalCase:
    await _require_agent(agents, token.subject, workspace_id, agent_id)
    saved = await store.add_case(
        user_id=token.subject,
        workspace_id=workspace_id,
        agent_id=agent_id,
        case=_clean_case(body),
    )
    if saved is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return saved


def get_eval_sandbox() -> Sandbox:
    return DockerSandbox()


@router.post("/workspaces/{workspace_id}/agents/{agent_id}/evals/run")
async def run_eval_suite(
    workspace_id: UUID,
    agent_id: UUID,
    token: AccessToken = Depends(require_access_token),
    agents: AgentStore = Depends(get_agent_store),
    store: EvalStore = Depends(get_eval_store),
    sandbox: Sandbox = Depends(get_eval_sandbox),
) -> EvalSuite:
    await _require_agent(agents, token.subject, workspace_id, agent_id)
    try:
        graph = await agents.get_graph(
            user_id=token.subject, workspace_id=workspace_id, agent_id=agent_id
        )
    except MissingWorkspace:
        raise HTTPException(status_code=404, detail="Workspace not found") from None
    if graph is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    if len(graph.nodes) == 0:
        raise HTTPException(status_code=422, detail="Add a node before running.")
    suite = await store.get_suite(
        user_id=token.subject, workspace_id=workspace_id, agent_id=agent_id
    )
    if suite is None or suite.id is None:
        raise HTTPException(status_code=422, detail="Add a case before running.")
    if len(suite.cases) == 0:
        raise HTTPException(status_code=422, detail="Add a case before running.")
    scores: list[CaseScore] = []
    for case in suite.cases:
        scores.append(await asyncio.to_thread(score_case, graph, case, sandbox))
    saved = await store.save_run(
        user_id=token.subject,
        workspace_id=workspace_id,
        agent_id=agent_id,
        scores=scores,
    )
    if saved is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return saved


async def _require_agent(
    agents: AgentStore, user_id: str, workspace_id: UUID, agent_id: UUID
) -> None:
    try:
        agent = await agents.get(
            user_id=user_id, workspace_id=workspace_id, agent_id=agent_id
        )
    except MissingWorkspace:
        raise HTTPException(status_code=404, detail="Workspace not found") from None
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")


def _clean_case(body: EvalCaseCreate) -> EvalCaseCreate:
    return body.model_copy(
        update={
            "input": _object(body.input, "Input"),
            "expected": _object(body.expected, "Expected output"),
            "tags": _tags(body.tags),
        }
    )


def _object(value: dict[str, Any], label: str) -> dict[str, Any]:
    if len(value) == 0:
        raise HTTPException(status_code=422, detail=f"{label} is required.")
    encoded = json.dumps(value)
    if len(encoded) > _JSON_CAP:
        raise HTTPException(
            status_code=422,
            detail=f"{label} must be {_JSON_CAP} characters or fewer.",
        )
    return value


def _tags(values: list[str]) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in values:
        tag = raw.strip()
        if tag == "" or tag in seen:
            continue
        if len(tag) > _TAG_LENGTH:
            raise HTTPException(
                status_code=422,
                detail=f"A tag must be {_TAG_LENGTH} characters or fewer.",
            )
        seen.add(tag)
        cleaned.append(tag)
    if len(cleaned) > _TAG_CAP:
        raise HTTPException(status_code=422, detail=f"A case can have {_TAG_CAP} tags.")
    return cleaned


def _empty_suite(agent_id: UUID) -> EvalSuite:
    return EvalSuite(
        id=None,
        agent_id=agent_id,
        name=_SUITE_NAME,
        threshold=float(_THRESHOLD),
        cases=[],
    )


async def _suite_row(
    session: AsyncSession, workspace_id: UUID, agent_id: UUID
) -> EvalSuiteRow | None:
    return await session.scalar(
        select(EvalSuiteRow).where(
            EvalSuiteRow.agent_id == agent_id,
            EvalSuiteRow.workspace_id == workspace_id,
        )
    )


async def _case_rows(
    session: AsyncSession, workspace_id: UUID, suite_id: UUID
) -> Sequence[EvalCaseRow]:
    return (
        await session.scalars(
            select(EvalCaseRow)
            .where(
                EvalCaseRow.suite_id == suite_id,
                EvalCaseRow.workspace_id == workspace_id,
            )
            .order_by(EvalCaseRow.created_at, EvalCaseRow.id)
        )
    ).all()


async def _load_suite(
    session: AsyncSession, workspace_id: UUID, agent_id: UUID
) -> EvalSuite | None:
    if await _owned_row(session, workspace_id, agent_id) is None:
        return None
    suite = await _suite_row(session, workspace_id, agent_id)
    if suite is None:
        return _empty_suite(agent_id)
    rows = await _case_rows(session, workspace_id, suite.id)
    run = await session.scalar(
        select(EvalRunRow)
        .where(
            EvalRunRow.suite_id == suite.id,
            EvalRunRow.workspace_id == workspace_id,
        )
        .order_by(EvalRunRow.finished_at.desc(), EvalRunRow.id.desc())
        .limit(1)
    )
    results: dict[UUID, EvalResultRow] = {}
    last_run_at: datetime | None = None
    duration_ms: int | None = None
    if run is not None:
        last_run_at = run.finished_at
        duration_ms = run.duration_ms
        found = (
            await session.scalars(
                select(EvalResultRow).where(EvalResultRow.eval_run_id == run.id)
            )
        ).all()
        results = {row.case_id: row for row in found}
    return _suite_from_row(suite, rows, results, last_run_at, duration_ms)


def _suite_from_row(
    suite: EvalSuiteRow,
    rows: Sequence[EvalCaseRow],
    results: dict[UUID, EvalResultRow],
    last_run_at: datetime | None,
    duration_ms: int | None,
) -> EvalSuite:
    cases: list[EvalCase] = []
    for row in rows:
        score = results.get(row.id)
        result = None if score is None else _result_from_row(score)
        cases.append(
            EvalCase(
                id=row.id,
                suite_id=row.suite_id,
                input=row.input,
                expected=row.expected,
                tags=list(row.tags),
                result=result,
            )
        )
    return EvalSuite(
        id=suite.id,
        agent_id=suite.agent_id,
        name=suite.name,
        threshold=float(suite.threshold),
        cases=cases,
        last_run_at=last_run_at,
        duration_ms=duration_ms,
    )


def _result_from_row(row: EvalResultRow) -> EvalResult:
    return EvalResult(
        passed=row.passed,
        actual=row.actual,
        duration_ms=row.duration_ms,
    )


@dataclass(frozen=True)
class _RunOutput:
    text: str
    error: str | None
    duration_ms: int
    finished: bool


def score_case(graph: GraphDoc, case: EvalCase, sandbox: Sandbox) -> CaseScore:
    output = _execute(graph, sandbox)
    matched = _normalize(output.text) == _normalize(_field_text(case.expected))
    passed = matched and output.finished
    visible = output.text
    if not passed and output.error:
        if output.text == "":
            visible = output.error
        else:
            visible = f"{output.text.rstrip()}\n{output.error}"
    return CaseScore(
        case_id=case.id,
        passed=passed,
        actual={"text": visible},
        duration_ms=output.duration_ms,
    )


def _execute(graph: GraphDoc, sandbox: Sandbox) -> _RunOutput:
    chunks: list[str] = []
    errors: list[str] = []
    duration = 0
    finished = True
    saw_runtime = False
    for node in graph.nodes:
        if not isinstance(node, RuntimeNode):
            continue
        saw_runtime = True
        if node.sandbox != "strict":
            finished = False
            errors.append("Only a strict sandbox can run.")
            continue
        result = sandbox.run(
            SandboxRequest(
                runtime=node.runtime,
                version=node.version,
                entry=node.entry,
                timeout_ms=min(max(node.timeoutMs, 1), 120_000),
                source=node.source,
            )
        )
        duration += result.duration_ms
        if result.exit_code is None:
            finished = False
        if result.stdout:
            chunks.append(result.stdout)
        if result.error_message:
            errors.append(result.error_message)
    if not saw_runtime:
        finished = False
        errors.append("Add a runtime node before running.")
    error = "\n".join(errors) if errors else None
    return _RunOutput("".join(chunks), error, duration, finished)


def _normalize(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n").strip()


def _field_text(value: dict[str, Any]) -> str:
    text = value.get("text")
    if isinstance(text, str):
        return text
    return json.dumps(value, sort_keys=True)
