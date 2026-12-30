import type { PlanSummaryItem, Task, TaskExecution } from "../../api";

/** What a tile on the Agent Workflow page is showing. */
export type NodeState = "idle" | "queued" | "running" | "checking" | "review" | "completed" | "error" | "cancelled";

export type NodeKind = "trigger" | "agent" | "gate" | "end";

export interface GraphNode {
  id: string;
  kind: NodeKind;
  label: string;
  /** Second line: the task title for agents, who acts for gates. */
  detail: string;
  agentId?: string;
  taskId?: string;
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface GraphEdge {
  id: string;
  from: string;
  to: string;
}

export interface WorkflowGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
  byId: Map<string, GraphNode>;
  /** The rail above the agents. Every report and every order goes through it. */
  orchestrator: { x: number; y: number; width: number; height: number; targets: string[]; automatic: boolean };
  bounds: { minX: number; minY: number; maxX: number; maxY: number };
}

export type RequirementsGate = "none" | "waiting" | "pending" | "approved" | "changed";

/** Everything the page needs to colour the graph at one moment in time. */
export interface WorkflowSnapshot {
  planStatus: string;
  planningActive: boolean;
  requirements: RequirementsGate;
  pausedReason: string | null;
  tasks: Record<string, TaskSnapshot>;
}

/** What the security gate said about a task's latest result. */
export type GateResult = "none" | "checking" | "passed" | "stopped";

export interface TaskSnapshot {
  status: string;
  /** The Claude Code session ended and a person has to decide. */
  awaitingReview: boolean;
  prepared: boolean;
  resultReady: boolean;
  automatic: boolean;
  problem: string | null;
  gate: GateResult;
  /** What the task has to fix, while it is being redone. */
  feedback: string | null;
  /** How often the task was sent back. */
  rounds: number;
}

export const START = "start";
export const PLANNER = "planner";
export const PLAN_GATE = "gate:plan";
export const REQUIREMENTS_GATE = "gate:requirements";
export const END = "end";

/** Same list as AUTO_AGENTS in orchestration/workflow_policy.py. */
export const AUTO_AGENTS = ["solution_architect", "developer", "code_reviewer", "qa_engineer"];
const REQUIREMENTS_AGENT = "product_manager";

const AGENT_SIZE = { width: 222, height: 78 };
const TILE_SIZE = { width: 88, height: 84 };
const GAP_X = 104;
/** Parallel tasks run one after another, so each gets its own column, a step lower. */
const STEP_Y = 136;
const RAIL_HEIGHT = 50;
const RAIL_GAP = 132;

type PlanLike = Pick<PlanSummaryItem, "plan_id" | "objective" | "project_name" | "status" | "workflow_mode">;

export const isGated = (plan: Pick<PlanSummaryItem, "workflow_mode">) =>
  plan.workflow_mode === "gated_auto" || plan.workflow_mode === "business_gated";

/** True when `target` can be reached from `from` without using the direct link. */
function hasLongerPath(from: string, target: string, next: Map<string, Set<string>>) {
  const seen = new Set<string>();
  const stack = [...(next.get(from) ?? [])].filter((id) => id !== target);
  while (stack.length) {
    const id = stack.pop()!;
    if (id === target) return true;
    if (seen.has(id)) continue;
    seen.add(id);
    stack.push(...(next.get(id) ?? []));
  }
  return false;
}

/**
 * Draw a plan from its real tasks and dependencies, so plans with several
 * tasks per agent, parallel branches or no requirements gate all look right.
 */
