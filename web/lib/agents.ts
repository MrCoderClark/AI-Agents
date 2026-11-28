import { parseGraph, type GraphDoc } from "@ai-agents/graph";

import type { RunDetail, RunSummary } from "@/lib/run-types";
import { apiFetch } from "@/lib/workspaces";

export type { RunDetail, RunStep, RunSummary } from "@/lib/run-types";

export type Agent = {
  id: string;
  workspace_id: string;
  name: string;
  description: string;
  status: string;
  current_version_id: string | null;
  created_at: string;
};

export async function listAgents(token: string, workspaceId: string): Promise<Agent[]> {
  const response = await apiFetch(token, `/workspaces/${workspaceId}/agents`);
  if (!response.ok) {
    throw new Error("Could not load agents");
  }
  return (await response.json()) as Agent[];
}

type CreateResult =
  | { ok: true; agent: Agent }
  | { ok: false; status: number; message: string };

export async function createAgent(
  token: string,
  workspaceId: string,
  name: string,
  description: string,
): Promise<CreateResult> {
  const response = await apiFetch(token, `/workspaces/${workspaceId}/agents`, {
    method: "POST",
    body: JSON.stringify({ name, description }),
  });
  if (!response.ok) {
    return { ok: false, status: response.status, message: await readError(response) };
  }
  return { ok: true, agent: (await response.json()) as Agent };
}

export async function getAgent(
  token: string,
  workspaceId: string,
  agentId: string,
): Promise<Agent | null> {
  const response = await apiFetch(token, `/workspaces/${workspaceId}/agents/${agentId}`);
  if (response.status === 404) {
    return null;
  }
  if (!response.ok) {
    throw new Error(await readError(response, "Could not load the agent"));
  }
  return (await response.json()) as Agent;
}

export async function getGraph(
  token: string,
  workspaceId: string,
  agentId: string,
): Promise<GraphDoc> {
  const response = await apiFetch(
    token,
    `/workspaces/${workspaceId}/agents/${agentId}/graph`,
  );
  if (!response.ok) {
    throw new Error(await readError(response, "Could not load the graph"));
  }
  const parsed = parseGraph(await response.json());
  if (!parsed.ok) {
    throw new Error("Could not read the graph");
  }
  return parsed.doc;
}

export async function saveGraph(
  token: string,
  workspaceId: string,
  agentId: string,
  graph: unknown,
): Promise<{ ok: true; graph: GraphDoc } | { ok: false; status: number; message: string }> {
  const response = await apiFetch(
    token,
    `/workspaces/${workspaceId}/agents/${agentId}/graph`,
    { method: "PUT", body: JSON.stringify(graph) },
  );
  if (!response.ok) {
    return {
      ok: false,
      status: response.status,
      message: await readError(response, "Could not save the graph"),
    };
  }
  const parsed = parseGraph(await response.json());
  if (!parsed.ok) {
    return { ok: false, status: 502, message: "Could not read the graph" };
  }
  return { ok: true, graph: parsed.doc };
}

export async function createRun(
  token: string,
  workspaceId: string,
  agentId: string,
): Promise<{ ok: true; runId: string } | { ok: false; status: number; message: string }> {
  const response = await apiFetch(
    token,
    `/workspaces/${workspaceId}/agents/${agentId}/runs`,
    {
      method: "POST",
      body: JSON.stringify({ input: {} }),
    },
  );
  if (!response.ok) {
    return {
      ok: false,
      status: response.status,
      message: await readError(response, "Could not start the run"),
    };
  }
  const body = (await response.json()) as { run_id?: string };
  if (!body.run_id) {
    return { ok: false, status: 502, message: "Could not start the run" };
  }
  return { ok: true, runId: body.run_id };
}

export async function listRuns(
  token: string,
  workspaceId: string,
  agentId: string,
): Promise<RunSummary[]> {
  const response = await apiFetch(
    token,
    `/workspaces/${workspaceId}/agents/${agentId}/runs`,
  );
  if (!response.ok) {
    throw new Error(await readError(response, "Could not load runs"));
  }
  return (await response.json()) as RunSummary[];
}

export async function getRun(
  token: string,
  workspaceId: string,
  agentId: string,
  runId: string,
): Promise<RunDetail | null> {
  const response = await apiFetch(
    token,
    `/workspaces/${workspaceId}/agents/${agentId}/runs/${runId}`,
  );
  if (response.status === 404) {
    return null;
  }
  if (!response.ok) {
    throw new Error(await readError(response, "Could not load the run"));
  }
  return (await response.json()) as RunDetail;
}

export async function deleteAgent(
  token: string,
  workspaceId: string,
  agentId: string,
): Promise<{ ok: true } | { ok: false; status: number; message: string }> {
  const response = await apiFetch(
    token,
    `/workspaces/${workspaceId}/agents/${agentId}`,
    { method: "DELETE" },
  );
  if (!response.ok) {
    return { ok: false, status: response.status, message: await readError(response) };
  }
  return { ok: true };
}

async function readError(
  response: Response,
  fallback = "Could not save the agent",
): Promise<string> {
  const body: unknown = await response.json().catch(() => null);
  if (typeof body === "object" && body !== null && "detail" in body) {
    const detail = body.detail;
    if (typeof detail === "string") {
      return detail;
    }
    if (typeof detail === "object" && detail !== null && "issues" in detail) {
      const issues = detail.issues;
      if (Array.isArray(issues)) {
        const first = issues.find(
          (issue) =>
            typeof issue === "object" &&
            issue !== null &&
            "message" in issue &&
            typeof issue.message === "string",
        );
        if (
          first &&
          typeof first === "object" &&
          "message" in first &&
          typeof first.message === "string"
        ) {
          return first.message;
        }
      }
    }
  }
  if (response.status === 422 && fallback === "Could not save the agent") {
    return "Name is required";
  }
  return fallback;
}
