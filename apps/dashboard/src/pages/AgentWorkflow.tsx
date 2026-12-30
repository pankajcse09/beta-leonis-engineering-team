import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { AlertCircle, ArrowRight, FlaskConical, History, Pause, Play, Radio, RotateCcw, X } from "lucide-react";

import type { ActivityEvent, PlanSummaryItem, Task, TaskExecution } from "../api";
import { WorkflowCanvas, type WorkflowCanvasHandle } from "../components/workflow/WorkflowCanvas";
import { STATE_LABELS } from "../components/workflow/labels";
import { agentName, eventLabel, formatDateTime, humanize, planTitle } from "../lib/ui";
import { AGENT_PROFILES } from "../lib/workflow/agents";
import {
  PLAN_GATE,
  REQUIREMENTS_GATE,
  buildGraph,
  focusNode,
  isGated,
  liveSnapshot,
  nodeStates,
  pauseProblem,
  type GraphNode,
  type NodeState,
  type WorkflowGraph,
  type WorkflowSnapshot,
} from "../lib/workflow/graph";
import { demoRun, isVisible, replaySteps, snapshotAt, stepEvent, taskHistory } from "../lib/workflow/replay";
import { useLivePlan } from "../lib/workflow/useLivePlan";

import "../components/workflow/workflow.css";

type Mode = "live" | "replay" | "demo";
const SPEEDS = [1, 2, 4];

/** Hand-offs need time to travel; everything else can follow quickly. */
const STEP_MS: Record<string, number> = {
  plan_created: 3000,
  plan_imported: 3000,
  plan_approved: 1900,
  requirements_approved: 1900,
  requirements_version_ready: 1900,
  dependency_satisfied: 1700,
  task_claimed: 2100,
  claude_task_session_ended: 1500,
  guardrails_stopped: 2200,
  auto_chain_paused: 3000,
  task_sent_back: 2600,
  requirements_change_proposed: 3000,
  requirements_change_approved: 1900,
};

export interface AgentWorkflowProps {
  plans: PlanSummaryItem[];
  onOpenOrchestrator: () => void;
  onOpenQueue: () => void;
  onOpenApprovals: (planId: string) => void;
  onOpenRequirements: () => void;
  onOpenBuilder: (planId: string) => void;
}

function defaultPlan(plans: PlanSummaryItem[]) {
  const usable = plans.filter((plan) => plan.task_count > 0);
  const rank = (plan: PlanSummaryItem) => (plan.status_counts.running ? 0 : plan.status === "approved" ? 1 : 2);
  return [...usable].sort((a, b) => rank(a) - rank(b) || b.updated_at.localeCompare(a.updated_at))[0]?.plan_id ?? null;
}

