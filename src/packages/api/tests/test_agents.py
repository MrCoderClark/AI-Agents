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
from agents_api.main import app

ISSUER = "http://localhost:3000"
AUDIENCE = "agents-api"


def _runtime_graph() -> dict[str, object]:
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
                "tools": ["git"],
                "sandbox": "strict",
            }
        ],
        "edges": [],
        "viewport": {"x": 0, "y": 0, "zoom": 1},
    }


def test_agents_require_a_bearer_token() -> None:
    store = InMemoryAgentStore()
    workspace_id = uuid4()
    with _api(store) as (client, _private):
        response = client.get(f"/workspaces/{workspace_id}/agents")
    assert response.status_code == 401


def test_create_agent_lists_it_and_records_an_audit() -> None:
    store = InMemoryAgentStore()
    workspace_id = uuid4()
    store.grant(user_id="user_1", workspace_id=workspace_id)
    with _api(store) as (client, private_pem):
        created = client.post(
            f"/workspaces/{workspace_id}/agents",
            headers=_auth(private_pem, "user_1"),
            json={"name": "  Planner  ", "description": " Splits work "},
        )
        listed = client.get(
            f"/workspaces/{workspace_id}/agents",
            headers=_auth(private_pem, "user_1"),
        )
    assert created.status_code == 201
    body = created.json()
    assert body["name"] == "Planner"
    assert body["description"] == "Splits work"
    assert body["status"] == "draft"
    assert body["current_version_id"] is None
    assert [item["name"] for item in listed.json()] == ["Planner"]
    assert store.audits[0][0] == "agent.created"
    assert store.audits[0][1] == "user_1"


def test_list_hides_another_workspace_and_non_members() -> None:
    store = InMemoryAgentStore()
    own_workspace = uuid4()
    other_workspace = uuid4()
    store.grant(user_id="user_1", workspace_id=own_workspace)
    store.grant(user_id="user_2", workspace_id=other_workspace)
    with _api(store) as (client, private_pem):
        client.post(
            f"/workspaces/{own_workspace}/agents",
            headers=_auth(private_pem, "user_1"),
            json={"name": "Ada"},
        )
        hidden = client.get(
            f"/workspaces/{own_workspace}/agents",
            headers=_auth(private_pem, "user_2"),
        )
        own = client.get(
            f"/workspaces/{other_workspace}/agents",
            headers=_auth(private_pem, "user_2"),
        )
    assert hidden.status_code == 404
    assert own.json() == []


def test_blank_name_and_live_status_are_rejected() -> None:
    store = InMemoryAgentStore()
    workspace_id = uuid4()
    store.grant(user_id="user_1", workspace_id=workspace_id)
    with _api(store) as (client, private_pem):
        created = client.post(
            f"/workspaces/{workspace_id}/agents",
            headers=_auth(private_pem, "user_1"),
            json={"name": "Planner"},
        )
        blank = client.post(
            f"/workspaces/{workspace_id}/agents",
            headers=_auth(private_pem, "user_1"),
            json={"name": "   "},
        )
        live = client.patch(
            f"/workspaces/{workspace_id}/agents/{created.json()['id']}",
            headers=_auth(private_pem, "user_1"),
            json={"status": "live"},
        )
    assert blank.status_code == 422
    assert live.status_code == 422


def test_update_and_delete_agent() -> None:
    store = InMemoryAgentStore()
    workspace_id = uuid4()
    store.grant(user_id="user_1", workspace_id=workspace_id)
    with _api(store) as (client, private_pem):
        created = client.post(
            f"/workspaces/{workspace_id}/agents",
            headers=_auth(private_pem, "user_1"),
            json={"name": "Planner"},
        )
        agent_id = created.json()["id"]
        updated = client.patch(
            f"/workspaces/{workspace_id}/agents/{agent_id}",
            headers=_auth(private_pem, "user_1"),
            json={"name": "Reviewer", "status": "paused"},
        )
        deleted = client.delete(
            f"/workspaces/{workspace_id}/agents/{agent_id}",
            headers=_auth(private_pem, "user_1"),
        )
        listed = client.get(
            f"/workspaces/{workspace_id}/agents",
            headers=_auth(private_pem, "user_1"),
        )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Reviewer"
    assert updated.json()["status"] == "paused"
    assert deleted.status_code == 204
    assert listed.json() == []
    assert [item[0] for item in store.audits] == [
        "agent.created",
        "agent.updated",
        "agent.deleted",
    ]


def _keys() -> tuple[bytes, bytes]:
    private = Ed25519PrivateKey.generate()
    private_pem = private.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_pem = private.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return private_pem, public_pem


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
def _api(store: InMemoryAgentStore) -> Iterator[tuple[TestClient, bytes]]:
    private_pem, public_pem = _keys()
    app.dependency_overrides[get_verifier] = lambda: SigningKeyVerifier(
        public_pem,
        issuer=ISSUER,
        audience=AUDIENCE,
    )
    app.dependency_overrides[get_agent_store] = lambda: store
    try:
        with TestClient(app) as client:
            yield client, private_pem
    finally:
        app.dependency_overrides.clear()


