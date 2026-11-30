import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { Rail } from "@/components/canvas/Rail";
import { getAgent } from "@/lib/agents";
import { caseText, getEvalSuite, type EvalCase, type EvalSuite } from "@/lib/evals";
import { accessToken } from "@/lib/workspaces";

import { AddCaseForm } from "./add-case-form";
import { RunSuiteButton } from "./run-suite-button";

export const dynamic = "force-dynamic";

type EvalsPageProps = {
  params: Promise<{ id: string }>;
};

export default async function EvalsPage({ params }: EvalsPageProps) {
  const { id } = await params;
  const token = await accessToken();
  if (!token) {
    redirect("/sign-in");
  }

  const workspaceId = (await cookies()).get("workspace_id")?.value;
  if (!workspaceId) {
    return (
      <main className="mx-auto flex w-full max-w-xl flex-col gap-4 px-6 py-10">
        <h1 className="text-3xl font-bold text-foreground">Evals</h1>
        <p className="text-sm text-muted-foreground">Choose a workspace before opening evals.</p>
        <a className="text-sm text-primary" href="/workspaces">
          Workspaces
        </a>
      </main>
    );
  }

  let agent: Awaited<ReturnType<typeof getAgent>> = null;
  let loadError: string | null = null;
  try {
    agent = await getAgent(token, workspaceId, id);
  } catch (error) {
    loadError = error instanceof Error ? error.message : "Could not load the agent";
  }
  if (loadError) {
    return <EvalProblem title="Evals" message={loadError} />;
  }
  if (!agent) {
    return <EvalProblem title="Evals" message="That agent is not available." />;
  }

  let suite: EvalSuite;
  try {
    suite = await getEvalSuite(token, workspaceId, agent.id);
  } catch (error) {
    const message = error instanceof Error ? error.message : "Could not load evals";
    return <EvalProblem title={agent.name} message={message} />;
  }

  const total = suite.cases.length;
  const passed = suite.cases.filter((item) => item.result?.passed).length;
  const percent = total === 0 ? 0 : Math.round((passed / total) * 100);
  return (
    <div className="flex h-dvh min-h-0">
      <Rail agentId={agent.id} active="evals" />
      <main className="min-w-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex w-full max-w-5xl flex-col gap-8 px-6 py-10">
          <header className="flex flex-col gap-3">
            <a className="text-sm text-primary" href={`/agents/${agent.id}`}>
              Canvas
            </a>
            <h1 className="truncate text-3xl font-bold text-foreground" title={agent.name}>
              {agent.name}
            </h1>
            <p className="text-base text-muted-foreground">{suite.name}</p>
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="flex flex-wrap items-center gap-4 text-sm text-muted-foreground">
                <p>
                  {passed} of {total} passed
                </p>
                <div
                  className="h-2 w-40 overflow-hidden rounded-full bg-elevated"
                  aria-hidden="true"
                >
                  <div className="h-full bg-success" style={{ width: `${percent}%` }} />
                </div>
                <p>Last run: {formatRun(suite.last_run_at)}</p>
                <p>Version: Draft</p>
                <p>Duration: {suite.duration_ms === null ? "Not run" : `${suite.duration_ms} ms`}</p>
              </div>
              <RunSuiteButton agentId={agent.id} disabled={total === 0} />
            </div>
          </header>
          <section className="flex flex-col gap-4 rounded-lg border border-border bg-surface p-6 shadow-e1">
            <h2 className="text-lg font-semibold text-foreground">Add case</h2>
            <AddCaseForm agentId={agent.id} />
          </section>
          <section className="flex flex-col gap-3">
            <h2 className="text-lg font-semibold text-foreground">Cases</h2>
            {total === 0 ? (
              <p className="text-sm text-muted-foreground">No cases yet.</p>
            ) : (
              <div className="overflow-x-auto rounded-lg border border-border">
                <table className="w-full min-w-[720px] text-left text-sm">
                  <thead className="bg-elevated text-muted-foreground">
                    <tr>
                      <th className="px-4 py-3 font-medium" scope="col">
                        Input
                      </th>
                      <th className="px-4 py-3 font-medium" scope="col">
                        Expected
                      </th>
                      <th className="px-4 py-3 font-medium" scope="col">
                        Actual
                      </th>
                      <th className="px-4 py-3 font-medium" scope="col">
                        Result
                      </th>
                      <th className="px-4 py-3 font-medium" scope="col">
                        Latency
                      </th>
                      <th className="px-4 py-3 font-medium" scope="col">
                        Cost
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {suite.cases.map((item) => (
                      <CaseRow key={item.id} item={item} />
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}

function CaseRow({ item }: { item: EvalCase }) {
  const result = item.result;
  return (
    <tr className="border-t border-border align-top">
      <td className="max-w-xs px-4 py-3">
        <pre className="whitespace-pre-wrap break-all font-mono text-xs text-foreground">
          {caseText(item.input)}
        </pre>
      </td>
      <td className="max-w-xs px-4 py-3">
        <pre className="whitespace-pre-wrap break-all font-mono text-xs text-foreground">
          {caseText(item.expected)}
        </pre>
      </td>
      <td className="max-w-xs px-4 py-3">
        {result ? (
          <pre className="whitespace-pre-wrap break-all font-mono text-xs text-foreground">
            {caseText(result.actual)}
          </pre>
        ) : (
          <span className="text-muted-foreground">Not run</span>
        )}
      </td>
      <td className="px-4 py-3">
        <ResultMark result={result} />
      </td>
      <td className="px-4 py-3 text-muted-foreground">
        {result ? `${result.duration_ms} ms` : "Not run"}
      </td>
      <td className="px-4 py-3 text-muted-foreground">Not run</td>
    </tr>
  );
}

function ResultMark({ result }: { result: EvalCase["result"] }) {
  if (result === null) {
    return (
      <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
        <span className="size-2 shrink-0 rounded-full bg-muted-foreground" aria-hidden="true" />
        Not run
      </span>
    );
  }
  if (result.passed) {
    return (
      <span className="inline-flex items-center gap-1 text-xs text-success">
        <span className="size-2 shrink-0 rounded-full bg-success" aria-hidden="true" />
        Passed
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 text-xs text-danger">
      <span className="size-2 shrink-0 bg-danger" aria-hidden="true" />
      Failed
    </span>
  );
}

function formatRun(iso: string | null): string {
  if (iso === null) {
    return "Not run";
  }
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

function EvalProblem({ title, message }: { title: string; message: string }) {
  return (
    <main className="mx-auto flex w-full max-w-xl flex-col gap-4 px-6 py-10">
      <h1 className="text-3xl font-bold text-foreground">{title}</h1>
      <p className="text-sm text-danger" role="alert">
        {message}
      </p>
      <a className="text-sm text-primary" href="/agents">
        Agents
      </a>
    </main>
  );
}
