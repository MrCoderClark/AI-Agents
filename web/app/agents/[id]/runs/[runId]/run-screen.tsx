"use client";

import { useState } from "react";

import { RuntimeBadge } from "@/components/canvas/RuntimeBadge";
import type { RunDetail, RunSummary, RunStep } from "@/lib/run-types";

type RunScreenProps = {
  agentId: string;
  agentName: string;
  run: RunDetail;
  history: RunSummary[];
};

const TABS = ["Input", "Output", "Logs", "Timing"] as const;
type Tab = (typeof TABS)[number];

export function RunScreen({ agentId, agentName, run, history }: RunScreenProps) {
  const [selectedId, setSelectedId] = useState(run.steps[0]?.id ?? null);
  const [tab, setTab] = useState<Tab>("Input");
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState<string | null>(null);
  const selected = run.steps.find((step) => step.id === selectedId) ?? run.steps[0] ?? null;

  async function copyRunId() {
    try {
      await navigator.clipboard.writeText(run.id);
      setCopied(true);
      setCopyError(null);
    } catch {
      setCopied(false);
      setCopyError("Could not copy the run id");
    }
  }

  return (
    <main className="flex h-dvh flex-col overflow-hidden bg-canvas">
      <header className="border-b border-border bg-surface px-4 py-3">
        <div className="flex flex-wrap items-center gap-4">
          <a className="shrink-0 text-sm text-primary" href={`/agents/${agentId}`}>
            Canvas
          </a>
          <h1 className="min-w-0 flex-1 truncate text-3xl font-bold text-foreground" title={agentName}>
            {agentName}
          </h1>
          <p className="flex items-center gap-2 text-xs text-muted-foreground">
            <span className="sr-only">Run id</span>
            <span className="font-mono tabular-nums">{run.id}</span>
            <button
              className="rounded-md border border-border px-2 py-1 text-foreground hover:bg-elevated"
              type="button"
              onClick={() => {
                void copyRunId();
              }}
            >
              {copied ? "Copied" : "Copy"}
            </button>
          </p>
          <StatusPill status={run.status} />
        </div>
        {copyError ? (
          <p className="pt-2 text-xs text-danger" role="alert">
            {copyError}
          </p>
        ) : null}
        <dl className="mt-3 flex flex-wrap gap-x-6 gap-y-2 text-xs text-muted-foreground">
          <Meta label="Duration" value={run.finished_at ? "Finished" : "Not finished"} />
          <Meta label="Cost" value={run.cost_usd === null ? "Not available" : String(run.cost_usd)} />
          <Meta label="Trigger" value={run.trigger === "test" ? "Test" : run.trigger} />
          <Meta label="Version" value={run.version_id ?? "Draft"} />
        </dl>
      </header>
      <div className="flex min-h-0 flex-1">
        <aside className="flex w-80 shrink-0 flex-col border-r border-border bg-surface">
          <h2 className="px-4 py-3 text-sm font-medium text-foreground">Steps</h2>
          {run.steps.length === 0 ? (
            <p className="px-4 text-sm text-muted-foreground">This run has no steps.</p>
          ) : (
            <ol className="min-h-0 flex-1 overflow-y-auto">
              {run.steps.map((step) => (
                <li key={step.id}>
                  <button
                    className={`flex w-full items-start gap-3 border-l-2 px-4 py-3 text-left hover:bg-elevated ${
                      selected?.id === step.id
                        ? "border-foreground bg-elevated"
                        : "border-transparent"
                    }`}
                    type="button"
                    aria-pressed={selected?.id === step.id}
                    onClick={() => setSelectedId(step.id)}
                  >
                    <span className="w-6 shrink-0 font-mono text-xs tabular-nums text-muted-foreground">
                      {step.ordinal}
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm text-foreground">
                        {step.title || "Untitled"}
                      </span>
                      <span className="mt-1 block text-xs text-muted-foreground">
                        {step.duration_ms === null ? "Not finished" : `${step.duration_ms} ms`}
                      </span>
                    </span>
                    <StatusPill status={step.status} />
                  </button>
                </li>
              ))}
            </ol>
          )}
          <h2 className="border-t border-border px-4 py-3 text-sm font-medium text-foreground">
            Recent runs
          </h2>
          <ul className="max-h-48 overflow-y-auto border-t border-border">
            {history.map((item) => (
              <li key={item.id}>
                <a
                  className="flex items-center gap-3 px-4 py-2 text-xs hover:bg-elevated"
                  href={`/agents/${agentId}/runs/${item.id}`}
                  aria-current={item.id === run.id ? "page" : undefined}
                >
                  <StatusPill status={item.status} />
                  <time className="text-muted-foreground" dateTime={item.started_at}>
                    {formatTime(item.started_at)}
                  </time>
                  <span className="text-muted-foreground">
                    {item.finished_at ? "Finished" : "Not finished"}
                  </span>
                </a>
              </li>
            ))}
          </ul>
        </aside>
        <section className="min-w-0 flex-1 overflow-y-auto p-6" aria-live="polite">
          {selected ? (
            <StepDetail step={selected} tab={tab} input={run.input} onTab={setTab} />
          ) : (
            <p className="text-sm text-muted-foreground">Select a step.</p>
          )}
        </section>
      </div>
    </main>
  );
}

