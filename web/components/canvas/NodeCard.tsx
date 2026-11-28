import type { GraphNode } from "@ai-agents/graph";
import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";

import { cardStatusWord, type RunNodeStatus } from "@/lib/run-status";

export type CardData = {
  node: GraphNode;
  errors: number;
  warnings: number;
  runStatus?: RunNodeStatus;
};

export function NodeCard({ data, selected }: NodeProps<Node<CardData>>) {
  const { node, errors, warnings, runStatus } = data;
  const kindLabel =
    node.kind === "agent" ? "Agent" : node.runtime === "python" ? "Python" : "Node.js";
  const dot =
    node.kind === "agent"
      ? "bg-accent"
      : node.runtime === "python"
        ? "bg-runtime-py"
        : "bg-runtime-js";
  const detail = node.kind === "runtime" ? node.entry : node.model;
  return (
    <article
      style={{ width: 260 }}
      className={`rounded-xl border bg-surface px-3.5 py-3 shadow-e2 ${
        selected ? "border-accent" : "border-border-strong"
      }`}
    >
      <Handle
        type="target"
        position={Position.Left}
        className="!size-2.5 !border-border-strong !bg-surface"
      />
      <header className="flex items-center gap-2">
        <span
          style={{ width: 8, height: 8 }}
          className={`shrink-0 rounded-full ${dot}`}
          aria-hidden="true"
        />
        <h3 className="min-w-0 flex-1 truncate text-base font-medium text-foreground">{node.title}</h3>
      </header>
      <p className="mt-2 flex items-center justify-between gap-2 text-xs text-muted-foreground">
        <span>{kindLabel}</span>
        <StatusMark errors={errors} warnings={warnings} runStatus={runStatus} />
      </p>
      {detail ? (
        <p className="mt-2 break-all rounded-md bg-elevated px-2 py-1 font-mono text-xs leading-4 text-muted-foreground">
          {detail}
        </p>
      ) : null}
      {node.kind === "runtime" && node.tools.length > 0 ? (
        <ul className="mt-2 flex flex-wrap gap-1">
          {node.tools.map((tool) => (
            <li
              key={tool}
              className="rounded-md bg-elevated px-1.5 py-0.5 text-xs text-muted-foreground"
            >
              {tool}
            </li>
          ))}
        </ul>
      ) : null}
      <Handle
        type="source"
        position={Position.Right}
        className="!size-2 !border-border-strong !bg-surface"
      />
    </article>
  );
}

function StatusMark({
  errors,
  warnings,
  runStatus,
}: {
  errors: number;
  warnings: number;
  runStatus?: RunNodeStatus;
}) {
  const word = cardStatusWord(runStatus, errors, warnings);
  if (runStatus === "failed") {
    return (
      <span className="inline-flex shrink-0 items-center gap-1 text-danger">
        <span className="size-2 shrink-0 bg-danger" aria-hidden="true" />
        {word}
      </span>
    );
  }
  if (runStatus === "success") {
    return (
      <span className="inline-flex shrink-0 items-center gap-1 text-success">
        <span className="size-2 shrink-0 rounded-full bg-success" aria-hidden="true" />
        {word}
      </span>
    );
  }
  if (runStatus) {
    return (
      <span className="inline-flex shrink-0 items-center gap-1">
        <span className="size-2 shrink-0 rounded-full bg-muted-foreground" aria-hidden="true" />
        {word}
      </span>
    );
  }
  if (errors > 0) {
    return (
      <span className="inline-flex shrink-0 items-center gap-1 text-danger">
        <span className="size-2 shrink-0 bg-danger" aria-hidden="true" />
        {word}
      </span>
    );
  }
  if (warnings > 0) {
    return (
      <span className="inline-flex shrink-0 items-center gap-1 text-warning">
        <span
          className="size-2 shrink-0 bg-warning"
          style={{ clipPath: "polygon(50% 0, 100% 100%, 0 100%)" }}
          aria-hidden="true"
        />
        {word}
      </span>
    );
  }
  return (
    <span className="inline-flex shrink-0 items-center gap-1">
      <span className="size-2 shrink-0 rounded-full bg-muted-foreground" aria-hidden="true" />
      {word}
    </span>
  );
}
