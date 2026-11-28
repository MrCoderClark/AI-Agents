import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { getAgent, getRun, listRuns, type RunSummary } from "@/lib/agents";
import { accessToken } from "@/lib/workspaces";

import { RunScreen } from "./run-screen";

export const dynamic = "force-dynamic";

type RunPageProps = {
  params: Promise<{ id: string; runId: string }>;
};

export default async function RunPage({ params }: RunPageProps) {
  const { id, runId } = await params;
  const token = await accessToken();
  if (!token) {
    redirect("/sign-in");
  }

  const workspaceId = (await cookies()).get("workspace_id")?.value;
  if (!workspaceId) {
    return (
      <main className="mx-auto flex w-full max-w-xl flex-col gap-4 px-6 py-10">
        <h1 className="text-3xl font-bold text-foreground">Run</h1>
        <p className="text-sm text-muted-foreground">Choose a workspace before opening a run.</p>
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
    return <RunProblem title="Run" message={loadError} />;
  }
  if (!agent) {
    return <RunProblem title="Run" message="That agent is not available." />;
  }

  let run: Awaited<ReturnType<typeof getRun>> = null;
  try {
    run = await getRun(token, workspaceId, agent.id, runId);
  } catch (error) {
    const message = error instanceof Error ? error.message : "Could not load the run";
    return <RunProblem title={agent.name} message={message} />;
  }
  if (!run) {
    return <RunProblem title={agent.name} message="That run is not available." />;
  }
  const loaded = run;

  let history: RunSummary[] = [];
  try {
    history = await listRuns(token, workspaceId, agent.id);
  } catch (error) {
    const message = error instanceof Error ? error.message : "Could not load runs";
    return <RunProblem title={agent.name} message={message} />;
  }
  const visible = history.some((item) => item.id === loaded.id)
    ? history
    : [loaded, ...history].slice(0, 10);

  return (
    <RunScreen agentId={agent.id} agentName={agent.name} run={loaded} history={visible} />
  );
}

function RunProblem({ title, message }: { title: string; message: string }) {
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