export function buildGraph(plan: PlanLike, tasks: Task[], agentLabel: (id: string) => string): WorkflowGraph {
  const known = new Set(tasks.map((task) => task.task_id));
  const product = new Set(tasks.filter((t) => t.assigned_agent_id === REQUIREMENTS_AGENT).map((t) => t.task_id));
  const gated = isGated(plan) && product.size > 0;

  const next = new Map<string, Set<string>>();
  const link = (from: string, to: string) => {
    if (!next.has(from)) next.set(from, new Set());
    next.get(from)!.add(to);
  };

  link(START, PLANNER);
  link(PLANNER, PLAN_GATE);

  for (const task of tasks) {
    const dependencies = task.depends_on.filter((id) => known.has(id));
    const held = gated && !product.has(task.task_id);
    for (const id of dependencies) {
      if (held && product.has(id)) link(REQUIREMENTS_GATE, task.task_id);
      else link(id, task.task_id);
    }
    if (!dependencies.length) link(held ? REQUIREMENTS_GATE : PLAN_GATE, task.task_id);
  }

  if (gated) {
    for (const id of product) {
      const feedsProduct = [...(next.get(id) ?? [])].some((child) => product.has(child));
      if (!feedsProduct) link(id, REQUIREMENTS_GATE);
    }
  }

  const ids = [START, PLANNER, PLAN_GATE, ...(gated ? [REQUIREMENTS_GATE] : []), ...known];
  for (const id of ids) if (id !== START && !next.get(id)?.size) link(id, END);

  // A link that only repeats a longer chain adds a wire but no information.
  const edges: GraphEdge[] = [];
  for (const [from, targets] of next) {
    for (const to of targets) {
      if (!hasLongerPath(from, to, next)) edges.push({ id: `${from}->${to}`, from, to });
    }
  }

  const layer = new Map<string, number>();
  const parents = new Map<string, string[]>();
  for (const edge of edges) parents.set(edge.to, [...(parents.get(edge.to) ?? []), edge.from]);
  const depth = (id: string, trail: Set<string>): number => {
    const cached = layer.get(id);
    if (cached !== undefined) return cached;
    if (trail.has(id)) return 0; // invalid plan with a cycle: still draw it
    trail.add(id);
    const value = Math.max(-1, ...(parents.get(id) ?? []).map((parent) => depth(parent, trail))) + 1;
    trail.delete(id);
    layer.set(id, value);
    return value;
  };
  [...ids, END].forEach((id) => depth(id, new Set()));

  const taskById = new Map(tasks.map((task) => [task.task_id, task]));
  const describe = (id: string): Pick<GraphNode, "kind" | "label" | "detail" | "agentId" | "taskId"> => {
    if (id === START) return { kind: "trigger", label: "Your request", detail: plan.project_name || plan.objective };
    if (id === PLANNER)
      return { kind: "agent", label: "Planner", detail: "Splits the request into tasks", agentId: "planner" };
    if (id === PLAN_GATE) return { kind: "gate", label: "Plan approval", detail: "You decide" };
    if (id === REQUIREMENTS_GATE) return { kind: "gate", label: "Requirements approval", detail: "You decide" };
    if (id === END) return { kind: "end", label: "Delivered", detail: "All tasks complete" };
    const task = taskById.get(id)!;
    return {
      kind: "agent",
      label: agentLabel(task.assigned_agent_id),
      detail: task.title,
      agentId: task.assigned_agent_id,
      taskId: id,
    };
  };

  const columns: string[][] = [];
  for (const id of [...ids, END]) (columns[layer.get(id)!] ??= []).push(id);

  // Parallel tiles keep the order the chain runs them in.
  const order = (id: string) => AUTO_AGENTS.indexOf(taskById.get(id)?.assigned_agent_id ?? "");
  for (const column of columns) column.sort((a, b) => order(a) - order(b));

  const nodes: GraphNode[] = [];
  let x = 0;
  columns.forEach((column) => {
    column.forEach((id, row) => {
      const info = describe(id);
      const size = info.kind === "agent" ? AGENT_SIZE : TILE_SIZE;
      nodes.push({ id, ...info, ...size, x, y: row * STEP_Y - size.height / 2 });
      x += size.width + GAP_X;
    });
  });

  const byId = new Map(nodes.map((node) => [node.id, node]));
  const automatic = isGated(plan);
  const targets = tasks.map((task) => task.task_id);
  const tiles = targets.map((id) => byId.get(id)!);
  const left = Math.min(...tiles.map((tile) => tile.x), x) - 20;
  const right = Math.max(...tiles.map((tile) => tile.x + tile.width), left + 400) + 20;
  const orchestrator = {
    x: left,
    y: -AGENT_SIZE.height / 2 - RAIL_GAP - RAIL_HEIGHT,
    width: right - left,
    height: RAIL_HEIGHT,
    targets,
    automatic,
  };

  return {
    nodes,
    edges,
    byId,
    orchestrator,
    bounds: {
      minX: -60,
      minY: orchestrator.y - 40,
      maxX: x - GAP_X + 60,
      maxY: Math.max(...nodes.map((node) => node.y + node.height)) + 330,
    },
  };
}

