import { cookies } from "next/headers";
import { NextResponse } from "next/server";

import { saveGraph } from "@/lib/agents";
import { accessToken } from "@/lib/workspaces";

export async function PUT(request: Request) {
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

  let graph: unknown;
  try {
    graph = await request.json();
  } catch {
    return NextResponse.json({ message: "Could not read the graph" }, { status: 400 });
  }

  try {
    const result = await saveGraph(token, workspaceId, agentId, graph);
    if (!result.ok) {
      return NextResponse.json({ message: result.message }, { status: result.status });
    }
    return NextResponse.json(result.graph);
  } catch (error) {
    const message = error instanceof Error ? error.message : "Could not save the graph";
    return NextResponse.json({ message }, { status: 503 });
  }
}
