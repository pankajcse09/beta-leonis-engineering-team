import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ActivityEvent, PlanSummaryItem, Task, TaskExecution } from "../api";
import {
  END,
  PLAN_GATE,
  REQUIREMENTS_GATE,
  buildGraph,
  emptyTask,
  focusNode,
  liveSnapshot,
  nodeStates,
  orchestratorStatus,
  type NodeState,
} from "../lib/workflow/graph";
import { demoRun, effectsFor, guardId, replaySteps, snapshotAt } from "../lib/workflow/replay";
import { AgentWorkflow } from "../pages/AgentWorkflow";
import { stubFetch } from "./fixtures";

const demo = demoRun();
const name = (id: string) => id;
const plan = (overrides: Partial<PlanSummaryItem> = {}): PlanSummaryItem => ({
  ...demo.plan,
  plan_id: "plan-1",
  project_name: "Inventory",
  requirements_state: "approved",
  ...overrides,
});
const task = (id: string, agent: string, depends_on: string[], status = "blocked"): Task => ({
  ...demo.tasks[0],
  task_id: id,
  plan_id: "plan-1",
  title: `Title ${id}`,
  assigned_agent_id: agent,
  depends_on,
  status,
});
const execution = (task_id: string, overrides: Partial<TaskExecution> = {}): TaskExecution => ({
  execution_id: `x-${task_id}`,
  task_id,
  plan_id: "plan-1",
  agent_id: "developer",
  attempt: 1,
  status: "running",
  workspace: "",
  instruction_file: "",
  result_file: "",
  terminal_session_id: "s1",
  exit_code: null,
  result_summary: null,
  error: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  started_at: null,
  finished_at: null,
  mode: "auto",
  ...overrides,
});
const wires = (graph: ReturnType<typeof buildGraph>) => graph.edges.map((edge) => edge.id).sort();

describe("workflow graph", () => {
  it("routes gated plans through the requirements gate and joins parallel work", () => {
    const graph = buildGraph(demo.plan, demo.tasks, name);
    expect(wires(graph)).toEqual(
      [
        "start->planner",
        `planner->${PLAN_GATE}`,
        `${PLAN_GATE}->demo-req`,
        `demo-req->${REQUIREMENTS_GATE}`,
        `${REQUIREMENTS_GATE}->demo-arch`,
        "demo-arch->demo-impl",
        "demo-impl->demo-review",
        "demo-impl->demo-qa",
        "demo-review->demo-ops",
        "demo-qa->demo-ops",
        `demo-ops->${END}`,
      ].sort(),
    );
    // They run one after another, so each has its own column under the rail.
    const [review, qa] = ["demo-review", "demo-qa"].map((id) => graph.byId.get(id)!);
    expect(qa.x).toBeGreaterThan(review.x + review.width);
    // The Orchestrator reaches every agent and sits above all of them.
    const { orchestrator: rail } = graph;
    expect(rail.targets).toHaveLength(6);
    for (const id of rail.targets) {
      const tile = graph.byId.get(id)!;
      expect(tile.x).toBeGreaterThan(rail.x);
      expect(tile.x + tile.width).toBeLessThan(rail.x + rail.width);
      expect(tile.y).toBeGreaterThan(rail.y + rail.height);
    }
  });

  it("draws manual plans without a gate, repeats agents, and drops redundant wires", () => {
    const graph = buildGraph(
      plan({ workflow_mode: "manual" }),
      [task("a", "product_manager", []), task("b", "developer", ["a"]), task("c", "developer", ["a", "b"])],
      name,
    );
    expect(graph.byId.has(REQUIREMENTS_GATE)).toBe(false);
    expect(wires(graph)).toContain("b->c");
    expect(wires(graph)).not.toContain("a->c");
    expect(graph.nodes.filter((node) => node.agentId === "developer")).toHaveLength(2);
  });
});

