import type { ActivityEvent, PlanSummaryItem, Task } from "../../api";
import {
  AUTO_AGENTS,
  END,
  PLANNER,
  PLAN_GATE,
  REQUIREMENTS_GATE,
  START,
  emptyTask,
  isGated,
  type TaskSnapshot,
  type WorkflowGraph,
  type WorkflowSnapshot,
} from "./graph";

/**
 * A visual reaction to one event. "handoff" travels a wire, "dispatch" goes from the
 * Orchestrator to an agent, "report" comes back, "ignite" lights a tile.
 */
export type WorkflowEffect =
  | { type: "handoff"; from: string; to: string }
  | { type: "dispatch"; to: string; rework?: boolean }
  | { type: "report"; from: string }
  | { type: "ignite"; node: string }
  | { type: "burst"; node: string; tone: "done" | "error" | "review" };

/** Events that change the picture. The rest are bookkeeping and are skipped in a replay. */
const VISIBLE = new Set([
  "plan_created",
  "plan_imported",
  "planning_session_started",
  "plan_approved",
  "plan_rejected",
  "requirements_generation_started",
  "requirements_version_ready",
  "requirements_generation_failed",
  "requirements_changes_requested",
  "requirements_approved",
  "auto_task_dispatched",
  "task_claimed",
  "task_execution_prepared",
  "task_execution_resumed",
  "claude_task_session_ended",
  "task_completed",
  "task_failed",
  "task_cancelled",
  "task_retry_queued",
  "dependency_satisfied",
  "auto_chain_paused",
  "auto_chain_resumed",
  "guardrails_passed",
  "guardrails_stopped",
  "task_sent_back",
  "observation_routed",
  "requirements_change_proposed",
  "requirements_change_approved",
  "requirements_change_rejected",
]);

export const isVisible = (event: ActivityEvent) => VISIBLE.has(event.event_type);

/**
 * Positions (event counts) a replay stops at, one per visible event with the
 * bookkeeping that follows it. When the Orchestrator hands out the work, a task
 * becoming ready is not a step of its own.
 */
export function replaySteps(events: ActivityEvent[], automatic = false): number[] {
  const starts = events.flatMap((event, index) => (isStep(event, automatic) ? [index] : []));
  return starts.length ? starts.map((_, step) => starts[step + 1] ?? events.length) : [0];
}

const isStep = (event: ActivityEvent, automatic: boolean) =>
  isVisible(event) && !(automatic && event.event_type === "dependency_satisfied");

/** The event a replay step is about. */
export const stepEvent = (events: ActivityEvent[], count: number, automatic = false) =>
  events.slice(0, count).findLast((event) => isStep(event, automatic));

const text = (value: unknown) => (typeof value === "string" && value ? value : null);

