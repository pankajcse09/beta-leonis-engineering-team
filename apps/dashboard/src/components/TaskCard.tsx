import { useState, type ReactNode } from "react";

import { ChevronDown, ChevronRight, GitBranch, Lock } from "lucide-react";

import type { Task } from "../api";
import {
  AgentChip,
  RiskBadge,
  StatusBadge,
} from "./common";
import { blockedExplanation, formatDateTime } from "../lib/ui";

export function TaskCard({
  task,
  tasksById,
  actions,
  defaultOpen = false,
  showPlan,
}: {
  task: Task;
  tasksById: Map<string, Task>;
  actions?: ReactNode;
  defaultOpen?: boolean;
  showPlan?: string;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const explanation = blockedExplanation(task, tasksById);
  const dependents = [...tasksById.values()].filter((other) => other.depends_on.includes(task.task_id));

  return (
    <article className={`task-card ${open ? "open" : ""}`}>
      <button
        type="button"
        className="task-card-header"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        {open ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
        <div className="task-card-title">
          <strong>{task.title}</strong>
          <span className="table-subtitle">
            {task.task_id}
            {showPlan ? ` · ${showPlan}` : ""}
          </span>
        </div>
        <div className="task-card-badges">
          <AgentChip agentId={task.assigned_agent_id} />
          <RiskBadge risk={task.risk_level} />
          <StatusBadge status={task.status} />
        </div>
      </button>

      {open && (
        <div className="task-card-body">
          <p className="task-description">{task.description}</p>

          {explanation && (
            <div className="blocked-note">
              <Lock size={13} />
              {explanation}
            </div>
          )}

          {task.last_error && (
            <div className="inline-error compact">
              <strong>Last error:</strong> {task.last_error}
            </div>
          )}

          <dl className="task-facts">
            <div>
              <dt>Dependencies</dt>
              <dd>
                {task.depends_on.length === 0
                  ? "None"
                  : task.depends_on.map((id) => {
                      const dep = tasksById.get(id);
                      return (
                        <span key={id} className="dependency-pill">
                          <GitBranch size={11} />
                          {dep ? dep.title : id}
                          <StatusBadge status={dep ? dep.status : "missing"} />
                        </span>
                      );
                    })}
              </dd>
            </div>
            <div>
              <dt>Unlocks</dt>
              <dd>{dependents.length ? dependents.map((d) => d.title).join(", ") : "None"}</dd>
            </div>
            <div>
              <dt>Approval</dt>
              <dd>{task.requires_approval ? "Human approval required" : "Not required"}</dd>
            </div>
            <div>
              <dt>Attempts</dt>
              <dd>
                {task.attempt_count}/{task.max_attempts}
              </dd>
            </div>
            <div>
              <dt>Started</dt>
              <dd>{formatDateTime(task.started_at)}</dd>
            </div>
            <div>
              <dt>Completed</dt>
              <dd>{formatDateTime(task.completed_at)}</dd>
            </div>
          </dl>

          {actions && <div className="task-card-actions">{actions}</div>}
        </div>
      )}
    </article>
  );
}
