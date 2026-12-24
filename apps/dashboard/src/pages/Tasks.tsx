import { useMemo, useState } from "react";

import { Filter, ListTodo } from "lucide-react";

import type { PlanSummaryItem, Task } from "../api";
import {
  EmptyState,
} from "../components/common";
import {
  AGENT_NAMES,
  RISK_LEVELS,
  agentName,
  humanize,
  planTitle,
} from "../lib/ui";
import { TaskCard } from "../components/TaskCard";

const STATUS_FILTERS = [
  { key: "all", label: "All" },
  { key: "awaiting_approval", label: "Awaiting approval" },
  { key: "queued", label: "Queued" },
  { key: "blocked", label: "Blocked" },
  { key: "running", label: "Running" },
  { key: "completed", label: "Completed" },
  { key: "failed", label: "Failed" },
  { key: "cancelled", label: "Cancelled" },
];

type GroupBy = "none" | "agent" | "plan" | "status" | "risk";

export function Tasks({ tasks, plans }: { tasks: Task[]; plans: PlanSummaryItem[] }) {
  const [status, setStatus] = useState("all");
  const [agent, setAgent] = useState("all");
  const [risk, setRisk] = useState("all");
  const [plan, setPlan] = useState("all");
  const [dependencies, setDependencies] = useState("all");
  const [groupBy, setGroupBy] = useState<GroupBy>("plan");
  const [search, setSearch] = useState("");

  const tasksById = useMemo(() => new Map(tasks.map((task) => [task.task_id, task])), [tasks]);
  const plansById = useMemo(() => new Map(plans.map((item) => [item.plan_id, item])), [plans]);

  const counts = useMemo(() => {
    const result: Record<string, number> = { all: tasks.length };
    for (const task of tasks) result[task.status] = (result[task.status] || 0) + 1;
    return result;
  }, [tasks]);

  const filtered = tasks.filter((task) => {
    if (status !== "all" && task.status !== status) return false;
    if (agent !== "all" && task.assigned_agent_id !== agent) return false;
    if (risk !== "all" && task.risk_level !== risk) return false;
    if (plan !== "all" && task.plan_id !== plan) return false;
    if (dependencies === "none" && task.depends_on.length) return false;
    if (dependencies === "has" && !task.depends_on.length) return false;
    if (
      dependencies === "unmet" &&
      !task.depends_on.some((id) => tasksById.get(id)?.status !== "completed")
    )
      return false;
    if (search.trim()) {
      const needle = search.trim().toLowerCase();
      if (!`${task.title} ${task.task_id} ${task.description}`.toLowerCase().includes(needle)) return false;
    }
    return true;
  });

  const groups = useMemo(() => {
    const map = new Map<string, Task[]>();
    for (const task of filtered) {
      const key =
        groupBy === "agent"
          ? agentName(task.assigned_agent_id)
          : groupBy === "plan"
            ? plansById.get(task.plan_id)
              ? planTitle(plansById.get(task.plan_id)!)
              : task.plan_id
            : groupBy === "status"
              ? humanize(task.status)
              : groupBy === "risk"
                ? `${task.risk_level} risk`
                : "All matching tasks";
      map.set(key, [...(map.get(key) || []), task]);
    }
    return [...map.entries()];
  }, [filtered, groupBy, plansById]);

  return (
    <section className="section-block">
      <div className="filter-tabs" role="tablist" aria-label="Filter by status">
        {STATUS_FILTERS.map((item) => (
          <button
            key={item.key}
            type="button"
            role="tab"
            aria-selected={status === item.key}
            className={`filter-tab ${status === item.key ? "active" : ""}`}
            onClick={() => setStatus(item.key)}
          >
            {item.label}
            <span className="nav-count">{counts[item.key] || 0}</span>
          </button>
        ))}
      </div>

      <div className="filter-bar">
        <Filter size={14} />
        <label>
          Agent
          <select value={agent} onChange={(event) => setAgent(event.target.value)}>
            <option value="all">All agents</option>
            {Object.entries(AGENT_NAMES).map(([id, name]) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Risk
          <select value={risk} onChange={(event) => setRisk(event.target.value)}>
            <option value="all">All risks</option>
            {RISK_LEVELS.map((level) => (
              <option key={level} value={level}>
                {level}
              </option>
            ))}
          </select>
        </label>
        <label>
          Plan
          <select value={plan} onChange={(event) => setPlan(event.target.value)}>
            <option value="all">All plans</option>
            {plans
              .filter((item) => item.task_count > 0)
              .map((item) => (
                <option key={item.plan_id} value={item.plan_id}>
                  {planTitle(item)}
                </option>
              ))}
          </select>
        </label>
        <label>
          Dependencies
          <select value={dependencies} onChange={(event) => setDependencies(event.target.value)}>
            <option value="all">Any</option>
            <option value="none">No dependencies</option>
            <option value="has">Has dependencies</option>
            <option value="unmet">Unmet dependencies</option>
          </select>
        </label>
        <label>
          Group by
          <select value={groupBy} onChange={(event) => setGroupBy(event.target.value as GroupBy)}>
            <option value="plan">Plan</option>
            <option value="agent">Agent</option>
            <option value="status">Status</option>
            <option value="risk">Risk</option>
            <option value="none">No grouping</option>
          </select>
        </label>
        <label className="grow">
          Search
          <input type="search" value={search} placeholder="Title, ID or description" onChange={(event) => setSearch(event.target.value)} />
        </label>
      </div>

      {!filtered.length ? (
        <EmptyState icon={ListTodo} title="No tasks match these filters">
          Tasks are loaded from the persistent Beta Leonis task queue.
        </EmptyState>
      ) : (
        groups.map(([title, items]) => (
          <div key={title} className="task-group">
            <h3>
              {title} <span className="count-label">{items.length}</span>
            </h3>
            <div className="task-card-list">
              {items.map((task) => (
                <TaskCard
                  key={task.task_id}
                  task={task}
                  tasksById={tasksById}
                  showPlan={groupBy !== "plan" ? planTitle(plansById.get(task.plan_id) || { objective: task.plan_id }) : undefined}
                />
              ))}
            </div>
          </div>
        ))
      )}
    </section>
  );
}
