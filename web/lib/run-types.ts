export type RunStep = {
  id: string;
  ordinal: number;
  node_id: string;
  title: string;
  kind: "agent" | "runtime";
  runtime: "python" | "node" | null;
  status: string;
  attempt: number;
  stdout: string;
  stderr: string;
  exit_code: number | null;
  duration_ms: number | null;
  error_message: string | null;
};

export type RunSummary = {
  id: string;
  agent_id: string;
  status: string;
  trigger: string;
  started_at: string;
  finished_at: string | null;
  cost_usd: number | null;
};

export type RunDetail = RunSummary & {
  version_id: string | null;
  input: unknown;
  steps: RunStep[];
};
