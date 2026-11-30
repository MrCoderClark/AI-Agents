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
from agents_api.evals import InMemoryEvalStore, get_eval_sandbox, get_eval_store
from agents_api.main import app
from agents_runtime.sandbox import Sandbox, SandboxRequest, SandboxResult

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


def test_run_scores_stdout_against_the_expected_text() -> None:
    agents = InMemoryAgentStore()
    evals = InMemoryEvalStore()
    workspace_id = uuid4()
    agents.grant(user_id="user_1", workspace_id=workspace_id)
    with _api(agents, evals) as (client, private_pem):
        agent_id = _agent(client, private_pem, workspace_id)
        _save_graph(client, private_pem, workspace_id, agent_id, "strict")
        path = f"/workspaces/{workspace_id}/agents/{agent_id}/evals"
        headers = _auth(private_pem, "user_1")
        client.post(
            f"{path}/cases",
            headers=headers,
            json={"input": {"text": "hello"}, "expected": {"text": "ok"}},
        )
        client.post(
            f"{path}/cases",
            headers=headers,
            json={"input": {"text": "again"}, "expected": {"text": "no"}},
        )
        ran = client.post(f"{path}/run", headers=headers)
        listed = client.get(path, headers=headers)
    assert ran.status_code == 200
    body = listed.json()
    assert [item["result"]["passed"] for item in body["cases"]] == [True, False]
    assert body["cases"][0]["result"]["actual"] == {"text": "ok"}
    assert body["cases"][0]["result"]["duration_ms"] == 1
    assert body["duration_ms"] == 2
    assert body["last_run_at"] is not None
    assert evals.audits[-1][0] == "eval.run_finished"


def test_run_accepts_the_newline_print_adds() -> None:
    agents = InMemoryAgentStore()
    workspace_id = uuid4()
    agents.grant(user_id="user_1", workspace_id=workspace_id)
    sandbox = _FixedSandbox(stdout="hello\n", exit_code=1, error="Container exited 1.")
    with _api(agents, InMemoryEvalStore(), sandbox) as (client, private_pem):
        agent_id = _agent(client, private_pem, workspace_id)
        _save_graph(client, private_pem, workspace_id, agent_id, "strict")
        path = f"/workspaces/{workspace_id}/agents/{agent_id}/evals"
        headers = _auth(private_pem, "user_1")
        client.post(
            f"{path}/cases",
            headers=headers,
            json={"input": {"text": "hello"}, "expected": {"text": "hello"}},
        )
        ran = client.post(f"{path}/run", headers=headers)
    case = ran.json()["cases"][0]
    assert ran.status_code == 200
    assert case["result"]["passed"] is True
    assert case["result"]["actual"] == {"text": "hello\n"}


def test_run_shows_the_container_error_when_the_output_differs() -> None:
    agents = InMemoryAgentStore()
    workspace_id = uuid4()
    agents.grant(user_id="user_1", workspace_id=workspace_id)
    sandbox = _FixedSandbox(stdout="hello\n", exit_code=1, error="Container exited 1.")
    with _api(agents, InMemoryEvalStore(), sandbox) as (client, private_pem):
        agent_id = _agent(client, private_pem, workspace_id)
        _save_graph(client, private_pem, workspace_id, agent_id, "strict")
        path = f"/workspaces/{workspace_id}/agents/{agent_id}/evals"
        headers = _auth(private_pem, "user_1")
        client.post(
            f"{path}/cases",
            headers=headers,
            json={"input": {"text": "hello"}, "expected": {"text": "no"}},
        )
        ran = client.post(f"{path}/run", headers=headers)
    case = ran.json()["cases"][0]
    assert case["result"]["passed"] is False
    assert case["result"]["actual"]["text"] == "hello\nContainer exited 1."


def test_run_requires_a_node_and_a_case() -> None:
    agents = InMemoryAgentStore()
    workspace_id = uuid4()
    agents.grant(user_id="user_1", workspace_id=workspace_id)
    with _api(agents, InMemoryEvalStore()) as (client, private_pem):
        agent_id = _agent(client, private_pem, workspace_id)
        path = f"/workspaces/{workspace_id}/agents/{agent_id}/evals"
        headers = _auth(private_pem, "user_1")
        missing_node = client.post(f"{path}/run", headers=headers)
        client.post(
            f"{path}/cases",
            headers=headers,
            json={"input": {"text": "hello"}, "expected": {"text": "ok"}},
        )
        still_missing = client.post(f"{path}/run", headers=headers)
        _save_graph(client, private_pem, workspace_id, agent_id, "strict")
        ready = client.post(f"{path}/run", headers=headers)
    assert missing_node.status_code == 422
    assert missing_node.json()["detail"] == "Add a node before running."
    assert still_missing.status_code == 422
    assert still_missing.json()["detail"] == "Add a node before running."
    assert ready.status_code == 200


