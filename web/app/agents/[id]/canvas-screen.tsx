"use client";

import { serializeGraph, type GraphDoc } from "@ai-agents/graph";
import { ReactFlowProvider } from "@xyflow/react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";

import "@xyflow/react/dist/style.css";

import { Canvas, nodeFromDrag, ZoomReadout } from "@/components/canvas/Canvas";
import { Palette } from "@/components/canvas/Palette";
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
  const [saveStatus, setSaveStatus] = useState<SaveStatus>("saved");
  const [saveMessage, setSaveMessage] = useState<string | null>(null);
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
    const timer = window.setTimeout(() => {
      void persist(agentId, snapshot, saved, ticket, setSaveStatus, setSaveMessage);
    }, 3000);
    return () => window.clearTimeout(timer);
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
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [agentId, removeSelection, toggleInspector]);

  function onAdd(drag: PaletteDrag) {
    const count = useGraphStore.getState().doc.nodes.length;
    addNode(nodeFromDrag(drag, crypto.randomUUID(), { x: 80 + count * 32, y: 80 + count * 32 }));
  }

  return (
    <ReactFlowProvider>
      <div className="flex h-full min-h-0">
        <Palette onAdd={onAdd} />
        <div className="flex min-w-0 flex-1 flex-col">
          <Toolbar agentName={agentName} saveStatus={saveStatus} saveMessage={saveMessage} />
          <Canvas />
        </div>
        <Inspector />
      </div>
    </ReactFlowProvider>
  );
}

type SaveStatus = "saved" | "pending" | "saving" | "error";

function Toolbar({
  agentName,
  saveStatus,
  saveMessage,
}: {
  agentName: string;
  saveStatus: SaveStatus;
  saveMessage: string | null;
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
    <header className="flex items-center gap-4 border-b border-border bg-surface px-4 py-3">
      <a className="shrink-0 text-sm text-primary" href="/agents">
        Agents
      </a>
      <h1 className="min-w-0 flex-1 truncate text-3xl font-bold text-foreground" title={agentName}>
        {agentName}
      </h1>
      <label className="flex items-center gap-2 text-xs text-muted-foreground">
        Branch
        <select
          className="rounded-md border border-border bg-canvas px-2 py-2 text-sm text-foreground disabled:cursor-not-allowed disabled:text-text-muted"
          disabled
          title="Branches start in a later phase"
          defaultValue="draft"
        >
          <option value="draft">draft</option>
        </select>
      </label>
      <p className={`flex items-center gap-1 text-xs ${tone}`} aria-live="polite" title={saveMessage ?? undefined}>
        <svg viewBox="0 0 16 16" className="size-3 shrink-0" aria-hidden="true">
          {shape === "circle" ? <circle cx="8" cy="8" r="4" fill="currentColor" /> : null}
          {shape === "triangle" ? <path d="M8 2.5 14 13.5H2Z" fill="currentColor" /> : null}
          {shape === "square" ? <rect x="3" y="3" width="10" height="10" fill="currentColor" /> : null}
        </svg>
        {label}
      </p>
      <ZoomReadout />
      <button
        className="rounded-md border border-border px-4 py-2 text-sm text-foreground disabled:cursor-not-allowed disabled:text-text-muted"
        type="button"
        disabled
        title="Test runs start in a later phase"
      >
        Test
      </button>
      <button
        className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground disabled:cursor-not-allowed disabled:bg-elevated disabled:text-text-muted"
        type="button"
        disabled
        title="Publish starts in a later phase"
      >
        Publish
      </button>
    </header>
  );
}

async function persist(
  agentId: string,
  snapshot: string,
  saved: { current: string },
  ticket: { current: number },
  setSaveStatus: (status: SaveStatus) => void,
  setSaveMessage: (message: string | null) => void,
) {
  if (snapshot === saved.current) {
    setSaveStatus("saved");
    setSaveMessage(null);
    return;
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
      return;
    }
    setSaveStatus("error");
    setSaveMessage("Could not save the graph");
    return;
  }
  if (ticket.current !== current) {
    return;
  }
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { message?: string } | null;
    setSaveStatus("error");
    setSaveMessage(body?.message ?? "Could not save the graph");
    return;
  }
  saved.current = snapshot;
  const latest = serializeGraph(useGraphStore.getState().doc);
  setSaveStatus(latest === snapshot ? "saved" : "pending");
  setSaveMessage(null);
}

function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  const tag = target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable;
}
