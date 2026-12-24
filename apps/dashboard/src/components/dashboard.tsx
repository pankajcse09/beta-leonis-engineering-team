import { Activity, AlertCircle, Bot, ListTodo } from "lucide-react";

import type { ActivityEvent, Agent, PlanSummaryItem, Task } from "../api";
import {
  RiskBadge,
  StatusBadge,
} from "./common";
import {
  AGENT_ICONS,
  DETAIL_KEYS,
  EVENT_TONES,
  agentName,
  eventLabel,
  formatDateTime,
  humanize,
  planTitle,
} from "../lib/ui";

export function MetricCard({
  label,
  value,
  detail,
  icon: Icon,
  tone,
  onClick,
}: {
  label: string;
  value: number;
  detail: string;
  icon: typeof Bot;
  tone: string;
  onClick?: () => void;
}) {
  const content = (
    <>
      <div className="metric-top">
        <span>{label}</span>
        <span className={`metric-icon ${tone}`}>
          <Icon size={19} />
        </span>
      </div>
      <div className="metric-value">{value}</div>
      <div className="metric-detail">{detail}</div>
    </>
  );

  return onClick ? (
    <button type="button" className="metric-card clickable" onClick={onClick}>
      {content}
    </button>
  ) : (
    <div className="metric-card">{content}</div>
  );
}

export function AgentCard({
  agent,
  progress = "overall",
  tasks = [],
  plans = [],
}: {
  agent: Agent;
  /** "overall": all of the agent's tasks; "current": the plan it is working on now. */
  progress?: "overall" | "current";
  tasks?: Task[];
  plans?: PlanSummaryItem[];
}) {
  const Icon = AGENT_ICONS[agent.agent_id] || Bot;
  const permission = agent.execution.permission_mode;

  return (
    <article className="agent-card">
      <div className="agent-heading">
        <div className="agent-identity">
          <span className="agent-icon">
            <Icon size={21} />
          </span>

          <div>
            <h3>{agent.display_name}</h3>
            <span className="muted-text">{agent.role}</span>
          </div>
        </div>

        <StatusBadge status={agent.status} />
      </div>

      <p className="agent-mission">{agent.mission}</p>

      <div className="agent-stats">
        <div>
          <strong>{agent.total_tasks}</strong>
          <span>Total tasks</span>
        </div>

        <div>
          <strong>{agent.task_counts.running}</strong>
          <span>Running</span>
        </div>

        <div>
          <strong>{agent.task_counts.completed}</strong>
          <span>Completed</span>
        </div>

        <div>
          <strong>{agent.task_counts.failed}</strong>
          <span>Failed</span>
        </div>
      </div>

      <div className="agent-footer">
        <span className="muted-text">
          {agent.execution.execution_mode === "manual"
            ? agent.execution.runtime === "interactive_claude_code"
              ? `Interactive Claude Code${permission ? ` · ${permission} mode` : ""}`
              : "Manual execution available"
            : "Execution disabled"}
        </span>

        <span className="execution-indicator">
          {agent.execution.automatic_dispatch_enabled ? "Automatic" : "Manual control"}
        </span>
      </div>

      {progress === "current" ? (
        <CurrentPlanProgress agent={agent} tasks={tasks} plans={plans} />
      ) : (
        <AgentProgress agent={agent} />
      )}
    </article>
  );
}

function ProgressBar({
  label,
  completed,
  running,
  failed,
  total,
  title,
}: {
  label: string;
  completed: number;
  running: number;
  failed: number;
  total: number;
  title: string;
}) {
  const share = (value: number) => (total ? (value / total) * 100 : 0);
  const percent = total ? Math.round(share(completed)) : 0;

  return (
    <>
      <div className="agent-progress-label">
        <span>{label}</span>
        <span>
          {total ? (
            <>
              <strong>{percent}%</strong> · {completed} of {total} completed
            </>
          ) : (
            "No tasks assigned"
          )}
        </span>
      </div>
      <div
        className="agent-progress-track"
        role="progressbar"
        aria-label={title}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        aria-valuetext={`${percent}% — ${completed} of ${total} tasks completed`}
      >
        <span className="done" style={{ width: `${share(completed)}%` }} />
        <span className="running" style={{ width: `${share(running)}%` }} />
        <span className="failed" style={{ width: `${share(failed)}%` }} />
      </div>
      {(running > 0 || failed > 0) && (
        <div className="agent-progress-legend">
          {running > 0 && (
            <span>
              <i className="running" /> {running} running
            </span>
          )}
          {failed > 0 && (
            <span>
              <i className="failed" /> {failed} failed
            </span>
          )}
        </div>
      )}
    </>
  );
}

/** Overall progress across every plan (Factory Overview). */
function AgentProgress({ agent }: { agent: Agent }) {
  const counts = agent.task_counts;
  // Cancelled tasks (e.g. from rejected plans) are not part of the agent's workload.
  const workload = Math.max(0, agent.total_tasks - (counts.cancelled || 0));

  return (
    <div className="agent-progress">
      <ProgressBar
        label="Overall progress"
        completed={counts.completed}
        running={counts.running}
        failed={counts.failed}
        total={workload}
        title={`${agent.display_name} overall progress`}
      />
    </div>
  );
}

const OPEN_STATUSES = new Set(["queued", "blocked", "running", "failed"]);

/**
 * Progress in the plan the agent is working on now (Agent Monitor):
 * the plan of its running task, else the most recently active approved
 * plan where it still has work, else the plan it last completed work in.
 */
