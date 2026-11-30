from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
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
from agents_api.models import AuditLogRow, EvalCaseRow, EvalSuiteRow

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


class EvalCase(BaseModel):
    id: UUID
    suite_id: UUID
    input: dict[str, Any]
    expected: dict[str, Any]
    tags: list[str]


class EvalSuite(BaseModel):
    id: UUID | None
    agent_id: UUID
    name: str
    threshold: float
    cases: list[EvalCase]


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


class SqlEvalStore:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def get_suite(
        self, *, user_id: str, workspace_id: UUID, agent_id: UUID
    ) -> EvalSuite | None:
        async with self._sessions() as session, session.begin():
            await _bind_user(session, user_id)
            await _require_member_row(session, user_id, workspace_id)
            if await _owned_row(session, workspace_id, agent_id) is None:
                return None
            suite = await _suite_row(session, workspace_id, agent_id)
            if suite is None:
                return _empty_suite(agent_id)
            rows = (
                await session.scalars(
                    select(EvalCaseRow)
                    .where(
                        EvalCaseRow.suite_id == suite.id,
                        EvalCaseRow.workspace_id == workspace_id,
                    )
                    .order_by(EvalCaseRow.created_at, EvalCaseRow.id)
                )
            ).all()
            return _suite_from_row(suite, rows)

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


def _suite_from_row(suite: EvalSuiteRow, rows: Sequence[EvalCaseRow]) -> EvalSuite:
    return EvalSuite(
        id=suite.id,
        agent_id=suite.agent_id,
        name=suite.name,
        threshold=float(suite.threshold),
        cases=[
            EvalCase(
                id=row.id,
                suite_id=row.suite_id,
                input=row.input,
                expected=row.expected,
                tags=list(row.tags),
            )
            for row in rows
        ],
    )