// ------------------------------------------------------------------
// State
// ------------------------------------------------------------------

export const emptyTask = (status = "awaiting_approval"): TaskSnapshot => ({
  status,
  awaitingReview: false,
  prepared: false,
  resultReady: false,
  automatic: false,
  problem: null,
  gate: "none",
  feedback: null,
  rounds: 0,
});

const escape = (value: string) => value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

const names = (reason: string | null, taskId: string) =>
  reason !== null && new RegExp(`(^|[^\\w-])${escape(taskId)}([^\\w-]|$)`).test(reason);

/**
 * The Orchestrator records why it stopped as a sentence naming the task. Stopping
 * a session yourself also pauses it; that needs review, but it is not an error.
 */
export function pauseProblem(taskId: string, reason: string | null) {
  return names(reason, taskId) && !reason!.startsWith("You stopped") ? reason : null;
}

/** The result is with the security gate or the router, not with the human. */
const beingChecked = (taskId: string, task: TaskSnapshot, reason: string | null) =>
  task.gate === "checking" || (task.gate === "passed" && task.automatic && !names(reason, taskId));

export function taskState(taskId: string, snapshot: WorkflowSnapshot): NodeState {
  const task = snapshot.tasks[taskId];
  if (!task) return "idle";
  switch (task.status) {
    case "completed":
      return "completed";
    case "failed":
      return "error";
    case "cancelled":
    case "rejected":
      return "cancelled";
    case "running":
      if (task.problem || pauseProblem(taskId, snapshot.pausedReason)) return "error";
      if (!task.awaitingReview) return "running";
      return beingChecked(taskId, task, snapshot.pausedReason) ? "checking" : "review";
    case "queued":
      return pauseProblem(taskId, snapshot.pausedReason) ? "error" : "queued";
    default:
      return "idle";
  }
}

export function nodeStates(graph: WorkflowGraph, snapshot: WorkflowSnapshot): Record<string, NodeState> {
  const result: Record<string, NodeState> = {};
  const draft = snapshot.planStatus === "draft";
  const rejected = snapshot.planStatus === "rejected";
  const taskNodes = graph.nodes.filter((node) => node.taskId);

  for (const node of graph.nodes) {
    if (node.taskId) {
      const state = taskState(node.taskId, snapshot);
      // Queued behind the requirements gate means nothing can pick it up yet.
      const held =
        state === "queued" &&
        node.agentId !== REQUIREMENTS_AGENT &&
        ["waiting", "pending", "changed"].includes(snapshot.requirements);
      result[node.id] = held ? "idle" : state;
    } else if (node.id === START) result[node.id] = "completed";
    else if (node.id === PLANNER) result[node.id] = draft ? (snapshot.planningActive ? "running" : "queued") : "completed";
    else if (node.id === PLAN_GATE)
      result[node.id] = draft
        ? "idle"
        : rejected
          ? "cancelled"
          : snapshot.planStatus === "awaiting_approval"
            ? "review"
            : "completed";
    else if (node.id === REQUIREMENTS_GATE)
      result[node.id] =
        snapshot.requirements === "approved"
          ? "completed"
          : snapshot.requirements === "pending" || snapshot.requirements === "changed"
            ? "review"
            : "idle";
    else {
      const open = taskNodes.filter((item) => !["completed", "cancelled"].includes(taskState(item.taskId!, snapshot)));
      result[node.id] = taskNodes.length && !open.length && !rejected ? "completed" : "idle";
    }
  }
  return result;
}

const FOCUS_ORDER: NodeState[] = ["running", "checking", "error", "review", "queued"];

