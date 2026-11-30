import { cookies } from "next/headers";
import { NextResponse } from "next/server";

import { createEvalCase } from "@/lib/evals";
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

  let input = "";
  let expected = "";
  try {
    const body = (await request.json()) as { input?: unknown; expected?: unknown };
    input = typeof body.input === "string" ? body.input.trim() : "";
    expected = typeof body.expected === "string" ? body.expected.trim() : "";
  } catch {
    return NextResponse.json({ message: "Input is required." }, { status: 400 });
  }
  if (input.length === 0) {
    return NextResponse.json({ message: "Input is required." }, { status: 400 });
  }
  if (expected.length === 0) {
    return NextResponse.json({ message: "Expected output is required." }, { status: 400 });
  }

  try {
    const result = await createEvalCase(token, workspaceId, agentId, input, expected);
    if (!result.ok) {
      return NextResponse.json({ message: result.message }, { status: result.status });
    }
    return NextResponse.json(result.evalCase, { status: 201 });
  } catch (error) {
    const message = error instanceof Error ? error.message : "Could not save the case";
    return NextResponse.json({ message }, { status: 503 });
  }
}
