import { useRef } from "react";

import type { PaletteDrag } from "@/lib/graph/drag";
import { useGraphStore } from "@/lib/graph/store";

import { Icon, type IconName } from "./icons";

type PaletteItem = {
  id: string;
  label: string;
  shortLabel: string;
  enabled: boolean;
  icon?: IconName;
  reason?: string;
  drag?: PaletteDrag;
};

type PaletteGroup = {
  id: string;
  label: string;
  layout: "chips" | "icons";
  items: PaletteItem[];
};

const GROUPS: PaletteGroup[] = [
  {
    id: "runtimes",
    label: "Runtimes",
    layout: "chips",
    items: [
      {
        id: "python",
        label: "Python 3.13",
        shortLabel: "Py",
        enabled: true,
        drag: { kind: "runtime", runtime: "python" },
      },
      {
        id: "node",
        label: "Node.js 24",
        shortLabel: "JS",
        enabled: true,
        drag: { kind: "runtime", runtime: "node" },
      },
    ],
  },
  {
    id: "agents",
    label: "Agents",
    layout: "chips",
    items: [
      {
        id: "agent",
        label: "Agent",
        shortLabel: "Ag",
        enabled: true,
        drag: { kind: "agent" },
      },
    ],
  },
  {
    id: "tools",
    label: "Tools",
    layout: "icons",
    items: [
      {
        id: "tool",
        label: "Tool",
        shortLabel: "Tl",
        icon: "wrench",
        enabled: false,
        reason: "Tool nodes are not on the canvas yet.",
      },
    ],
  },
  {
    id: "logic",
    label: "Logic",
    layout: "icons",
    items: [
      {
        id: "branch",
        label: "Branch",
        shortLabel: "Br",
        icon: "split",
        enabled: false,
        reason: "Branch nodes are not on the canvas yet.",
      },
      {
        id: "loop",
        label: "Loop",
        shortLabel: "Lo",
        icon: "loop",
        enabled: false,
        reason: "Loop nodes are not on the canvas yet.",
      },
    ],
  },
  {
    id: "memory",
    label: "Memory",
    layout: "icons",
    items: [
      {
        id: "memory",
        label: "Memory",
        shortLabel: "Me",
        icon: "database",
        enabled: false,
        reason: "Memory nodes are not on the canvas yet.",
      },
    ],
  },
  {
    id: "output",
    label: "Output",
    layout: "icons",
    items: [
      {
        id: "output",
        label: "Output",
        shortLabel: "Out",
        icon: "output",
        enabled: false,
        reason: "Output nodes are not on the canvas yet.",
      },
    ],
  },
];

type PaletteProps = {
  onAdd: (drag: PaletteDrag) => void;
};

export function Palette({ onAdd }: PaletteProps) {
  const collapsed = useGraphStore((state) => state.paletteCollapsed);
  const togglePalette = useGraphStore((state) => state.togglePalette);
  const dragged = useRef(false);

  return (
    <aside
      className={`flex h-full shrink-0 flex-col overflow-y-auto border-r border-border bg-surface transition-[width] duration-palette ${
        collapsed ? "w-14 items-center" : "w-[200px]"
      }`}
      aria-label="Node palette"
    >
      {GROUPS.map((group) => (
        <section
          key={group.id}
          className={`flex flex-col gap-2 border-b border-border py-3 ${collapsed ? "items-center px-2" : "px-3"}`}
          aria-label={collapsed ? group.label : undefined}
        >
          {collapsed ? null : (
            <h2 className="text-xs font-medium text-muted-foreground">{group.label}</h2>
          )}
          <ul
            className={
              group.layout === "icons" && !collapsed
                ? "flex flex-wrap gap-1.5"
                : collapsed
                  ? "flex flex-col items-center gap-1.5"
                  : "flex w-full flex-col gap-1.5"
            }
          >
            {group.items.map((item) => (
              <li key={item.id} className={collapsed || group.layout === "icons" ? undefined : "w-full"}>
                <button
                  className={itemClass(group.layout, collapsed)}
                  type="button"
                  draggable={item.enabled}
                  disabled={!item.enabled}
                  title={item.reason}
                  aria-label={item.label}
                  onClick={() => {
                    if (dragged.current) {
                      dragged.current = false;
                      return;
                    }
                    if (item.drag) {
                      onAdd(item.drag);
                    }
                  }}
                  onDragStart={(event) => {
                    if (!item.drag) {
                      return;
                    }
                    dragged.current = true;
                    const raw = JSON.stringify(item.drag);
                    event.dataTransfer.setData("application/x-graph-node", raw);
                    event.dataTransfer.setData("text/plain", raw);
                    event.dataTransfer.effectAllowed = "move";
                  }}
                >
                  {item.icon ? (
                    <Icon name={item.icon} />
                  ) : collapsed ? (
                    item.shortLabel
                  ) : (
                    item.label
                  )}
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
      <div className={`mt-auto py-3 ${collapsed ? "px-2" : "px-3"}`}>
        <button
          className="flex size-8 items-center justify-center rounded-md text-muted-foreground hover:bg-elevated hover:text-foreground"
          type="button"
          aria-expanded={!collapsed}
          aria-label={collapsed ? "Expand palette" : "Collapse palette"}
          title={collapsed ? "Expand palette" : "Collapse palette"}
          onClick={togglePalette}
        >
          <Icon name={collapsed ? "chevronRight" : "chevronLeft"} />
        </button>
      </div>
    </aside>
  );
}

function itemClass(layout: PaletteGroup["layout"], collapsed: boolean): string {
  const base =
    "rounded-md border border-border bg-elevated text-sm text-foreground enabled:cursor-grab enabled:hover:border-border-strong enabled:hover:bg-canvas disabled:cursor-not-allowed disabled:bg-surface disabled:text-text-muted";
  if (layout === "icons" || collapsed) {
    return `${base} flex size-8 items-center justify-center`;
  }
  return `${base} w-full px-2.5 py-1.5 text-left`;
}
