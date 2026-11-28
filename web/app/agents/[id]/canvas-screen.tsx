"use client";

import { serializeGraph, type GraphDoc } from "@ai-agents/graph";
import { ReactFlowProvider } from "@xyflow/react";
import { useRouter } from "next/navigation";
import { useEffect, useLayoutEffect, useRef, useState } from "react";

import "@xyflow/react/dist/style.css";

import { Canvas, nodeFromDrag, ZoomReadout } from "@/components/canvas/Canvas";
import { Icon } from "@/components/canvas/icons";
import { Palette } from "@/components/canvas/Palette";
import { Rail } from "@/components/canvas/Rail";
import { Inspector } from "@/components/inspector/Inspector";
import type { PaletteDrag } from "@/lib/graph/drag";
import { useGraphStore } from "@/lib/graph/store";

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
  const [runState, setRunState] = useState<"idle" | "starting">("idle");
  const [runMessage, setRunMessage] = useState<string | null>(null);
  const router = useRouter();
  if (seenAgent.current !== agentId) {
    seenAgent.current = agentId;
    initialDocRef.current = initialDoc;
    saved.current = serializeGraph(initialDoc);
  }

  useLayoutEffect(() => {
    useGraphStore.getState().hydrate(agentId, initialDocRef.current);
  }, [agentId]);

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

  async function onTest() {
    const current = useGraphStore.getState();
    if (current.key !== agentId || current.doc.nodes.length === 0 || runState === "starting") {
      return;
    }
    setRunState("starting");
    setRunMessage(null);
    if (saveTimer.current !== null) {
      window.clearTimeout(saveTimer.current);
      saveTimer.current = null;
    }
    const snapshot = serializeGraph(current.doc);
    const result = await persist(agentId, snapshot, saved, ticket, setSaveStatus, setSaveMessage);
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
      setRunState("idle");
      setRunMessage("Could not start the run");
      return;
    }
    const body = (await response.json().catch(() => null)) as {
      run_id?: string;
      message?: string;
    } | null;
    if (!response.ok || !body?.run_id) {
      setRunState("idle");
      setRunMessage(body?.message ?? "Could not start the run");
      return;
    }
    router.push(`/agents/${agentId}/runs/${body.run_id}`);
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
            onTest={() => {
              void onTest();
            }}
          />
          <div className="flex min-h-0 flex-1">
            <Palette onAdd={onAdd} />
            <Canvas />
            <Inspector />
          </div>
        </div>
      </div>
    </ReactFlowProvider>
  );
}

type SaveStatus = "saved" | "pending" | "saving" | "error";

function Toolbar({
  agentName,
  saveStatus,
  saveMessage,
  canTest,
  runState,
  runMessage,
  onTest,
}: {
  agentName: string;
  saveStatus: SaveStatus;
  saveMessage: string | null;
  canTest: boolean;
  runState: "idle" | "starting";
  runMessage: string | null;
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
        <button
          className="flex items-center gap-1.5 whitespace-nowrap rounded-md border border-border-strong bg-canvas px-4 py-2 text-sm text-foreground hover:bg-elevated disabled:cursor-not-allowed disabled:text-text-muted"
          type="button"
          disabled={!canTest || runState === "starting"}
          aria-busy={runState === "starting"}
          title={
            runState === "starting"
              ? "Starting the run"
              : canTest
                ? "Record a test run from this graph"
                : "Add a node before running"
          }
          onClick={onTest}
        >
          <Icon name="play" className="size-3.5" />
          {runState === "starting" ? "Starting" : "Test"}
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
        <p className="px-4 pb-3 text-xs text-danger" role="alert">
          {runMessage}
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