describe("workflow state", () => {
  const tasks = [task("t-req", "product_manager", [], "completed"), task("t-impl", "developer", ["t-req"], "running")];
  const state = (item: PlanSummaryItem, runs: TaskExecution[], sessions: string[] | null) => {
    const graph = buildGraph(item, tasks, name);
    return nodeStates(graph, liveSnapshot(item, tasks, runs, {}, sessions))["t-impl"];
  };

  it("tells working, ended, lost and blocked sessions apart", () => {
    expect(state(plan(), [execution("t-impl")], ["s1"])).toBe("running");
    expect(state(plan(), [execution("t-impl", { status: "awaiting_review" })], [])).toBe("review");
    expect(state(plan(), [execution("t-impl")], [])).toBe("review");
    expect(state(plan({ auto_paused_reason: "t-impl reported BLOCKED: no database" }), [execution("t-impl")], [])).toBe("error");
    // Another task's ID that merely starts the same way must not match.
    expect(state(plan({ auto_paused_reason: "t-impl-2 reported BLOCKED" }), [execution("t-impl")], ["s1"])).toBe("running");
    expect(
      state(
        plan({ auto_paused_reason: "You stopped t-impl during automatic execution." }),
        [execution("t-impl", { status: "awaiting_review" })],
        [],
      ),
    ).toBe("review");
  });

  it("keeps a result with the security gate until the Orchestrator has decided", () => {
    const item = plan();
    const graph = buildGraph(item, tasks, name);
    const ended = [execution("t-impl", { status: "awaiting_review" })];
    const look = (gate: "checking" | "passed" | "stopped", reason: string | null = null) => {
      const history = { "t-impl": { ...emptyTask(), gate } };
      const snapshot = liveSnapshot(plan({ auto_paused_reason: reason }), tasks, ended, history, []);
      const states = nodeStates(graph, snapshot);
      return [states["t-impl"], orchestratorStatus(graph, states, snapshot).text];
    };
    expect(look("checking")).toEqual(["checking", "Checking the developer's result"]);
    expect(look("passed")).toEqual(["checking", "Checking the developer's result"]);
    expect(look("passed", "t-impl reported a CRITICAL finding")).toEqual(["error", "Stopped. Waiting for you"]);
    expect(look("passed", "You stopped t-impl during automatic execution.")[0]).toBe("review");
    expect(look("stopped", "Guardrails stopped t-impl. Possible secrets")[0]).toBe("error");
  });

  it("returns to the requirements gate when the approval was withdrawn", () => {
    const item = plan({ requirements_state: "change_proposed", auto_paused_reason: "Guardrails stopped t-impl." });
    const graph = buildGraph(item, tasks, name);
    const snapshot = liveSnapshot(item, tasks, [execution("t-impl", { status: "awaiting_review" })]);
    const states = nodeStates(graph, snapshot);
    expect(states[REQUIREMENTS_GATE]).toBe("review");
    expect(focusNode(graph, states, true)).toBe(REQUIREMENTS_GATE);
    expect(orchestratorStatus(graph, states, snapshot).text).toBe("Requirements changed. Approve again");
  });

  it("holds queued tasks behind an unapproved requirements gate", () => {
    const item = plan({ requirements_state: "pending_review" });
    const queued = [tasks[0], task("t-arch", "solution_architect", ["t-req"], "queued")];
    const graph = buildGraph(item, queued, name);
    const states = nodeStates(graph, liveSnapshot(item, queued, []));
    expect(states["t-arch"]).toBe("idle");
    expect(states[REQUIREMENTS_GATE]).toBe("review");
    expect(focusNode(graph, states)).toBe(REQUIREMENTS_GATE);
  });
});