/** Rebuild the state of a plan after its first `count` events. */
export function snapshotAt(
  plan: Pick<PlanSummaryItem, "workflow_mode">,
  tasks: Task[],
  events: ActivityEvent[],
  count: number,
): WorkflowSnapshot {
  const state: Record<string, TaskSnapshot> = Object.fromEntries(tasks.map((task) => [task.task_id, emptyTask()]));
  const product = tasks.filter((task) => task.assigned_agent_id === "product_manager").map((task) => task.task_id);
  const gated = isGated(plan) && product.length > 0;

  let planStatus = "draft";
  let planningActive = false;
  let approved = false;
  let pending = false;
  let changed = false;
  let pausedReason: string | null = null;

  for (const event of events.slice(0, count)) {
    const task = event.task_id ? state[event.task_id] : undefined;

    if (task && event.to_status) {
      if (event.to_status !== task.status) {
        task.awaitingReview = false;
        task.prepared = false;
        task.problem = null;
        if (event.to_status !== "completed") Object.assign(task, { gate: "none", resultReady: false });
      }
      task.status = event.to_status;
      if (event.to_status === "completed") {
        task.resultReady = true;
        task.feedback = null;
        // Plans that ran before the security gate existed have no verdict.
        if (task.gate === "checking") task.gate = "none";
      }
    }

    switch (event.event_type) {
      case "planning_session_started":
        planningActive = true;
        break;
      case "planning_session_ended":
        planningActive = false;
        break;
      case "plan_created":
      case "plan_imported":
        planStatus = "awaiting_approval";
        planningActive = false;
        break;
      case "plan_approved":
        planStatus = "approved";
        break;
      case "plan_rejected":
        planStatus = "rejected";
        break;
      case "auto_task_dispatched":
        if (task) task.automatic = true;
        break;
      case "task_execution_prepared":
        if (task) task.prepared = true;
        break;
      case "task_claimed":
        if (task) task.resultReady = false;
        break;
      case "task_execution_started":
      case "task_execution_resumed":
        if (task) {
          task.awaitingReview = false;
          task.automatic = event.details.mode === "auto";
        }
        break;
      case "claude_task_session_ended":
        if (task && task.status === "running") {
          task.awaitingReview = true;
          task.resultReady = event.details.result_file_present === true;
          if (gated) task.gate = "checking";
        }
        break;
      case "guardrails_passed":
      case "guardrails_accepted":
        if (task) task.gate = "passed";
        break;
      case "guardrails_stopped":
        if (task) task.gate = "stopped";
        break;
      case "task_sent_back":
        if (task) Object.assign(task, { feedback: text(event.details.feedback), rounds: task.rounds + 1 });
        // Your decision also settles the pause; the Orchestrator's own does not touch it.
        if (event.actor === "owner") pausedReason = null;
        break;
      case "observation_routed":
      case "task_reopened":
        if (task) task.feedback = text(event.details.feedback);
        break;
      case "requirements_generation_started":
        pending = false;
        if (task) Object.assign(task, { problem: null, awaitingReview: false, resultReady: false, automatic: true });
        break;
      case "requirements_version_ready":
        pending = true;
        if (task) Object.assign(task, { problem: null, awaitingReview: true, resultReady: true });
        break;
      case "requirements_generation_failed":
        if (task) task.problem = text(event.details.error) ?? "Requirements generation failed.";
        break;
      case "requirements_changes_requested":
        pending = false;
        approved = false;
        if (task) Object.assign(task, { awaitingReview: false, resultReady: false });
        break;
      case "requirements_approved":
        approved = true;
        pending = false;
        pausedReason = null;
        break;
      case "requirements_change_proposed":
        changed = true;
        break;
      case "requirements_change_approved":
        pausedReason = null;
        changed = false;
        break;
      case "requirements_change_rejected":
        changed = false;
        break;
      case "auto_chain_paused":
        pausedReason = text(event.details.reason) ?? "Paused.";
        break;
      case "auto_chain_resumed":
        pausedReason = null;
        break;
    }
  }

  const productDone = product.length > 0 && product.every((id) => state[id].status === "completed");

  return {
    planStatus,
    planningActive,
    requirements: !gated ? "none" : changed ? "changed" : approved ? "approved" : pending || productDone ? "pending" : "waiting",
    pausedReason,
    tasks: state,
  };
}

/** Problems, gate results and feedback per task, which only the events tell. */
export const taskHistory = (plan: PlanSummaryItem, tasks: Task[], events: ActivityEvent[]) =>
  snapshotAt(plan, tasks, events, events.length).tasks;

/** ID of the shield on a task's line to the Orchestrator. */
export const guardId = (taskId: string) => `guard:${taskId}`;