export function AgentWorkflow(props: AgentWorkflowProps) {
  const { plans } = props;
  const canvas = useRef<WorkflowCanvasHandle>(null);

  const [chosenPlan, setChosenPlan] = useState<string | null>(null);
  const [chosenMode, setChosenMode] = useState<Mode>("live");
  const [step, setStep] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const planId = chosenPlan && plans.some((plan) => plan.plan_id === chosenPlan) ? chosenPlan : defaultPlan(plans);
  const mode: Mode = planId ? chosenMode : "demo";

  const onEvents = useCallback(
    (events: ActivityEvent[]) => {
      if (mode === "live") canvas.current?.play(events);
    },
    [mode],
  );
  const live = useLivePlan(planId, onEvents);
  const demo = useMemo(() => demoRun(), []);

  const plan = mode === "demo" ? demo.plan : live.details?.plan;
  const tasks = mode === "demo" ? demo.tasks : live.details?.tasks;
  const events = mode === "demo" ? demo.events : live.events;
  const executions = mode === "live" ? live.details?.executions : undefined;

  // Polling returns new objects every time; only redraw when the shape changes.
  const shape = plan && tasks ? JSON.stringify({ plan: pickPlan(plan), tasks: tasks.map(pickTask) }) : "";
  const graph = useMemo(() => {
    if (!shape) return null;
    const parsed = JSON.parse(shape) as { plan: PlanSummaryItem; tasks: Task[] };
    return buildGraph(parsed.plan, parsed.tasks, agentName);
  }, [shape]);

  const automatic = Boolean(plan && isGated(plan));
  const steps = useMemo(() => replaySteps(events, automatic), [events, automatic]);
  const last = steps.length - 1;
  const position = Math.min(step, last);
  const running = mode !== "live" && playing && position < last;

  const snapshot = useMemo<WorkflowSnapshot | null>(() => {
    if (!plan || !tasks) return null;
    if (mode !== "live") return snapshotAt(plan, tasks, events, steps[position]);
    return liveSnapshot(plan, tasks, executions ?? [], taskHistory(plan, tasks, events), live.sessions);
  }, [plan, tasks, executions, events, live.sessions, mode, steps, position]);

  // A task added between two polls must not reach a graph without it.
  const states = useMemo(() => (graph && snapshot ? nodeStates(graph, snapshot) : null), [graph, snapshot]);

  useEffect(() => {
    if (!running) return;
    const current = stepEvent(events, steps[position], automatic);
    const timer = window.setTimeout(
      () => {
        setStep(position + 1);
        canvas.current?.play(events.slice(steps[position], steps[position + 1]));
      },
      (STEP_MS[current?.event_type ?? ""] ?? 1100) / speed,
    );
    return () => window.clearTimeout(timer);
  }, [running, position, events, steps, speed, automatic]);

  const changeMode = (next: Mode) => {
    canvas.current?.reset();
    setChosenPlan(planId); // do not jump to another plan during a replay
    setChosenMode(next);
    setSelectedId(null);
    setStep(0);
    setPlaying(next !== "live");
  };

  const seek = (value: number) => {
    canvas.current?.reset();
    setPlaying(false);
    setStep(value);
  };

  const modes: Array<{ key: Mode; label: string; icon: typeof Radio; title: string }> = [
    { key: "live", label: "Live", icon: Radio, title: "What is happening now" },
    { key: "replay", label: "Replay", icon: History, title: "Play back this plan's recorded events" },
    { key: "demo", label: "Demo", icon: FlaskConical, title: "A made-up run for showing how the workflow works" },
  ];

  const selected = selectedId ? graph?.byId.get(selectedId) : undefined;
  const focusId = graph && states ? focusNode(graph, states, snapshot?.requirements === "changed") : "";
  const complete = snapshot ? Object.values(snapshot.tasks).filter((task) => task.status === "completed").length : 0;
  const currentEvent = stepEvent(events, steps[position], automatic);
  const shown = (mode === "live" ? events : events.slice(0, steps[position])).filter(isVisible).slice(-4).reverse();
  const taskById = new Map((tasks ?? []).map((task) => [task.task_id, task]));

  return (
    <section className="wf-page">
      {live.error && mode !== "demo" && (
        <div className="inline-error" role="alert">
          <AlertCircle size={16} />
          <div>
            <strong>{live.error}</strong> {live.details ? "Showing the last known state." : ""}
          </div>
        </div>
      )}

      {graph && states && snapshot && plan ? (
        <WorkflowCanvas
          // A different graph starts with a fresh camera and no leftover sparks.
          key={`${mode}:${plan.plan_id}`}
          ref={canvas}
          graph={graph}
          states={states}
          snapshot={snapshot}
          focusId={focusId}
          selectedId={selected ? selectedId : null}
          onSelect={setSelectedId}
          panelOpen={Boolean(selected)}
          onOpenOrchestrator={mode === "live" && automatic ? props.onOpenOrchestrator : undefined}
        >
          <div className="wf-bar wf-source">
            <div className="wf-modes" role="radiogroup" aria-label="Data shown">
              {modes.map(({ key, label, icon: Icon, title }) => (
                <button
                  key={key}
                  type="button"
                  role="radio"
                  aria-checked={mode === key}
                  className={mode === key ? "active" : ""}
                  disabled={key !== "demo" && !planId}
                  title={title}
                  onClick={() => changeMode(key)}
                >
                  <Icon size={14} /> {label}
                </button>
              ))}
            </div>
            {mode === "demo" ? (
              <span className="wf-note">Example data. No agent is running.</span>
            ) : (
              <select
                aria-label="Plan"
                value={planId ?? ""}
                onChange={(event) => {
                  setChosenPlan(event.target.value);
                  setSelectedId(null);
                  setStep(0);
                }}
              >
                {plans.map((item) => (
                  <option key={item.plan_id} value={item.plan_id}>
                    {planTitle(item)}
                  </option>
                ))}
              </select>
            )}
          </div>

          <div className="wf-log" aria-label="Latest events">
            <h3>
              Events <span>{complete} of {tasks?.length ?? 0} tasks complete</span>
            </h3>
            <ol>
              {shown.map((event) => (
                <li key={event.event_id}>
                  <time dateTime={event.created_at}>{clock(event.created_at)}</time>
                  <span>
                    {eventLabel(event.event_type)}
                    {event.task_id && taskById.has(event.task_id) && (
                      <em> · {agentName(taskById.get(event.task_id)!.assigned_agent_id)}</em>
                    )}
                  </span>
                </li>
              ))}
              {!shown.length && <li>No events yet.</li>}
            </ol>
          </div>

          <div className={`wf-bar wf-status ${states[focusId]}`}>
            <p aria-live="polite">{describe(graph.byId.get(focusId)!, states[focusId], snapshot)}</p>
            {mode !== "live" && (
              <div className="wf-transport" role="group" aria-label="Playback">
                <button
                  type="button"
                  aria-label={running ? "Pause" : position >= last ? "Play again" : "Play"}
                  onClick={() => {
                    if (running) setPlaying(false);
                    else {
                      if (position >= last) setStep(0);
                      setPlaying(true);
                    }
                  }}
                >
                  {running ? <Pause size={16} /> : position >= last ? <RotateCcw size={16} /> : <Play size={16} />}
                </button>
                <input
                  type="range"
                  min={0}
                  max={last}
                  value={position}
                  aria-label="Position in the run"
                  aria-valuetext={currentEvent ? `${eventLabel(currentEvent.event_type)}, step ${position + 1} of ${last + 1}` : undefined}
                  onChange={(event) => seek(Number(event.target.value))}
                />
                <output>
                  {position + 1}/{last + 1}
                </output>
                <button type="button" title="Playback speed" onClick={() => setSpeed(SPEEDS[(SPEEDS.indexOf(speed) + 1) % SPEEDS.length])}>
                  {speed}×
                </button>
              </div>
            )}
          </div>

          {selected && (
            <NodePanel
              node={selected}
              state={states[selected.id]}
              graph={graph}
              states={states}
              snapshot={snapshot}
              plan={plan}
              task={selected.taskId ? taskById.get(selected.taskId) : undefined}
              executions={executions}
              onSelect={setSelectedId}
              actions={props}
              live={mode === "live"}
            />
          )}
        </WorkflowCanvas>
      ) : (
        <div className="wf-stage wf-empty" role="status">
          {live.error ? "The workflow could not be loaded." : "Loading workflow…"}
        </div>
      )}
    </section>
  );
}

