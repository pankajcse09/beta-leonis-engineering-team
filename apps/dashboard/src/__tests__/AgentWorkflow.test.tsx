import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ActivityEvent, PlanSummaryItem, Task, TaskExecution } from "../api";
import {
  END,
  PLAN_GATE,
  REQUIREMENTS_GATE,
  buildGraph,
  focusNode,
  liveSnapshot,
  nodeStates,
  type NodeState,
} from "../lib/workflow/graph";
import { demoRun, effectsFor, replaySteps, snapshotAt } from "../lib/workflow/replay";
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
    expect(graph.byId.get("demo-review")!.lane).toBe(-1);
    expect(graph.byId.get("demo-qa")!.lane).toBe(1);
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
    for (const count of replaySteps(demo.events)) {
      states = nodeStates(graph, snapshotAt(demo.plan, demo.tasks, demo.events, count));
      Object.values(states).forEach((value) => seen.add(value));
    }
    expect([...seen].sort()).toEqual(["completed", "error", "idle", "queued", "review", "running"]);
    expect(Object.values(states).every((value) => value === "completed")).toBe(true);
  });

  it("sends a hand-off along every wire that unlocks a task", () => {
    const graph = buildGraph(demo.plan, demo.tasks, name);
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
    await user.click(within(panel).getByRole("button", { name: /Open Execution Queue/ }));
    expect(props.onOpenQueue).toHaveBeenCalled();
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
