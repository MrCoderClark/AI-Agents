"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

type AddCaseFormProps = {
  agentId: string;
};

export function AddCaseForm({ agentId }: AddCaseFormProps) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const input = String(data.get("input") ?? "");
    const expected = String(data.get("expected") ?? "");
    setPending(true);
    setError(null);
    let response: Response;
    try {
      response = await fetch(`/api/agents/evals?agentId=${encodeURIComponent(agentId)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ input, expected }),
      });
    } catch {
      setPending(false);
      setError("Could not save the case");
      return;
    }
    setPending(false);
    if (!response.ok) {
      const body = (await response.json().catch(() => null)) as { message?: string } | null;
      setError(body?.message ?? "Could not save the case");
      return;
    }
    form.reset();
    router.refresh();
  }

  return (
    <form className="flex flex-col gap-4" onSubmit={onSubmit}>
      <label className="flex flex-col gap-2 text-sm text-foreground">
        Input
        <textarea
          className="min-h-20 rounded-md border border-border bg-surface px-3 py-2 font-mono text-sm text-foreground"
          name="input"
          required
          disabled={pending}
          spellCheck={false}
        />
      </label>
      <label className="flex flex-col gap-2 text-sm text-foreground">
        Expected output
        <textarea
          className="min-h-20 rounded-md border border-border bg-surface px-3 py-2 font-mono text-sm text-foreground"
          name="expected"
          required
          disabled={pending}
          spellCheck={false}
        />
      </label>
      {error ? (
        <p className="text-sm text-danger" role="alert">
          {error}
        </p>
      ) : null}
      <button
        className="self-start rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground enabled:hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-elevated disabled:text-text-muted"
        type="submit"
        disabled={pending}
        aria-busy={pending || undefined}
      >
        {pending ? "Adding" : "Add case"}
      </button>
    </form>
  );
}