def test_run_refuses_a_sandbox_that_is_not_strict() -> None:
    agents = InMemoryAgentStore()
    workspace_id = uuid4()
    agents.grant(user_id="user_1", workspace_id=workspace_id)
    with _api(agents, InMemoryEvalStore(), _BoomSandbox()) as (client, private_pem):
        agent_id = _agent(client, private_pem, workspace_id)
        _save_graph(client, private_pem, workspace_id, agent_id, "network")
        path = f"/workspaces/{workspace_id}/agents/{agent_id}/evals"
        headers = _auth(private_pem, "user_1")
        client.post(
            f"{path}/cases",
            headers=headers,
            json={"input": {"text": "hello"}, "expected": {"text": "ok"}},
        )
        ran = client.post(f"{path}/run", headers=headers)
    case = ran.json()["cases"][0]
    assert ran.status_code == 200
    assert case["result"]["passed"] is False
    assert case["result"]["actual"] == {"text": "Only a strict sandbox can run."}


def test_run_hides_non_members() -> None:
    agents = InMemoryAgentStore()
    workspace_id = uuid4()
    agents.grant(user_id="user_1", workspace_id=workspace_id)
    with _api(agents, InMemoryEvalStore()) as (client, private_pem):
        agent_id = _agent(client, private_pem, workspace_id)
        hidden = client.post(
            f"/workspaces/{workspace_id}/agents/{agent_id}/evals/run",
            headers=_auth(private_pem, "user_2"),
        )
    assert hidden.status_code == 404


def _agent(client: TestClient, private_pem: bytes, workspace_id: object) -> str:
    created = client.post(
        f"/workspaces/{workspace_id}/agents",
        headers=_auth(private_pem, "user_1"),
        json={"name": "Planner"},
    )
    assert created.status_code == 201
    agent_id = created.json()["id"]
    assert isinstance(agent_id, str)
    return agent_id


def _save_graph(
    client: TestClient,
    private_pem: bytes,
    workspace_id: object,
    agent_id: str,
    sandbox: str,
) -> None:
    saved = client.put(
        f"/workspaces/{workspace_id}/agents/{agent_id}/graph",
        headers=_auth(private_pem, "user_1"),
        json=_runtime_graph(sandbox),
    )
    assert saved.status_code == 200


def _runtime_graph(sandbox: str) -> dict[str, object]:
    return {
        "schemaVersion": 1,
        "nodes": [
            {
                "id": "runtime-1",
                "kind": "runtime",
                "title": "Python",
                "position": {"x": 10, "y": 20},
                "onError": "retry",
                "timeoutMs": 60000,
                "runtime": "python",
                "version": "3.13",
                "entry": "uv run main.py",
                "workingDirectory": "",
                "dependencies": [],
                "envKeys": [],
                "tools": [],
                "sandbox": sandbox,
                "source": "print('ok')",
            }
        ],
        "edges": [],
        "viewport": {"x": 0, "y": 0, "zoom": 1},
    }


class _MemorySandbox:
    def run(self, request: SandboxRequest) -> SandboxResult:
        del request
        return SandboxResult(
            exit_code=0,
            stdout="ok",
            stderr="",
            duration_ms=1,
            error_message=None,
        )


class _FixedSandbox:
    def __init__(
        self, *, stdout: str, exit_code: int | None, error: str | None
    ) -> None:
        self._stdout = stdout
        self._exit_code = exit_code
        self._error = error

    def run(self, request: SandboxRequest) -> SandboxResult:
        del request
        return SandboxResult(
            exit_code=self._exit_code,
            stdout=self._stdout,
            stderr="",
            duration_ms=1,
            error_message=self._error,
        )


class _BoomSandbox:
    def run(self, request: SandboxRequest) -> SandboxResult:
        del request
        message = "The sandbox ran"
        raise AssertionError(message)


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
    agents: InMemoryAgentStore,
    evals: InMemoryEvalStore,
    sandbox: Sandbox | None = None,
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
    app.dependency_overrides[get_eval_sandbox] = lambda: (
        _MemorySandbox() if sandbox is None else sandbox
    )
    try:
        with TestClient(app) as client:
            yield client, private_pem
    finally:
        app.dependency_overrides.clear()
