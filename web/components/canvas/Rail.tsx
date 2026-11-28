import { Icon, type IconName } from "./icons";

type RailProps = {
  agentId: string;
};

const LATER: { label: string; icon: IconName; reason: string }[] = [
  { label: "Files", icon: "file", reason: "Files start in a later phase" },
  { label: "Code", icon: "code", reason: "Code view starts in a later phase" },
  { label: "Evals", icon: "flask", reason: "Evals start in a later phase" },
  { label: "Settings", icon: "settings", reason: "Settings start in a later phase" },
];

const itemClass = "flex size-9 items-center justify-center rounded-md";

export function Rail({ agentId }: RailProps) {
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
        className={`${itemClass} border border-accent bg-accent-soft text-foreground`}
        href={`/agents/${agentId}`}
        aria-current="page"
        aria-label="Canvas"
        title="Canvas"
      >
        <Icon name="workflow" className="size-5" />
      </a>
      <a
        className={`${itemClass} text-muted-foreground hover:bg-elevated hover:text-foreground`}
        href="/agents"
        aria-label="Agents"
        title="Agents"
      >
        <Icon name="layers" className="size-5" />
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