function StepDetail({
  step,
  tab,
  input,
  onTab,
}: {
  step: RunStep;
  tab: Tab;
  input: unknown;
  onTab: (tab: Tab) => void;
}) {
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-lg font-semibold text-foreground">{step.title || "Untitled"}</h2>
        {step.runtime ? <RuntimeBadge runtime={step.runtime} /> : <AgentMark />}
        <StatusPill status={step.status} />
      </div>
      <p className="font-mono text-xs text-muted-foreground">
        <span className="sr-only">Node id</span>
        {step.node_id}
      </p>
      <div role="tablist" aria-label="Step detail" className="flex gap-2">
        {TABS.map((name) => (
          <button
            key={name}
            className={`rounded-md border px-3 py-2 text-sm ${
              tab === name
                ? "border-border-strong bg-elevated text-foreground"
                : "border-border text-muted-foreground hover:bg-elevated"
            }`}
            type="button"
            role="tab"
            id={`step-tab-${name}`}
            aria-selected={tab === name}
            aria-controls={`step-panel-${name}`}
            onClick={() => onTab(name)}
          >
            {name}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        id={`step-panel-${tab}`}
        aria-labelledby={`step-tab-${tab}`}
        className="rounded-lg border border-border bg-surface p-4"
      >
        {tab === "Input" ? (
          <pre className="overflow-x-auto font-mono text-xs text-foreground">{rawJson(input)}</pre>
        ) : null}
        {tab === "Output" ? (
          step.stdout ? (
            <pre className="overflow-x-auto font-mono text-xs text-foreground">{step.stdout}</pre>
          ) : (
            <p className="text-sm text-muted-foreground">No output.</p>
          )
        ) : null}
        {tab === "Logs" ? (
          <p className="whitespace-pre-wrap font-mono text-xs text-foreground">
            {step.stderr || step.error_message || "No logs."}
          </p>
        ) : null}
        {tab === "Timing" ? (
          <p className="text-sm text-muted-foreground">
            {step.duration_ms === null ? "Not started." : `${step.duration_ms} ms`}
          </p>
        ) : null}
      </div>
    </div>
  );
}

function StatusPill({ status }: { status: string }) {
  const label =
    status === "queued"
      ? "Queued"
      : status === "success"
        ? "Success"
        : status === "failed"
          ? "Failed"
          : status === "skipped"
            ? "Skipped"
            : status;
  const tone =
    status === "failed" ? "text-danger" : status === "success" ? "text-success" : "text-muted-foreground";
  return (
    <span className={`inline-flex shrink-0 items-center gap-1 text-xs ${tone}`}>
      <svg viewBox="0 0 16 16" className="size-3" aria-hidden="true">
        {status === "failed" ? (
          <rect x="3" y="3" width="10" height="10" fill="currentColor" />
        ) : (
          <circle cx="8" cy="8" r="4" fill="currentColor" />
        )}
      </svg>
      {label}
    </span>
  );
}

function AgentMark() {
  return (
    <span className="inline-flex items-center gap-1 rounded-md border border-current px-1.5 py-0.5 text-xs text-foreground">
      <svg viewBox="0 0 16 16" className="size-3 shrink-0" aria-hidden="true">
        <circle cx="8" cy="8" r="4" fill="currentColor" />
      </svg>
      Agent
    </span>
  );
}

function Meta({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex gap-1">
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

function rawJson(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return "";
  }
}

function formatTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}
