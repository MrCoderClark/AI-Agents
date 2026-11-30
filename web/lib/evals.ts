import { apiFetch } from "@/lib/workspaces";

export type EvalResult = {
  passed: boolean;
  actual: Record<string, unknown>;
  duration_ms: number;
};

export type EvalCase = {
  id: string;
  suite_id: string;
  input: Record<string, unknown>;
  expected: Record<string, unknown>;
  tags: string[];
  result: EvalResult | null;
};

export type EvalSuite = {
  id: string | null;
  agent_id: string;
  name: string;
  threshold: number;
  cases: EvalCase[];
  last_run_at: string | null;
  duration_ms: number | null;
};

export function caseText(value: Record<string, unknown>): string {
  const text = value.text;
  if (typeof text === "string") {
    return text;
  }
  return JSON.stringify(value);
}

export async function getEvalSuite(
  token: string,
  workspaceId: string,
  agentId: string,
): Promise<EvalSuite> {
  const response = await apiFetch(
    token,
    `/workspaces/${workspaceId}/agents/${agentId}/evals`,
  );
  if (!response.ok) {
    throw new Error(await readError(response, "Could not load evals"));
  }
  return (await response.json()) as EvalSuite;
}

type CreateResult =
  | { ok: true; evalCase: EvalCase }
  | { ok: false; status: number; message: string };

export async function createEvalCase(
  token: string,
  workspaceId: string,
  agentId: string,
  input: string,
  expected: string,
): Promise<CreateResult> {
  const response = await apiFetch(
    token,
    `/workspaces/${workspaceId}/agents/${agentId}/evals/cases`,
    {
      method: "POST",
      body: JSON.stringify({
        input: { text: input },
        expected: { text: expected },
      }),
    },
  );
  if (!response.ok) {
    return {
      ok: false,
      status: response.status,
      message: await readError(response, "Could not save the case"),
    };
  }
  return { ok: true, evalCase: (await response.json()) as EvalCase };
}

type RunResult = { ok: true } | { ok: false; status: number; message: string };

export async function runEvalSuite(
  token: string,
  workspaceId: string,
  agentId: string,
): Promise<RunResult> {
  const response = await apiFetch(
    token,
    `/workspaces/${workspaceId}/agents/${agentId}/evals/run`,
    { method: "POST", body: "{}" },
  );
  if (!response.ok) {
    return {
      ok: false,
      status: response.status,
      message: await readError(response, "Could not run the suite"),
    };
  }
  return { ok: true };
}

async function readError(response: Response, fallback: string): Promise<string> {
  const body: unknown = await response.json().catch(() => null);
  if (typeof body === "object" && body !== null && "detail" in body) {
    const detail = body.detail;
    if (typeof detail === "string") {
      return detail;
    }
  }
  return fallback;
}