function CurrentPlanProgress({
  agent,
  tasks,
  plans,
}: {
  agent: Agent;
  tasks: Task[];
  plans: PlanSummaryItem[];
}) {
  const approved = new Map(
    plans.filter((plan) => plan.status === "approved").map((plan) => [plan.plan_id, plan]),
  );
  const mine = tasks.filter(
    (task) =>
      task.assigned_agent_id === agent.agent_id && task.status !== "cancelled" && approved.has(task.plan_id),
  );
  const latest = (items: Task[]) =>
    [...items].sort((a, b) => (b.started_at || b.updated_at).localeCompare(a.started_at || a.updated_at))[0];

  const running = latest(mine.filter((task) => task.status === "running"));
  const open = latest(mine.filter((task) => OPEN_STATUSES.has(task.status)));
  const done = latest(mine.filter((task) => task.status === "completed"));
  const anchor = running || open || done;

  if (!anchor) {
    const awaiting = tasks.filter(
      (task) => task.assigned_agent_id === agent.agent_id && task.status === "awaiting_approval",
    ).length;
    return (
      <div className="agent-progress">
        <div className="agent-progress-label">
          <span>Current plan</span>
          <span>{awaiting ? `${awaiting} task(s) in plans awaiting approval` : "No work in approved plans"}</span>
        </div>
        <div className="agent-progress-track" aria-hidden="true" />
      </div>
    );
  }

  const plan = approved.get(anchor.plan_id)!;
  const inPlan = mine.filter((task) => task.plan_id === anchor.plan_id);
  const count = (status: string) => inPlan.filter((task) => task.status === status).length;
  const nextUp = [...inPlan]
    .filter((task) => task.status === "queued" || task.status === "blocked" || task.status === "failed")
    .sort((a, b) => a.created_at.localeCompare(b.created_at))[0];

  return (
    <div className="agent-progress">
      <ProgressBar
        label={`Current plan · ${planTitle(plan)}`}
        completed={count("completed")}
        running={count("running")}
        failed={count("failed")}
        total={inPlan.length}
        title={`${agent.display_name} progress in ${planTitle(plan)}`}
      />
      <div className="agent-current-task">
        {running ? (
          <>
            <span className="now-dot" /> Now: <strong>{running.title}</strong>
            <span className="muted-text"> · since {formatDateTime(running.started_at)}</span>
          </>
        ) : nextUp ? (
          <>
            Next: <strong>{nextUp.title}</strong>
            <span className="muted-text"> · {humanize(nextUp.status)}</span>
          </>
        ) : (
          <span className="muted-text">All of this agent&apos;s tasks in this plan are complete.</span>
        )}
      </div>
    </div>
  );
}

export function TaskTable({ tasks }: { tasks: Task[] }) {
  if (!tasks.length) {
    return (
      <div className="empty-state">
        <ListTodo size={28} />
        <h3>No tasks found</h3>
        <p>Tasks created by Beta Leonis will appear here.</p>
      </div>
    );
  }

  return (
    <div className="table-scroll">
      <table className="task-table">
        <thead>
          <tr>
            <th>Task</th>
            <th>Agent</th>
            <th>Risk</th>
            <th>Status</th>
            <th>Attempts</th>
          </tr>
        </thead>

        <tbody>
          {tasks.map((task) => (
            <tr key={task.task_id}>
              <td>
                <strong>{task.title}</strong>
                <span className="table-subtitle">{task.task_id}</span>
              </td>

              <td>{agentName(task.assigned_agent_id)}</td>

              <td>
                <RiskBadge risk={task.risk_level} />
              </td>

              <td>
                <StatusBadge status={task.status} />
              </td>

              <td>
                {task.attempt_count}/{task.max_attempts}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ActivityFeed({
  events,
  error,
  limit = 12,
}: {
  events: ActivityEvent[];
  error: string;
  limit?: number;
}) {
  if (error) {
    return (
      <div className="activity-empty">
        <AlertCircle size={20} />
        <span>Activity feed unavailable: {error}</span>
      </div>
    );
  }

  if (!events.length) {
    return (
      <div className="activity-empty">
        <Activity size={20} />
        <span>No activity yet. Beta Leonis events will appear here.</span>
      </div>
    );
  }

  return (
    <div className="activity-list">
      {events.slice(0, limit).map((event) => {
        const tone =
          EVENT_TONES[event.event_type] ||
          (event.to_status || event.event_type || "event").toLowerCase().replaceAll("_", "-");

        const detailText = DETAIL_KEYS.filter(
          (key) => event.details?.[key] !== undefined && event.details?.[key] !== "",
        )
          .slice(0, 3)
          .map((key) => {
            const value = event.details[key];
            const readable = typeof value === "string" ? value : JSON.stringify(value);
            const clipped = readable.length > 160 ? `${readable.slice(0, 160)}…` : readable;
            return `${humanize(key)}: ${clipped}`;
          })
          .join(" · ");

        return (
          <article className="activity-item" key={event.event_id}>
            <span className={`activity-marker ${tone}`}>
              <Activity size={15} />
            </span>
            <div className="activity-body">
              <div className="activity-title-row">
                <strong>{eventLabel(event.event_type)}</strong>
                <time dateTime={event.created_at} title={new Date(event.created_at).toLocaleString()}>
                  {new Date(event.created_at).toLocaleTimeString()}
                </time>
              </div>
              <div className="activity-description">
                {event.from_status && event.to_status
                  ? `${humanize(event.from_status)} → ${humanize(event.to_status)}`
                  : event.to_status
                    ? `Status: ${humanize(event.to_status)}`
                    : `Recorded by ${event.actor}`}
                {event.task_id ? ` · Task ${event.task_id}` : ` · Plan ${event.plan_id.slice(0, 8)}`}
              </div>
              {detailText && <div className="activity-details">{detailText}</div>}
            </div>
          </article>
        );
      })}
    </div>
  );
}
