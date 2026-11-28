export type RunNodeStatus = "queued" | "running" | "success" | "failed" | "skipped";

export type StepStatusEvent = {
  node_id: string;
  status: RunNodeStatus;
  node_title: string;
};

export type RunFinishedEvent = {
  status: "success" | "failed";
};

export function isRunNodeStatus(value: string): value is RunNodeStatus {
  return (
    value === "queued" ||
    value === "running" ||
    value === "success" ||
    value === "failed" ||
    value === "skipped"
  );
}

export function runStatusLabel(status: RunNodeStatus): string {
  switch (status) {
    case "queued":
      return "Queued";
    case "running":
      return "Running";
    case "success":
      return "Success";
    case "failed":
      return "Failed";
    case "skipped":
      return "Skipped";
  }
}

export function cardStatusWord(
  runStatus: RunNodeStatus | undefined,
  errors: number,
  warnings: number,
): string {
  if (runStatus) {
    return runStatusLabel(runStatus);
  }
  if (errors > 0) {
    return errors === 1 ? "1 error" : `${errors} errors`;
  }
  if (warnings > 0) {
    return warnings === 1 ? "1 warning" : `${warnings} warnings`;
  }
  return "Idle";
}

export function applyNodeStatus(
  current: Record<string, RunNodeStatus>,
  event: StepStatusEvent,
): Record<string, RunNodeStatus> {
  if (current[event.node_id] === event.status) {
    return current;
  }
  return { ...current, [event.node_id]: event.status };
}

export function readStepEvent(raw: string): StepStatusEvent | null {
  let value: unknown;
  try {
    value = JSON.parse(raw);
  } catch {
    return null;
  }
  if (typeof value !== "object" || value === null) {
    return null;
  }
  const record = value as { node_id?: unknown; status?: unknown; node_title?: unknown };
  if (typeof record.node_id !== "string" || record.node_id.length === 0) {
    return null;
  }
  if (typeof record.status !== "string" || !isRunNodeStatus(record.status)) {
    return null;
  }
  const title = record.node_title;
  const node_title = typeof title === "string" && title.length > 0 ? title : "Node";
  return { node_id: record.node_id, status: record.status, node_title };
}

export function readRunFinished(raw: string): RunFinishedEvent | null {
  let value: unknown;
  try {
    value = JSON.parse(raw);
  } catch {
    return null;
  }
  if (typeof value !== "object" || value === null) {
    return null;
  }
  const status = (value as { status?: unknown }).status;
  if (status === "success" || status === "failed") {
    return { status };
  }
  return null;
}