describe("replay", () => {
  it("walks the demo from the plan approval to delivery, through every state", () => {
    const graph = buildGraph(demo.plan, demo.tasks, name);
    const seen = new Set<NodeState>();
    let states: Record<string, NodeState> = {};
    for (const count of replaySteps(demo.events, true)) {
      states = nodeStates(graph, snapshotAt(demo.plan, demo.tasks, demo.events, count));
      Object.values(states).forEach((value) => seen.add(value));
    }
    expect([...seen].sort()).toEqual(["checking", "completed", "error", "idle", "queued", "review", "running"]);
    expect(Object.values(states).every((value) => value === "completed")).toBe(true);
  });

  it("moves reports and orders through the Orchestrator only", () => {
    const graph = buildGraph(demo.plan, demo.tasks, name);
    const effects = (type: string, id: string) =>
      effectsFor(demo.events.find((item) => item.event_type === type && item.task_id === id)!, graph);
    expect(effects("claude_task_session_ended", "demo-impl")).toEqual([{ type: "report", from: "demo-impl" }]);
    expect(effects("guardrails_passed", "demo-arch")).toEqual([{ type: "burst", node: guardId("demo-arch"), tone: "done" }]);
    expect(effects("task_sent_back", "demo-impl")).toEqual([{ type: "dispatch", to: "demo-impl", rework: true }]);
    expect(effects("dependency_satisfied", "demo-ops")).toEqual([]);
  });

  it("shows what was sent back, to whom, and clears it when it is fixed", () => {
    const graph = buildGraph(demo.plan, demo.tasks, name);
    const sent = demo.events.findLastIndex((item) => item.event_type === "task_sent_back");
    const at = (count: number) => {
      const snapshot = snapshotAt(demo.plan, demo.tasks, demo.events, count);
      return { snapshot, hub: orchestratorStatus(graph, nodeStates(graph, snapshot), snapshot) };
    };
    const { snapshot, hub } = at(sent + 3); // with the tasks that build on it held again
    expect(snapshot.tasks["demo-impl"]).toMatchObject({ rounds: 2, gate: "none", feedback: expect.stringMatching(/discount/) });
    expect(snapshot.tasks["demo-review"]).toMatchObject({ status: "blocked", gate: "none", resultReady: false });
    expect(hub).toEqual({ state: "active", text: "Sent back to the developer" });
    const { snapshot: end } = at(demo.events.length);
    expect(end.tasks["demo-impl"]).toMatchObject({ status: "completed", gate: "passed", feedback: null, rounds: 2 });
  });

  it("waits for the human after a stop and goes on after their decision", () => {
    const index = demo.events.findIndex((item) => item.event_type === "auto_chain_paused");
    const reason = (count: number) => snapshotAt(demo.plan, demo.tasks, demo.events, count).pausedReason;
    expect(reason(index + 1)).toMatch(/Possible secrets/);
    expect(reason(index + 2)).toBeNull();
  });

  it("sends a hand-off along every wire that unlocks a task on manual plans", () => {
    const graph = buildGraph(plan({ workflow_mode: "manual" }), demo.tasks, name);
    const event = demo.events.find((item) => item.event_type === "dependency_satisfied" && item.task_id === "demo-ops")!;
    expect(effectsFor(event, graph)).toEqual([
      { type: "handoff", from: "demo-review", to: "demo-ops" },
      { type: "handoff", from: "demo-qa", to: "demo-ops" },
    ]);
  });
});

describe("Agent Workflow page", () => {
  beforeEach(() => {
    vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener: () => {}, removeEventListener: () => {} }));
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  });
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  const actions = () => ({
    onOpenOrchestrator: vi.fn(),
    onOpenQueue: vi.fn(),
    onOpenApprovals: vi.fn(),
    onOpenRequirements: vi.fn(),
    onOpenBuilder: vi.fn(),
  });

  it("shows live states and opens the page where a blocked task is resolved", async () => {
    const tasks = [task("t-req", "product_manager", [], "completed"), task("t-impl", "developer", ["t-req"], "running")];
    const item = plan({ auto_paused_reason: "t-impl reported BLOCKED: no database", status_counts: { running: 1 } });
    const events: ActivityEvent[] = [];
    const stub = stubFetch({
      "GET /api/v1/orchestration/plans/plan-1": () => ({
        json: { plan: item, tasks, executions: [execution("t-impl", { status: "awaiting_review" })] },
      }),
      "GET /api/v1/orchestration/runs/plan-1/events": () => ({ json: { count: 0, items: events } }),
      "GET /api/v1/terminal/sessions": () => ({ json: { count: 0, items: [] } }),
    });
    vi.stubGlobal("fetch", vi.fn(stub.fetchMock));
    const props = actions();
    render(<AgentWorkflow plans={[item]} {...props} />);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: /^Software Developer: Error/ }));
    const panel = screen.getByRole("complementary", { name: "Software Developer details" });
    expect(within(panel).getByText(/no database/)).toBeTruthy();
    expect(within(panel).getByText("Application source code")).toBeTruthy();
    await user.click(within(panel).getByRole("button", { name: /Open Orchestrator/ }));
    expect(props.onOpenOrchestrator).toHaveBeenCalled();
  });

  it("offers the labelled demo when there are no plans, without calling the API", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    render(<AgentWorkflow plans={[]} {...actions()} />);
    expect(screen.getByText("Example data. No agent is running.")).toBeTruthy();
    expect(screen.getByRole("radio", { name: "Live" })).toHaveProperty("disabled", true);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