/** The tile the camera follows: where work is happening, or what needs you. */
export function focusNode(graph: WorkflowGraph, states: Record<string, NodeState>, requirementsChanged = false): string {
  // A withdrawn approval holds everything, so it matters more than the task that caused it.
  if (requirementsChanged && states[REQUIREMENTS_GATE] === "review") return REQUIREMENTS_GATE;
  for (const state of FOCUS_ORDER) {
    const match = graph.nodes.find((node) => states[node.id] === state);
    if (match) return match.id;
  }
  const done = graph.nodes.filter((node) => states[node.id] === "completed");
  return done.at(-1)?.id ?? START;
}

/** What the Orchestrator is doing, in a few words. */
export function orchestratorStatus(
  graph: WorkflowGraph,
  states: Record<string, NodeState>,
  snapshot: WorkflowSnapshot,
): { state: "standby" | "active" | "paused"; text: string } {
  if (!graph.orchestrator.automatic) return { state: "standby", text: "You start each task" };
  if (snapshot.requirements === "changed") return { state: "paused", text: "Requirements changed. Approve again" };
  if (snapshot.pausedReason) return { state: "paused", text: "Stopped. Waiting for you" };

  const find = (test: (id: string) => boolean) => graph.nodes.find((node) => node.taskId && test(node.taskId));
  const checking = find((id) => states[id] === "checking");
  if (checking) return { state: "active", text: `Checking the ${checking.label}'s result` };
  const redo = find((id) => Boolean(snapshot.tasks[id]?.feedback) && ["queued", "running"].includes(states[id]));
  if (redo) return { state: "active", text: `Sent back to the ${redo.label}` };
  const running = find((id) => states[id] === "running");
  if (running) return { state: "active", text: `${running.label} is working` };
  if (graph.nodes.some((node) => states[node.id] === "review" || states[node.id] === "error"))
    return { state: "paused", text: "Waiting for you" };
  const ready = find((id) => states[id] === "queued");
  if (ready)
    return AUTO_AGENTS.includes(ready.agentId!)
      ? { state: "active", text: `Starting the ${ready.label}` }
      : { state: "paused", text: `Waiting for you to start the ${ready.label}` };
  return { state: "standby", text: "Standing by" };
}

/** Current state as reported by the API. `history` adds what only the events tell. */
export function liveSnapshot(
  plan: PlanSummaryItem,
  tasks: Task[],
  executions: TaskExecution[],
  history: Record<string, TaskSnapshot> = {},
  activeSessions: string[] | null = null,
): WorkflowSnapshot {
  const latest = new Map<string, TaskExecution>();
  for (const execution of executions) {
    const seen = latest.get(execution.task_id);
    if (!seen || execution.created_at > seen.created_at) latest.set(execution.task_id, execution);
  }

  const requirementsPending = plan.requirements_state === "pending_review";

  return {
    planStatus: plan.status,
    planningActive: plan.planning_status === "planning_in_progress",
    requirements: !isGated(plan)
      ? "none"
      : plan.requirements_state === "approved"
        ? "approved"
        : plan.requirements_state === "change_proposed"
          ? "changed"
        : requirementsPending
          ? "pending"
          : plan.requirements_state === "not_required"
            ? "none"
            : "waiting",
    pausedReason: plan.auto_paused_reason ?? null,
    tasks: Object.fromEntries(
      tasks.map((task) => {
        const execution = latest.get(task.task_id);
        // The Product Manager of a business plan is reviewed at the gate, not per session.
        // A session that vanished (for example, the backend restarted) also needs a decision.
        const lost =
          execution?.status === "running" &&
          activeSessions !== null &&
          execution.terminal_session_id !== null &&
          !activeSessions.includes(execution.terminal_session_id);
        const waiting =
          execution?.mode === "headless" ? requirementsPending : execution?.status === "awaiting_review" || lost;
        return [
          task.task_id,
          {
            status: task.status,
            awaitingReview: waiting,
            prepared: execution?.status === "prepared",
            resultReady: task.status === "completed" || (waiting && !lost),
            automatic: execution?.mode === "auto" || execution?.mode === "headless",
            problem: history[task.task_id]?.problem ?? null,
            gate: history[task.task_id]?.gate ?? "none",
            feedback: history[task.task_id]?.feedback ?? null,
            rounds: history[task.task_id]?.rounds ?? 0,
          },
        ];
      }),
    ),
  };
}