def test_graph_starts_empty_then_round_trips() -> None:
    store = InMemoryAgentStore()
    workspace_id = uuid4()
    store.grant(user_id="user_1", workspace_id=workspace_id)
    with _api(store) as (client, private_pem):
        created = client.post(
            f"/workspaces/{workspace_id}/agents",
            headers=_auth(private_pem, "user_1"),
            json={"name": "Planner"},
        )
        agent_id = created.json()["id"]
        path = f"/workspaces/{workspace_id}/agents/{agent_id}/graph"
        initial = client.get(path, headers=_auth(private_pem, "user_1"))
        saved = client.put(
            path,
            headers=_auth(private_pem, "user_1"),
            json=_runtime_graph(),
        )
        loaded = client.get(path, headers=_auth(private_pem, "user_1"))
    assert initial.status_code == 200
    assert initial.json()["nodes"] == []
    assert saved.status_code == 200
    assert saved.json()["nodes"][0]["tools"] == ["git"]
    assert loaded.json()["nodes"][0]["id"] == "runtime-1"
    assert store.audits[-1][0] == "agent.graph_saved"


def test_graph_rejects_a_self_edge_and_hides_non_members() -> None:
    store = InMemoryAgentStore()
    workspace_id = uuid4()
    store.grant(user_id="user_1", workspace_id=workspace_id)
    with _api(store) as (client, private_pem):
        created = client.post(
            f"/workspaces/{workspace_id}/agents",
            headers=_auth(private_pem, "user_1"),
            json={"name": "Planner"},
        )
        agent_id = created.json()["id"]
        path = f"/workspaces/{workspace_id}/agents/{agent_id}/graph"
        graph = _runtime_graph()
        graph["edges"] = [
            {"id": "edge-1", "source": "runtime-1", "target": "runtime-1"}
        ]
        rejected = client.put(
            path,
            headers=_auth(private_pem, "user_1"),
            json=graph,
        )
        hidden = client.get(path, headers=_auth(private_pem, "user_2"))
        report = client.post(
            f"{path}/validate",
            headers=_auth(private_pem, "user_1"),
            json=graph,
        )
    assert rejected.status_code == 422
    assert report.status_code == 200
    assert report.json()["ok"] is False
    assert hidden.status_code == 404


def test_empty_model_is_a_warning_and_still_saves() -> None:
    store = InMemoryAgentStore()
    workspace_id = uuid4()
    store.grant(user_id="user_1", workspace_id=workspace_id)
    graph = {
        "schemaVersion": 1,
        "nodes": [
            {
                "id": "agent-1",
                "kind": "agent",
                "title": "Agent",
                "position": {"x": 0, "y": 0},
                "onError": "retry",
                "timeoutMs": 1000,
                "model": "",
                "systemPrompt": "",
                "temperature": 0.2,
                "maxTokens": 256,
            }
        ],
        "edges": [],
        "viewport": {"x": 0, "y": 0, "zoom": 1},
    }
    with _api(store) as (client, private_pem):
        created = client.post(
            f"/workspaces/{workspace_id}/agents",
            headers=_auth(private_pem, "user_1"),
            json={"name": "Planner"},
        )
        agent_id = created.json()["id"]
        path = f"/workspaces/{workspace_id}/agents/{agent_id}/graph"
        saved = client.put(
            path,
            headers=_auth(private_pem, "user_1"),
            json=graph,
        )
        report = client.post(
            f"{path}/validate",
            headers=_auth(private_pem, "user_1"),
            json=graph,
        )
    assert saved.status_code == 200
    assert report.json()["ok"] is True
    assert report.json()["issues"][0]["severity"] == "warning"


def _two_node_graph() -> dict[str, object]:
    runtime = _runtime_graph()
    nodes = runtime["nodes"]
    assert isinstance(nodes, list)
    return {
        "schemaVersion": 1,
        "nodes": [
            {
                "id": "agent-1",
                "kind": "agent",
                "title": "Planner",
                "position": {"x": 0, "y": 0},
                "onError": "retry",
                "timeoutMs": 1000,
                "model": "gpt",
                "systemPrompt": "",
                "temperature": 0.2,
                "maxTokens": 256,
            },
            nodes[0],
        ],
        "edges": [],
        "viewport": {"x": 0, "y": 0, "zoom": 1},
    }


