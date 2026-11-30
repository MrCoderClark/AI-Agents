import { Icon, type IconName } from "./icons";

type RailProps = {
  agentId: string;
  active?: "canvas" | "evals";
};

const LATER: { label: string; icon: IconName; reason: string }[] = [
  { label: "Files", icon: "file", reason: "Files start in a later phase" },
  { label: "Code", icon: "code", reason: "Code view starts in a later phase" },
  { label: "Settings", icon: "settings", reason: "Settings start in a later phase" },
];

const itemClass = "flex size-9 items-center justify-center rounded-md";
const currentClass = `${itemClass} border border-accent bg-accent-soft text-foreground`;
const idleClass = `${itemClass} text-muted-foreground hover:bg-elevated hover:text-foreground`;

export function Rail({ agentId, active = "canvas" }: RailProps) {
  return (
    <nav
      className="flex h-full w-14 shrink-0 flex-col items-center gap-2 border-r border-border bg-surface py-3"
      aria-label="App"
    >
      <span
        className="mb-2 flex size-8 items-center justify-center rounded-lg bg-primary text-sm font-semibold text-primary-foreground"
        aria-hidden="true"
      >
        A
      </span>
      <a
        className={active === "canvas" ? currentClass : idleClass}
        href={`/agents/${agentId}`}
        aria-current={active === "canvas" ? "page" : undefined}
        aria-label="Canvas"
        title="Canvas"
      >
        <Icon name="workflow" className="size-5" />
      </a>
      <a
        className={idleClass}
        href="/agents"
        aria-label="Agents"
        title="Agents"
      >
        <Icon name="layers" className="size-5" />
      </a>
      <a
        className={active === "evals" ? currentClass : idleClass}
        href={`/agents/${agentId}/evals`}
        aria-current={active === "evals" ? "page" : undefined}
        aria-label="Evals"
        title="Evals"
      >
        <Icon name="flask" className="size-5" />
      </a>
      {LATER.map((item) => (
        <button
          key={item.label}
          className={`${itemClass} text-text-muted disabled:cursor-not-allowed`}
          type="button"
          disabled
          aria-label={item.label}
          title={item.reason}
        >
          <Icon name={item.icon} className="size-5" />
        </button>
      ))}
    </nav>
  );
}
