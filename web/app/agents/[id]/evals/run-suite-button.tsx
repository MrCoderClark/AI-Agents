"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

type RunSuiteButtonProps = {
  agentId: string;
  disabled: boolean;
};

export function RunSuiteButton({ agentId, disabled }: RunSuiteButtonProps) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function onRun() {
    if (disabled || pending) {
      return;
    }
    setPending(true);
    setError(null);
    let response: Response;
    try {
      response = await fetch(
        `/api/agents/evals/run?agentId=${encodeURIComponent(agentId)}`,
        { method: "POST" },
      );
    } catch {
      setPending(false);
      setError("Could not run the suite");
      return;
    }
    setPending(false);
    if (!response.ok) {
      const body = (await response.json().catch(() => null)) as { message?: string } | null;
      setError(body?.message ?? "Could not run the suite");
      return;
    }
    router.refresh();
  }

  return (
    <div className="flex flex-col items-start gap-2">
      <button
        className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground enabled:hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-elevated disabled:text-text-muted"
        type="button"
        disabled={disabled || pending}
        aria-busy={pending || undefined}
        title={disabled ? "Add a case before running" : "Run every case on the saved graph"}
        onClick={() => {
          void onRun();
        }}
      >
        {pending ? "Running" : "Run suite"}
      </button>
      {error ? (
        <p className="text-sm text-danger" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}