/** Decide which wires and tiles react to an event. */
export function effectsFor(event: ActivityEvent, graph: WorkflowGraph): WorkflowEffect[] {
  const outgoing = (id: string) => graph.edges.filter((edge) => edge.from === id);
  const task = event.task_id && graph.byId.has(event.task_id) ? event.task_id : null;
  const send = (from: string, targets = outgoing(from).map((edge) => edge.to)): WorkflowEffect[] =>
    targets.map((to) => ({ type: "handoff", from, to }));

  switch (event.event_type) {
    case "planning_session_started":
      return send(START);
    case "plan_created":
    case "plan_imported":
      return [...send(START), ...send(PLANNER)];
    case "plan_approved":
      return [{ type: "burst", node: PLAN_GATE, tone: "done" }, ...send(PLAN_GATE)];
    case "plan_rejected":
      return [{ type: "burst", node: PLAN_GATE, tone: "error" }];
    case "requirements_approved":
      return graph.byId.has(REQUIREMENTS_GATE)
        ? [{ type: "burst", node: REQUIREMENTS_GATE, tone: "done" }, ...send(REQUIREMENTS_GATE)]
        : [];
    case "requirements_change_proposed":
      return [{ type: "burst", node: REQUIREMENTS_GATE, tone: "error" }];
    case "requirements_change_approved":
      return [{ type: "burst", node: REQUIREMENTS_GATE, tone: "done" }, ...send(REQUIREMENTS_GATE)];
    case "requirements_change_rejected":
      return [{ type: "burst", node: REQUIREMENTS_GATE, tone: "done" }];
  }

  if (!task) return [];

  const hub = graph.orchestrator.automatic;

  switch (event.event_type) {
    case "guardrails_passed":
      return hub ? [{ type: "burst", node: guardId(task), tone: "done" }] : [];
    case "guardrails_stopped":
      return hub
        ? [
            { type: "burst", node: guardId(task), tone: "error" },
            { type: "burst", node: task, tone: "error" },
          ]
        : [];
    case "task_sent_back":
    case "observation_routed":
      return [{ type: "dispatch", to: task, rework: true }];
    case "auto_task_dispatched":
    case "task_execution_prepared":
      return [{ type: "dispatch", to: task }];
    case "task_claimed":
    case "task_execution_resumed":
      return [{ type: "ignite", node: task }];
    case "claude_task_session_ended":
      return hub ? [{ type: "report", from: task }] : [{ type: "burst", node: task, tone: "review" }];
    case "requirements_version_ready":
      return graph.byId.has(REQUIREMENTS_GATE) ? send(task) : [];
    case "task_completed":
      // Other tasks get their work from the Orchestrator, or light up when they are unlocked.
      return [
        { type: "burst", node: task, tone: "done" },
        ...send(
          task,
          outgoing(task)
            .map((edge) => edge.to)
            .filter((id) => id === REQUIREMENTS_GATE || id === END),
        ),
      ];
    case "dependency_satisfied":
      if (hub) return [];
      return graph.edges
        .filter((edge) => edge.to === task && graph.byId.get(edge.from)?.taskId)
        .map((edge) => ({ type: "handoff", from: edge.from, to: task }));
    case "requirements_generation_failed":
    case "task_failed":
      return [{ type: "burst", node: task, tone: "error" }];
    default:
      return [];
  }
}

// ------------------------------------------------------------------
// Demo
// ------------------------------------------------------------------

const DEMO_ID = "demo";

/**
 * A made-up run of the standard tasks (TASK_TEMPLATE in
 * orchestration/business_service.py) through the Orchestrator, so the page can be shown without
 * running Claude Code. It never touches the API and is labelled in the UI.
 */