const pickPlan = ({ plan_id, objective, project_name, status, workflow_mode }: PlanSummaryItem) => ({
  plan_id,
  objective,
  project_name,
  status,
  workflow_mode,
});

const pickTask = ({ task_id, title, assigned_agent_id, depends_on }: Task) => ({
  task_id,
  title,
  assigned_agent_id,
  depends_on,
});

const clock = (value: string) =>
  new Date(value).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });

function describe(node: GraphNode, state: NodeState, snapshot: WorkflowSnapshot) {
  if (node.id === PLAN_GATE && state === "review") return "Waiting for you to approve the plan.";
  if (node.id === REQUIREMENTS_GATE && snapshot.requirements === "changed")
    return "The approved requirements would change. Approve the new version or restore the old one.";
  if (node.id === REQUIREMENTS_GATE && state === "review") return "Waiting for you to approve the requirements.";
  if (node.kind === "end") return "All tasks are complete.";
  if (node.taskId) {
    const problem = snapshot.tasks[node.taskId]?.problem ?? pauseProblem(node.taskId, snapshot.pausedReason);
    if (state === "error") return problem ?? `${node.label} failed: ${node.detail}`;
    if (state === "review")
      return snapshot.requirements === "pending" && node.agentId === "product_manager"
        ? "The requirements are ready for you to approve."
        : `${node.label}'s session has ended. Review the result: ${node.detail}`;
    if (state === "checking") return `The Orchestrator is checking the ${node.label}'s result.`;
    const feedback = snapshot.tasks[node.taskId]?.feedback;
    if (feedback && (state === "running" || state === "queued"))
      return `${node.label} ${state === "running" ? "is fixing" : "has to fix"}: ${feedback}`;
    if (state === "running") return `${node.label} is working on: ${node.detail}`;
    if (state === "queued") return `${node.label} is ready to start: ${node.detail}`;
  }
  if (node.id === "planner" && state !== "completed") return "The plan is still being written.";
  return "Nothing is running right now.";
}

