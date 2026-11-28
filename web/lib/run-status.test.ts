import assert from "node:assert/strict";
import { test } from "node:test";

import {
  applyNodeStatus,
  cardStatusWord,
  readRunFinished,
  readStepEvent,
  runStatusLabel,
} from "./run-status.ts";

test("a node stays idle until a run status arrives", () => {
  assert.equal(cardStatusWord(undefined, 0, 0), "Idle");
  assert.equal(cardStatusWord(undefined, 2, 0), "2 errors");
  assert.equal(cardStatusWord(undefined, 0, 1), "1 warning");
});

test("a run status replaces idle, errors, and warnings", () => {
  assert.equal(cardStatusWord("running", 1, 1), "Running");
  assert.equal(cardStatusWord("success", 0, 0), "Success");
  assert.equal(cardStatusWord("failed", 0, 0), "Failed");
  assert.equal(cardStatusWord("skipped", 0, 0), "Skipped");
  assert.equal(runStatusLabel("queued"), "Queued");
});

test("step events update one node and ignore unknown statuses", () => {
  const started = readStepEvent(
    JSON.stringify({ node_id: "n1", status: "running", node_title: "Build" }),
  );
  assert.deepEqual(started, { node_id: "n1", status: "running", node_title: "Build" });
  assert.equal(readStepEvent(JSON.stringify({ node_id: "n1", status: "ok" })), null);
  const next = applyNodeStatus({}, started!);
  assert.deepEqual(next, { n1: "running" });
  assert.equal(applyNodeStatus(next, started!), next);
  const finished = readStepEvent(
    JSON.stringify({ node_id: "n1", status: "success", node_title: "" }),
  );
  assert.equal(finished?.node_title, "Node");
  assert.deepEqual(applyNodeStatus(next, finished!), { n1: "success" });
});

test("a finished run is success or failed", () => {
  assert.deepEqual(readRunFinished(JSON.stringify({ status: "success" })), { status: "success" });
  assert.deepEqual(readRunFinished(JSON.stringify({ status: "failed" })), { status: "failed" });
  assert.equal(readRunFinished(JSON.stringify({ status: "running" })), null);
  assert.equal(readRunFinished("not json"), null);
});