export function demoRun(): { plan: PlanSummaryItem; tasks: Task[]; events: ActivityEvent[] } {
  const start = Date.UTC(2026, 0, 5, 9, 0, 0);
  const at = (minutes: number) => new Date(start + minutes * 60_000).toISOString();

  const task = (id: string, title: string, agent: string, depends_on: string[], risk_level: string): Task => ({
    task_id: id,
    plan_id: DEMO_ID,
    title,
    description: "Example task used by the demo run.",
    assigned_agent_id: agent,
    depends_on,
    risk_level,
    status: "awaiting_approval",
    requires_approval: true,
    attempt_count: 1,
    max_attempts: 3,
    last_error: null,
    created_at: at(0),
    updated_at: at(0),
    started_at: null,
    completed_at: null,
  });

  const tasks = [
    task("demo-req", "Software requirements specification", "product_manager", [], "low"),
    task("demo-arch", "Solution architecture", "solution_architect", ["demo-req"], "medium"),
    task("demo-impl", "Implement the application", "developer", ["demo-arch"], "high"),
    task("demo-review", "Code review", "code_reviewer", ["demo-impl"], "medium"),
    task("demo-qa", "Quality assurance", "qa_engineer", ["demo-impl"], "medium"),
    task("demo-ops", "Build and delivery configuration", "devops_engineer", ["demo-review", "demo-qa"], "high"),
  ];

  const events: ActivityEvent[] = [];
  let minute = 0;
  const add = (
    event_type: string,
    task_id: string | null = null,
    to_status: string | null = null,
    details: Record<string, unknown> = {},
    wait = 2,
    actor = "demo",
  ) => {
    minute += wait;
    events.push({
      event_id: events.length + 1,
      plan_id: DEMO_ID,
      task_id,
      event_type,
      from_status: null,
      to_status,
      actor,
      details,
      created_at: at(minute),
    });
  };
  const run = (id: string, minutes: number) => {
    const automatic = AUTO_AGENTS.includes(tasks.find((item) => item.task_id === id)!.assigned_agent_id);
    add(automatic ? "auto_task_dispatched" : "task_execution_prepared", id);
    add("task_claimed", id, "running", {}, 0);
    add("task_execution_started", id, null, { mode: automatic ? "auto" : "manual" }, 0);
    minute += minutes;
    add("claude_task_session_ended", id, null, { result_file_present: true });
  };
  const pass = (id: string, wait = 0) => {
    add("guardrails_passed", id, null, {}, 0);
    add("task_completed", id, "completed", {}, wait);
  };
  const ready = (...ids: string[]) => ids.forEach((id) => add("dependency_satisfied", id, "queued", {}, 0));

  add("plan_created", null, "awaiting_approval");
  add("plan_approved", null, "approved");
  tasks.forEach((item) => add("approval_decision", item.task_id, item.depends_on.length ? "blocked" : "queued", {}, 0));

  add("task_claimed", "demo-req", "running");
  add("requirements_generation_started", "demo-req");
  add("requirements_version_ready", "demo-req", null, { version: 1 }, 9);
  add("task_completed", "demo-req", "completed", {}, 6);
  add("requirements_approved", null, null, {}, 0);
  ready("demo-arch");

  run("demo-arch", 14);
  pass("demo-arch");
  ready("demo-impl");

  // The security gate finds a secret: only a person may decide.
  run("demo-impl", 21);
  add("guardrails_stopped", "demo-impl", null, {}, 0);
  add(
    "auto_chain_paused",
    null,
    null,
    { reason: "Guardrails stopped demo-impl. Possible secrets in: config.py (an API key)." },
    0,
  );
  add("task_sent_back", "demo-impl", "queued", { feedback: "Read the key from the environment", round: 1 }, 6, "owner");
  run("demo-impl", 7);
  pass("demo-impl");
  ready("demo-review", "demo-qa");

  // The reviewer finds a bug: the Orchestrator sends it to whoever caused it.
  run("demo-review", 8);
  add("guardrails_passed", "demo-review", null, {}, 0);
  add("task_sent_back", "demo-impl", "queued", { feedback: "[CODE HIGH] The order total ignores the discount", round: 2 }, 0);
  add("dependency_reopened", "demo-review", "blocked", {}, 0);
  add("dependency_reopened", "demo-qa", "blocked", {}, 0);
  run("demo-impl", 9);
  pass("demo-impl");
  ready("demo-review", "demo-qa");

  run("demo-review", 6);
  pass("demo-review");
  run("demo-qa", 16);
  pass("demo-qa");
  ready("demo-ops");

  // DevOps is started and accepted by a person.
  run("demo-ops", 11);
  pass("demo-ops", 5);

  const plan: PlanSummaryItem = {
    plan_id: DEMO_ID,
    objective: "Example project",
    project_name: "Example project",
    status: "approved",
    execution_status: "running",
    decision_comment: null,
    created_at: at(0),
    updated_at: at(minute),
    planning_status: null,
    planning_workspace: null,
    planning_error: null,
    task_count: tasks.length,
    status_counts: {},
    risk_counts: {},
    agent_counts: {},
    assigned_agents: tasks.map((item) => item.assigned_agent_id),
    workflow_mode: "business_gated",
  };

  return { plan, tasks, events };
}