def test_run_requires_a_node() -> None:
    store = InMemoryAgentStore()
    workspace_id = uuid4()
    store.grant(user_id="user_1", workspace_id=workspace_id)
    with _api(store) as (client, private_pem):
        created = client.post(
            f"/workspaces/{workspace_id}/agents",
            headers=_auth(private_pem, "user_1"),
            json={"name": "Planner"},
        )
        agent_id = created.json()["id"]
        rejected = client.post(
            f"/workspaces/{workspace_id}/agents/{agent_id}/runs",
            headers=_auth(private_pem, "user_1"),
            json={},
        )
    assert rejected.status_code == 422
    assert rejected.json()["detail"] == "Add a node before running"


def test_run_snapshots_nodes_in_order() -> None:
    store = InMemoryAgentStore()
    workspace_id = uuid4()
    store.grant(user_id="user_1", workspace_id=workspace_id)
    graph = _two_node_graph()
    with _api(store) as (client, private_pem):
        created = client.post(
            f"/workspaces/{workspace_id}/agents",
            headers=_auth(private_pem, "user_1"),
            json={"name": "Planner"},
        )
        agent_id = created.json()["id"]
        graph_path = f"/workspaces/{workspace_id}/agents/{agent_id}/graph"
        runs_path = f"/workspaces/{workspace_id}/agents/{agent_id}/runs"
        saved = client.put(
            graph_path,
            headers=_auth(private_pem, "user_1"),
            json=graph,
        )
        started = client.post(
            runs_path,
            headers=_auth(private_pem, "user_1"),
            json={},
        )
        run_id = started.json()["run_id"]
        with client.stream(
            "GET",
            f"{runs_path}/{run_id}/stream",
            headers=_auth(private_pem, "user_1"),
        ) as streamed:
            assert streamed.status_code == 200
            events = "".join(streamed.iter_text())
        loaded = client.get(
            f"{runs_path}/{run_id}",
            headers=_auth(private_pem, "user_1"),
        )
        nodes = graph["nodes"]
        assert isinstance(nodes, list)
        first = nodes[0]
        assert isinstance(first, dict)
        first["title"] = "Renamed"
        client.put(graph_path, headers=_auth(private_pem, "user_1"), json=graph)
        again = client.get(
            f"{runs_path}/{run_id}",
            headers=_auth(private_pem, "user_1"),
        )
        listed = client.get(runs_path, headers=_auth(private_pem, "user_1"))
    assert saved.status_code == 200
    assert started.status_code == 202
    assert "event: step.started" in events
    assert "event: run.finished" in events
    assert loaded.status_code == 200
    body = loaded.json()
    assert body["status"] == "success"
    assert body["trigger"] == "test"
    assert body["version_id"] is None
    assert body["finished_at"] is not None
    assert body["cost_usd"] is None
    assert [step["title"] for step in body["steps"]] == ["Planner", "Python"]
    assert [step["kind"] for step in body["steps"]] == ["agent", "runtime"]
    assert body["steps"][1]["runtime"] == "python"
    assert body["steps"][1]["stdout"] == "ok"
    assert [step["status"] for step in body["steps"]] == ["skipped", "success"]
    assert again.json()["steps"][0]["title"] == "Planner"
    assert listed.json()[0]["id"] == run_id
    assert ("run.created", "user_1", str(workspace_id), run_id) in store.audits
    assert store.audits[-1][0] == "agent.graph_saved"


def test_run_hides_non_members_and_other_agents() -> None:
    store = InMemoryAgentStore()
    workspace_id = uuid4()
    store.grant(user_id="user_1", workspace_id=workspace_id)
    with _api(store) as (client, private_pem):
        created = client.post(
            f"/workspaces/{workspace_id}/agents",
            headers=_auth(private_pem, "user_1"),
            json={"name": "Planner"},
        )
        other = client.post(
            f"/workspaces/{workspace_id}/agents",
            headers=_auth(private_pem, "user_1"),
            json={"name": "Other"},
        )
        agent_id = created.json()["id"]
        other_id = other.json()["id"]
        graph_path = f"/workspaces/{workspace_id}/agents/{agent_id}/graph"
        client.put(
            graph_path,
            headers=_auth(private_pem, "user_1"),
            json=_runtime_graph(),
        )
        hidden = client.post(
            f"/workspaces/{workspace_id}/agents/{agent_id}/runs",
            headers=_auth(private_pem, "user_2"),
            json={},
        )
        started = client.post(
            f"/workspaces/{workspace_id}/agents/{agent_id}/runs",
            headers=_auth(private_pem, "user_1"),
            json={},
        )
        run_id = started.json()["run_id"]
        stranger = client.get(
            f"/workspaces/{workspace_id}/agents/{agent_id}/runs/{run_id}",
            headers=_auth(private_pem, "user_2"),
        )
        wrong_agent = client.get(
            f"/workspaces/{workspace_id}/agents/{other_id}/runs/{run_id}",
            headers=_auth(private_pem, "user_1"),
        )
    assert hidden.status_code == 404
    assert stranger.status_code == 404
    assert wrong_agent.status_code == 404