function NodePanel({
  node,
  state,
  graph,
  states,
  snapshot,
  plan,
  task,
  executions,
  onSelect,
  actions,
  live,
}: {
  node: GraphNode;
  state: NodeState;
  graph: WorkflowGraph;
  states: Record<string, NodeState>;
  snapshot: WorkflowSnapshot;
  plan: PlanSummaryItem;
  task: Task | undefined;
  executions: TaskExecution[] | undefined;
  onSelect: (id: string | null) => void;
  actions: AgentWorkflowProps;
  live: boolean;
}) {
  const profile = node.agentId ? AGENT_PROFILES[node.agentId] : undefined;
  const execution = executions
    ?.filter((item) => item.task_id === node.taskId)
    .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const problem = task && (snapshot.tasks[task.task_id]?.problem ?? pauseProblem(task.task_id, snapshot.pausedReason) ?? (live ? task.last_error : null));
  const before = graph.edges.filter((edge) => edge.to === node.id).map((edge) => edge.from);
  const after = graph.edges.filter((edge) => edge.from === node.id).map((edge) => edge.to);
  const gated = isGated(plan);
  const snap = task && snapshot.tasks[task.task_id];
  const managed = plan.workflow_mode === "business_gated" && node.agentId === "product_manager";

  let action: { label: string; run: () => void } | null = null;
  if (live) {
    if (node.id === PLAN_GATE && state === "review") action = { label: "Open Approval Center", run: () => actions.onOpenApprovals(plan.plan_id) };
    else if (node.id === REQUIREMENTS_GATE && snapshot.requirements === "changed") action = { label: "Open Orchestrator", run: actions.onOpenOrchestrator };
    else if ((node.id === REQUIREMENTS_GATE || managed) && state !== "completed")
      action =
        plan.workflow_mode === "business_gated"
          ? { label: "Open Requirements Review", run: actions.onOpenRequirements }
          : { label: "Open Approval Center", run: () => actions.onOpenApprovals(plan.plan_id) };
    else if (node.id === "planner" && plan.status === "draft") action = { label: "Open Plan Builder", run: () => actions.onOpenBuilder(plan.plan_id) };
    else if (task && gated && ["queued", "review", "error"].includes(state)) action = { label: "Open Orchestrator", run: actions.onOpenOrchestrator };
    else if (task && ["queued", "running", "review", "error"].includes(state)) action = { label: "Open Execution Queue", run: actions.onOpenQueue };
  }

  const links = (title: string, ids: string[]) =>
    ids.length > 0 && (
      <div className="wf-panel-links">
        <h4>{title}</h4>
        {ids.map((id) => (
          <button key={id} type="button" onClick={() => onSelect(id)}>
            <i className={`wf-dot ${states[id]}`} />
            <span title={graph.byId.get(id)!.detail}>
              {graph.byId.get(id)!.label}
              {graph.byId.get(id)!.taskId && <em> · {graph.byId.get(id)!.detail}</em>}
            </span>
            <small>{STATE_LABELS[states[id]]}</small>
          </button>
        ))}
      </div>
    );

  return (
    <aside className="wf-panel" aria-label={`${node.label} details`}>
      <header>
        <div>
          <span className={`wf-pill ${state}`}>{STATE_LABELS[state]}</span>
          <h3>{node.label}</h3>
          <p>{node.detail}</p>
        </div>
        <button type="button" aria-label="Close details" onClick={() => onSelect(null)}>
          <X size={16} />
        </button>
      </header>

      {problem && <p className="wf-problem">{problem}</p>}
      {node.id === PLAN_GATE && <p>Nothing runs until you approve the plan.</p>}
      {node.id === REQUIREMENTS_GATE && <p>After your approval the Orchestrator runs the architect, developer, reviewer and QA by itself. It covers exactly the version you approved: if the requirements change, you are asked again.</p>}

      {snap?.feedback && (
        <p className="wf-feedback">
          <strong>To fix{snap.rounds > 0 && ` (round ${snap.rounds + 1})`}:</strong> {snap.feedback}
        </p>
      )}

      {profile && (
        <div className="wf-io">
          <div>
            <h4>Takes in</h4>
            <ul>{profile.inputs.map((item) => <li key={item}>{item}</li>)}</ul>
          </div>
          <div>
            <h4>Produces</h4>
            <ul>{profile.outputs.map((item) => <li key={item}>{item}</li>)}</ul>
          </div>
        </div>
      )}

      {links("Waits for", before)}
      {links("Next", after)}

      {snap && gated && snap.gate !== "none" && (
        <dl>
          <div>
            <dt>Security gate</dt>
            <dd>{humanize(snap.gate)}</dd>
          </div>
        </dl>
      )}

      {task && live && (
        <dl>
          <div>
            <dt>Risk</dt>
            <dd>{task.risk_level}</dd>
          </div>
          <div>
            <dt>Attempt</dt>
            <dd>
              {task.attempt_count} of {task.max_attempts}
            </dd>
          </div>
          {execution && (
            <div>
              <dt>Started by</dt>
              <dd>{execution.mode === "auto" ? "Orchestrator" : execution.mode === "headless" ? "Automatic" : "You"}</dd>
            </div>
          )}
          {execution && (
            <div>
              <dt>Session</dt>
              <dd>{humanize(execution.status)}</dd>
            </div>
          )}
          {task.started_at && (
            <div>
              <dt>Started</dt>
              <dd>{formatDateTime(task.started_at)}</dd>
            </div>
          )}
          {task.completed_at && (
            <div>
              <dt>Finished</dt>
              <dd>{formatDateTime(task.completed_at)}</dd>
            </div>
          )}
        </dl>
      )}

      {action && (
        <button type="button" className="wf-action" onClick={action.run}>
          {action.label} <ArrowRight size={15} />
        </button>
      )}
    </aside>
  );
}
