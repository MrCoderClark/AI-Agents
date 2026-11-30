from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from agents_api.agents import InMemoryAgentStore, get_agent_store
from agents_api.auth import SigningKeyVerifier, get_verifier
from agents_api.evals import InMemoryEvalStore, get_eval_store
from agents_api.main import app

ISSUER = "http://localhost:3000"
AUDIENCE = "agents-api"


def test_evals_require_a_bearer_token() -> None:
    workspace_id = uuid4()
    agent_id = uuid4()
    with _api(InMemoryAgentStore(), InMemoryEvalStore()) as (client, _private):
        response = client.get(f"/workspaces/{workspace_id}/agents/{agent_id}/evals")
    assert response.status_code == 401


def test_suite_starts_empty_then_keeps_cases_in_order() -> None:
    agents = InMemoryAgentStore()
    evals = InMemoryEvalStore()
    workspace_id = uuid4()
    agents.grant(user_id="user_1", workspace_id=workspace_id)
    with _api(agents, evals) as (client, private_pem):
        created = client.post(
            f"/workspaces/{workspace_id}/agents",
            headers=_auth(private_pem, "user_1"),
            json={"name": "Planner"},
        )
        agent_id = created.json()["id"]
        path = f"/workspaces/{workspace_id}/agents/{agent_id}/evals"
        initial = client.get(path, headers=_auth(private_pem, "user_1"))
        first = client.post(
            f"{path}/cases",
            headers=_auth(private_pem, "user_1"),
            json={"input": {"text": "hello"}, "expected": {"text": "world"}},
        )
        second = client.post(
            f"{path}/cases",
            headers=_auth(private_pem, "user_1"),
            json={
                "input": {"text": "again"},
                "expected": {"text": "ok"},
                "tags": ["  billing ", "billing"],
            },
        )
        listed = client.get(path, headers=_auth(private_pem, "user_1"))
    assert initial.status_code == 200
    assert initial.json()["id"] is None
    assert initial.json()["name"] == "Suite"
    assert initial.json()["threshold"] == 1.0
    assert initial.json()["cases"] == []
    assert first.status_code == 201
    assert second.status_code == 201
    body = listed.json()
    assert body["id"] == first.json()["suite_id"]
    assert [item["input"]["text"] for item in body["cases"]] == ["hello", "again"]
    assert body["cases"][1]["tags"] == ["billing"]
    assert evals.audits[0][0] == "eval.case_created"
    assert evals.audits[0][1] == "user_1"


def test_empty_input_is_rejected() -> None:
    agents = InMemoryAgentStore()
    workspace_id = uuid4()
    agents.grant(user_id="user_1", workspace_id=workspace_id)
    with _api(agents, InMemoryEvalStore()) as (client, private_pem):
        created = client.post(
            f"/workspaces/{workspace_id}/agents",
            headers=_auth(private_pem, "user_1"),
            json={"name": "Planner"},
        )
        response = client.post(
            f"/workspaces/{workspace_id}/agents/{created.json()['id']}/evals/cases",
            headers=_auth(private_pem, "user_1"),
            json={"input": {}, "expected": {"text": "world"}},
        )
    assert response.status_code == 422
    assert response.json()["detail"] == "Input is required."


def test_cases_stay_on_their_agent_and_hide_non_members() -> None:
    agents = InMemoryAgentStore()
    workspace_id = uuid4()
    agents.grant(user_id="user_1", workspace_id=workspace_id)
    with _api(agents, InMemoryEvalStore()) as (client, private_pem):
        first = client.post(
            f"/workspaces/{workspace_id}/agents",
            headers=_auth(private_pem, "user_1"),
            json={"name": "Planner"},
        )
        second = client.post(
            f"/workspaces/{workspace_id}/agents",
            headers=_auth(private_pem, "user_1"),
            json={"name": "Other"},
        )
        agent_id = first.json()["id"]
        other_id = second.json()["id"]
        created = client.post(
            f"/workspaces/{workspace_id}/agents/{agent_id}/evals/cases",
            headers=_auth(private_pem, "user_1"),
            json={"input": {"text": "hello"}, "expected": {"text": "world"}},
        )
        hidden = client.get(
            f"/workspaces/{workspace_id}/agents/{agent_id}/evals",
            headers=_auth(private_pem, "user_2"),
        )
        other = client.get(
            f"/workspaces/{workspace_id}/agents/{other_id}/evals",
            headers=_auth(private_pem, "user_1"),
        )
    assert created.status_code == 201
    assert hidden.status_code == 404
    assert other.json()["cases"] == []


def _token(private_pem: bytes, subject: str) -> str:
    now = datetime.now(UTC)
    encoded = jwt.encode(
        {
            "sub": subject,
            "email": f"{subject}@example.com",
            "iss": ISSUER,
            "aud": AUDIENCE,
            "exp": now + timedelta(minutes=5),
        },
        private_pem,
        algorithm="EdDSA",
    )
    assert isinstance(encoded, str)
    return encoded


def _auth(private_pem: bytes, subject: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {_token(private_pem, subject)}"}


@contextmanager
def _api(
    agents: InMemoryAgentStore, evals: InMemoryEvalStore
) -> Iterator[tuple[TestClient, bytes]]:
    private_key = Ed25519PrivateKey.generate()
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    app.dependency_overrides[get_verifier] = lambda: SigningKeyVerifier(
        public_pem,
        issuer=ISSUER,
        audience=AUDIENCE,
    )
    app.dependency_overrides[get_agent_store] = lambda: agents
    app.dependency_overrides[get_eval_store] = lambda: evals
    try:
        with TestClient(app) as client:
            yield client, private_pem
    finally:
        app.dependency_overrides.clear()
