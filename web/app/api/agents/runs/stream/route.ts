import { cookies } from "next/headers";
import { NextResponse } from "next/server";

import { accessToken, apiFetch } from "@/lib/workspaces";

export async function GET(request: Request) {
  const token = await accessToken();
  if (!token) {
    return NextResponse.json({ message: "Unauthorized" }, { status: 401 });
  }
  const workspaceId = (await cookies()).get("workspace_id")?.value;
  if (!workspaceId) {
    return NextResponse.json({ message: "Choose a workspace" }, { status: 400 });
  }
  const url = new URL(request.url);
  const agentId = url.searchParams.get("agentId");
  const runId = url.searchParams.get("runId");
  if (!agentId || !runId) {
    return NextResponse.json({ message: "Choose a run" }, { status: 400 });
  }

  let upstream: Response;
  try {
    upstream = await apiFetch(
      token,
      `/workspaces/${workspaceId}/agents/${agentId}/runs/${runId}/stream`,
      { headers: { Accept: "text/event-stream" } },
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : "Could not reach the API";
    return NextResponse.json({ message }, { status: 503 });
  }
  if (!upstream.ok || upstream.body === null) {
    const message = await upstream.text().catch(() => "Could not open the run stream");
    return NextResponse.json({ message }, { status: upstream.status });
  }
  return new Response(upstream.body, {
    headers: {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache, no-transform",
      "X-Accel-Buffering": "no",
    },
  });
}
