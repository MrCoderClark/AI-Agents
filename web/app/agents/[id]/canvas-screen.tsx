"use client";

import { serializeGraph, type GraphDoc } from "@ai-agents/graph";
import { ReactFlowProvider } from "@xyflow/react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";

import "@xyflow/react/dist/style.css";

import { Canvas, nodeFromDrag, ZoomReadout } from "@/components/canvas/Canvas";
import { Icon } from "@/components/canvas/icons";
import { Palette } from "@/components/canvas/Palette";
import { Rail } from "@/components/canvas/Rail";
import { Inspector } from "@/components/inspector/Inspector";
import type { PaletteDrag } from "@/lib/graph/drag";
import { useGraphStore } from "@/lib/graph/store";
import {
  applyNodeStatus,
  readRunFinished,
  readStepEvent,
  runStatusLabel,
  type RunNodeStatus,
} from "@/lib/run-status";

type CanvasScreenProps = {
  agentId: string;
  agentName: string;
  initialDoc: GraphDoc;
};

export function CanvasScreen({ agentId, agentName, initialDoc }: CanvasScreenProps) {
  const doc = useGraphStore((state) => state.doc);
  const key = useGraphStore((state) => state.key);
  const addNode = useGraphStore((state) => state.addNode);
  const toggleInspector = useGraphStore((state) => state.toggleInspector);
  const removeSelection = useGraphStore((state) => state.removeSelection);
  const initialDocRef = useRef(initialDoc);
  const seenAgent = useRef(agentId);
  const saved = useRef(serializeGraph(initialDoc));
  const ticket = useRef(0);
  const saveTimer = useRef<number | null>(null);
  const [saveStatus, setSaveStatus] = useState<SaveStatus>("saved");
  const [saveMessage, setSaveMessage] = useState<string | null>(null);
  const [runState, setRunState] = useState<RunPhase>("idle");
  const [runMessage, setRunMessage] = useState<string | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const [nodeStatus, setNodeStatus] = useState<Record<string, RunNodeStatus>>({});
  const [runAnnouncement, setRunAnnouncement] = useState<string | null>(null);
  const sourceRef = useRef<EventSource | null>(null);
  const mounted = useRef(true);
  if (seenAgent.current !== agentId) {
    seenAgent.current = agentId;
    initialDocRef.current = initialDoc;
    saved.current = serializeGraph(initialDoc);
  }

  useLayoutEffect(() => {
    useGraphStore.getState().hydrate(agentId, initialDocRef.current);
  }, [agentId]);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      sourceRef.current?.close();
      sourceRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (key !== agentId) {
      return;
    }
    const snapshot = serializeGraph(doc);
    if (snapshot === saved.current) {
      return;
    }
    setSaveStatus("pending");
    saveTimer.current = window.setTimeout(() => {
      saveTimer.current = null;
      void persist(agentId, snapshot, saved, ticket, setSaveStatus, setSaveMessage);
    }, 3000);
    return () => {
      if (saveTimer.current !== null) {
        window.clearTimeout(saveTimer.current);
        saveTimer.current = null;
      }
    };
  }, [agentId, doc, key]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key === "s") {
        event.preventDefault();
        if (document.activeElement instanceof HTMLElement) {
          document.activeElement.blur();
        }
        const snapshot = serializeGraph(useGraphStore.getState().doc);
        void persist(agentId, snapshot, saved, ticket, setSaveStatus, setSaveMessage);
        return;
      }
      if ((event.ctrlKey || event.metaKey) && event.key === ".") {
        event.preventDefault();
        toggleInspector();
        return;
      }
      if (isTypingTarget(event.target)) {
        return;
      }
      if (event.key === "Delete" || event.key === "Backspace") {
        event.preventDefault();
        removeSelection();
      }
    }
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [agentId, removeSelection, toggleInspector]);

  function onAdd(drag: PaletteDrag) {
    const count = useGraphStore.getState().doc.nodes.length;
    addNode(nodeFromDrag(drag, crypto.randomUUID(), { x: 80 + count * 32, y: 80 + count * 32 }));
  }

  function followRun(nextRunId: string) {
    sourceRef.current?.close();
    const source = new EventSource(
      `/api/agents/runs/stream?agentId=${encodeURIComponent(agentId)}&runId=${encodeURIComponent(nextRunId)}`,
    );
    sourceRef.current = source;
    let settled = false;
    function finish(message: string | null) {
      if (settled) {
        return;
      }
      settled = true;
      source.close();
      if (sourceRef.current === source) {
        sourceRef.current = null;
      }
      if (!mounted.current) {
        return;
      }
      setRunState("idle");
      if (message) {
        setRunMessage(message);
      }
    }
    function onStep(event: Event) {
      if (!(event instanceof MessageEvent) || typeof event.data !== "string") {
        return;
      }
      const step = readStepEvent(event.data);
      if (!step || !mounted.current) {
        return;
      }
      setNodeStatus((current) => applyNodeStatus(current, step));
      setRunAnnouncement(`${step.node_title} ${runStatusLabel(step.status)}`);
    }
    function onFinished(event: Event) {
      if (event instanceof MessageEvent && typeof event.data === "string" && mounted.current) {
        const done = readRunFinished(event.data);
        if (done) {
          setRunAnnouncement(done.status === "success" ? "Run Success" : "Run Failed");
        }
      }
      finish(null);
    }
    source.addEventListener("step.started", onStep);
    source.addEventListener("step.finished", onStep);
    source.addEventListener("step.failed", onStep);
    source.addEventListener("run.finished", onFinished);
    source.addEventListener("error", () => {
      if (source.readyState === EventSource.CLOSED) {
        finish("Could not follow the run");
      }
    });
  }

  async function onTest() {
    const current = useGraphStore.getState();
    if (current.key !== agentId || current.doc.nodes.length === 0 || runState !== "idle") {
      return;
    }
    setRunState("starting");
    setRunMessage(null);
    setRunAnnouncement(null);
    setNodeStatus({});
    setRunId(null);
    sourceRef.current?.close();
    sourceRef.current = null;
    if (saveTimer.current !== null) {
      window.clearTimeout(saveTimer.current);
      saveTimer.current = null;
    }
    const snapshot = serializeGraph(current.doc);
    const result = await persist(agentId, snapshot, saved, ticket, setSaveStatus, setSaveMessage);
    if (!mounted.current) {
      return;
    }
    if (result === "failed") {
      setRunState("idle");
      return;
    }
    if (result === "stale") {
      setRunState("idle");
      setRunMessage("The graph changed while saving. Click Test again.");
      return;
    }
    let response: Response;
    try {
      response = await fetch(`/api/agents/runs?agentId=${encodeURIComponent(agentId)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
    } catch {
      if (mounted.current) {
        setRunState("idle");
        setRunMessage("Could not start the run");
      }
      return;
    }
    const body = (await response.json().catch(() => null)) as {
      run_id?: string;
      message?: string;
    } | null;
    if (!mounted.current) {
      return;
    }
    if (!response.ok || !body?.run_id) {
      setRunState("idle");
      setRunMessage(body?.message ?? "Could not start the run");
      return;
    }
    setRunId(body.run_id);
    setRunState("running");
    followRun(body.run_id);
  }

  return (
    <ReactFlowProvider>
      <div className="flex h-full min-h-0">
        <Rail agentId={agentId} />
        <div className="flex min-w-0 flex-1 flex-col">
          <Toolbar
            agentName={agentName}
            saveStatus={saveStatus}
            saveMessage={saveMessage}
            canTest={key === agentId && doc.nodes.length > 0}
            runState={runState}
            runMessage={runMessage}
            runAnnouncement={runAnnouncement}
            agentId={agentId}
            runId={runId}
            onTest={() => {
              void onTest();
            }}
          />
          <div className="flex min-h-0 flex-1">
            <Palette onAdd={onAdd} />
            <Canvas runStatusByNode={nodeStatus} />
            <Inspector />
          </div>
        </div>
      </div>
    </ReactFlowProvider>
  );
}

type SaveStatus = "saved" | "pending" | "saving" | "error";
type RunPhase = "idle" | "starting" | "running";

function Toolbar({
  agentName,
  saveStatus,
  saveMessage,
  canTest,
  runState,
  runMessage,
  runAnnouncement,
  agentId,
  runId,
  onTest,
}: {
  agentName: string;
  saveStatus: SaveStatus;
  saveMessage: string | null;
  canTest: boolean;
  runState: RunPhase;
  runMessage: string | null;
  runAnnouncement: string | null;
  agentId: string;
  runId: string | null;
  onTest: () => void;
}) {
  const label =
    saveStatus === "saving"
      ? "Saving"
      : saveStatus === "pending"
        ? "Unsaved"
        : saveStatus === "error"
          ? "Not saved"
          : "Saved";
  const tone = saveStatus === "error" ? "text-danger" : "text-muted-foreground";
  const shape = saveStatus === "error" ? "square" : saveStatus === "pending" ? "triangle" : "circle";
  return (
    <header className="border-b border-border bg-surface">
      <div className="flex h-16 items-center gap-6 px-5">
      <div className="flex min-w-0 flex-1 items-center gap-3">
        <h1 className="min-w-0 truncate text-xl font-semibold text-foreground" title={agentName}>
          {agentName}
        </h1>
        <button
          className="flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-md border border-border bg-canvas px-2 py-1 text-sm text-muted-foreground disabled:cursor-not-allowed"
          type="button"
          disabled
          aria-label="Branch: main"
          title="Branches start in a later phase"
        >
          <Icon name="branch" className="size-3.5" />
          main
          <Icon name="chevronDown" className="size-3.5 text-text-muted" />
        </button>
      </div>
      <div className="flex shrink-0 items-center gap-4">
        <p className={`flex items-center gap-1 whitespace-nowrap text-xs ${tone}`} aria-live="polite" title={saveMessage ?? undefined}>
          <span
            className={`size-2 shrink-0 ${shape === "square" ? "bg-current" : shape === "triangle" ? "bg-current" : "rounded-full bg-current"}`}
            style={shape === "triangle" ? { clipPath: "polygon(50% 0, 100% 100%, 0 100%)" } : undefined}
            aria-hidden="true"
          />
          {label}
        </p>
        <ZoomReadout />
        <div className="flex -space-x-2" aria-hidden="true">
          <span style={{ width: 32, height: 32 }} className="rounded-full border-2 border-surface bg-runtime-py" />
          <span style={{ width: 32, height: 32 }} className="rounded-full border-2 border-surface bg-accent" />
          <span style={{ width: 32, height: 32 }} className="rounded-full border-2 border-surface bg-runtime-js" />
        </div>
        {runId ? (
          <a
            className="whitespace-nowrap text-sm text-primary"
            href={`/agents/${agentId}/runs/${runId}`}
          >
            View run
          </a>
        ) : null}
        <button
          className="flex items-center gap-1.5 whitespace-nowrap rounded-md border border-border-strong bg-canvas px-4 py-2 text-sm text-foreground hover:bg-elevated disabled:cursor-not-allowed disabled:text-text-muted"
          type="button"
          disabled={!canTest || runState !== "idle"}
          aria-busy={runState !== "idle"}
          title={
            runState === "starting"
              ? "Starting the run"
              : runState === "running"
                ? "The test is running on the canvas"
                : canTest
                  ? "Record a test run from this graph"
                  : "Add a node before running"
          }
          onClick={onTest}
        >
          <Icon name="play" className="size-3.5" />
          {runState === "starting" ? "Starting" : runState === "running" ? "Running" : "Test"}
        </button>
        <button
          className="whitespace-nowrap rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground disabled:cursor-not-allowed"
          type="button"
          disabled
          title="Publish starts in a later phase"
        >
          Publish
        </button>
      </div>
      </div>
      {runMessage ? (
        <p className="px-5 pb-3 text-xs text-danger" role="alert">
          {runMessage}
        </p>
      ) : runAnnouncement ? (
        <p className="px-5 pb-3 text-xs text-muted-foreground" aria-live="polite">
          {runAnnouncement}
        </p>
      ) : null}
    </header>
  );
}

type PersistResult = "saved" | "failed" | "stale";

async function persist(
  agentId: string,
  snapshot: string,
  saved: { current: string },
  ticket: { current: number },
  setSaveStatus: (status: SaveStatus) => void,
  setSaveMessage: (message: string | null) => void,
): Promise<PersistResult> {
  if (snapshot === saved.current) {
    setSaveStatus("saved");
    setSaveMessage(null);
    return "saved";
  }
  const current = ticket.current + 1;
  ticket.current = current;
  setSaveStatus("saving");
  setSaveMessage(null);
  let response: Response;
  try {
    response = await fetch(`/api/agents/graph?agentId=${encodeURIComponent(agentId)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: snapshot,
    });
  } catch {
    if (ticket.current !== current) {
      return "stale";
    }
    setSaveStatus("error");
    setSaveMessage("Could not save the graph");
    return "failed";
  }
  if (ticket.current !== current) {
    return "stale";
  }
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { message?: string } | null;
    setSaveStatus("error");
    setSaveMessage(body?.message ?? "Could not save the graph");
    return "failed";
  }
  saved.current = snapshot;
  const latest = serializeGraph(useGraphStore.getState().doc);
  const fresh = latest === snapshot;
  setSaveStatus(fresh ? "saved" : "pending");
  setSaveMessage(null);
  return fresh ? "saved" : "stale";
}

function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  const tag = target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable;
}
