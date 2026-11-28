import { cookies } from "next/headers";
import { NextResponse } from "next/server";

import { createRun } from "@/lib/agents";
import { accessToken } from "@/lib/workspaces";

export async function POST(request: Request) {
  const token = await accessToken();
  if (!token) {
    return NextResponse.json({ message: "Unauthorized" }, { status: 401 });
  }
  const workspaceId = (await cookies()).get("workspace_id")?.value;
  if (!workspaceId) {
    return NextResponse.json({ message: "Choose a workspace" }, { status: 400 });
  }
  const agentId = new URL(request.url).searchParams.get("agentId");
  if (!agentId) {
    return NextResponse.json({ message: "Choose an agent" }, { status: 400 });
  }

  try {
    const result = await createRun(token, workspaceId, agentId);
    if (!result.ok) {
      return NextResponse.json({ message: result.message }, { status: result.status });
    }
    return NextResponse.json({ run_id: result.runId }, { status: 202 });
  } catch (error) {
    const message = error instanceof Error ? error.message : "Could not start the run";
    return NextResponse.json({ message }, { status: 503 });
  }
}
