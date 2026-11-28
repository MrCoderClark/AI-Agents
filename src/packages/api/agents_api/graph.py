from typing import Annotated, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

type JsonValue = (
    str | int | float | bool | None | list["JsonValue"] | dict[str, "JsonValue"]
)

OnError = Literal["retry", "escalate", "continue"]
RuntimeKind = Literal["python", "node"]
SandboxProfile = Literal["strict", "network", "open"]
_NODE_WARNING = 150
_NODE_CEILING = 200
_VERSIONS: dict[RuntimeKind, str] = {"python": "3.13", "node": "24"}


class GraphIssue(BaseModel):
    severity: Literal["warning", "error"]
    nodeId: str | None = None
    path: str
    message: str


class ValidationReport(BaseModel):
    ok: bool
    issues: list[GraphIssue]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Position(_Strict):
    x: float
    y: float


class Viewport(_Strict):
    x: float
    y: float
    zoom: float = Field(gt=0)


class _Node(_Strict):
    id: str = Field(min_length=1)
    title: str
    position: Position
    onError: OnError
    timeoutMs: int


class AgentNode(_Node):
    kind: Literal["agent"]
    model: str
    systemPrompt: str
    temperature: float
    maxTokens: int
    outputSchema: dict[str, JsonValue] | None = None


class RuntimeNode(_Node):
    kind: Literal["runtime"]
    runtime: RuntimeKind
    version: str
    entry: str
    workingDirectory: str
    dependencies: list[str]
    envKeys: list[str]
    tools: list[str]
    sandbox: SandboxProfile
    source: str = ""


Node = Annotated[AgentNode | RuntimeNode, Field(discriminator="kind")]


class GraphEdge(_Strict):
    id: str = Field(min_length=1)
    source: str
    target: str
    sourceHandle: str | None = None
    label: str | None = None


class GraphDoc(_Strict):
    schemaVersion: Literal[1]
    nodes: list[Node]
    edges: list[GraphEdge]
    viewport: Viewport


def empty_graph() -> GraphDoc:
    return GraphDoc(
        schemaVersion=1,
        nodes=[],
        edges=[],
        viewport=Viewport(x=0, y=0, zoom=1),
    )


def document_json(doc: GraphDoc) -> dict[str, object]:
    raw = doc.model_dump(mode="json", exclude_none=True)
    return cast("dict[str, object]", raw)


def parse_graph(value: object) -> tuple[GraphDoc | None, list[GraphIssue]]:
    try:
        doc = GraphDoc.model_validate(value)
    except ValidationError as exc:
        issues = [
            GraphIssue(
                severity="error",
                path=".".join(str(part) for part in error["loc"]) or "graph",
                message=error["msg"],
            )
            for error in exc.errors()
        ]
        return None, issues
    issues = semantic_issues(doc)
    if any(issue.severity == "error" for issue in issues):
        return None, issues
    return doc, issues


def semantic_issues(doc: GraphDoc) -> list[GraphIssue]:
    issues: list[GraphIssue] = []
    if len(doc.nodes) > _NODE_CEILING:
        issues.append(
            GraphIssue(
                severity="error",
                path="nodes",
                message="A graph can hold at most 200 nodes.",
            )
        )
    elif len(doc.nodes) >= _NODE_WARNING:
        issues.append(
            GraphIssue(
                severity="warning",
                path="nodes",
                message="This graph has 150 or more nodes.",
            )
        )

    ids: set[str] = set()
    for node in doc.nodes:
        if node.id in ids:
            issues.append(
                GraphIssue(
                    severity="error",
                    nodeId=node.id,
                    path=f"nodes.{node.id}.id",
                    message="Node id is duplicated.",
                )
            )
        ids.add(node.id)
        issues.extend(_node_issues(node))

    edge_ids: set[str] = set()
    for edge in doc.edges:
        if edge.id in edge_ids:
            issues.append(
                GraphIssue(
                    severity="error",
                    path=f"edges.{edge.id}.id",
                    message="Edge id is duplicated.",
                )
            )
        edge_ids.add(edge.id)
        if edge.source not in ids or edge.target not in ids:
            issues.append(
                GraphIssue(
                    severity="error",
                    path=f"edges.{edge.id}",
                    message="Edge endpoints must be nodes in this graph.",
                )
            )
        if edge.source == edge.target:
            issues.append(
                GraphIssue(
                    severity="error",
                    path=f"edges.{edge.id}",
                    message="An edge cannot connect a node to itself.",
                )
            )
    return issues


def _node_issues(node: Node) -> list[GraphIssue]:
    issues: list[GraphIssue] = []
    path = f"nodes.{node.id}"
    if node.title.strip() == "":
        issues.append(
            GraphIssue(
                severity="error",
                nodeId=node.id,
                path=f"{path}.title",
                message="Title is required.",
            )
        )
    if node.timeoutMs < 1:
        issues.append(
            GraphIssue(
                severity="error",
                nodeId=node.id,
                path=f"{path}.timeoutMs",
                message="Timeout must be a positive number of milliseconds.",
            )
        )
    if isinstance(node, AgentNode):
        if node.model.strip() == "":
            issues.append(
                GraphIssue(
                    severity="warning",
                    nodeId=node.id,
                    path=f"{path}.model",
                    message="Model is empty.",
                )
            )
        if node.temperature < 0 or node.temperature > 2:
            issues.append(
                GraphIssue(
                    severity="error",
                    nodeId=node.id,
                    path=f"{path}.temperature",
                    message="Temperature must be between 0 and 2.",
                )
            )
        if node.maxTokens < 1:
            issues.append(
                GraphIssue(
                    severity="error",
                    nodeId=node.id,
                    path=f"{path}.maxTokens",
                    message="Max tokens must be a positive integer.",
                )
            )
        return issues
    if node.version != _VERSIONS[node.runtime]:
        issues.append(
            GraphIssue(
                severity="error",
                nodeId=node.id,
                path=f"{path}.version",
                message=f"{node.runtime} uses version {_VERSIONS[node.runtime]}.",
            )
        )
    if node.entry.strip() == "":
        issues.append(
            GraphIssue(
                severity="error",
                nodeId=node.id,
                path=f"{path}.entry",
                message="Entry command is required.",
            )
        )
    if "\x00" in node.source:
        issues.append(
            GraphIssue(
                severity="error",
                nodeId=node.id,
                path=f"{path}.source",
                message="Source must be text.",
            )
        )
    elif len(node.source) > 100_000:
        issues.append(
            GraphIssue(
                severity="error",
                nodeId=node.id,
                path=f"{path}.source",
                message="Source must be 100000 characters or fewer.",
            )
        )
    return issues
