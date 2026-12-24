import { useCallback, useEffect, useMemo, useState } from "react";

import { ArrowLeftIcon, FolderKanban, Gavel, Sparkles, Trash2 } from "lucide-react";

import {
  deletePlan,
  errorMessage,
  getPlanDetails,
  type PlanDetails,
  type PlanSummaryItem,
} from "../api";
import {
  AgentChip,
  Dialog,
  EmptyState,
  InlineError,
  LoadingBlock,
  StatusBadge,
} from "../components/common";
import {
  approvalLabel,
  RISK_LEVELS,
  formatDateTime,
  humanize,
  planTitle,
  useToast,
} from "../lib/ui";
import { CHAIN_LABELS, CHAIN_TONES } from "../lib/ui";
import { TaskCard } from "../components/TaskCard";

export function Plans({
  plans,
  selectedPlanId,
  onSelect,
  onResumePlanning,
  onOpenApproval,
  onDeleted,
  refreshKey,
}: {
  plans: PlanSummaryItem[];
  selectedPlanId: string | null;
  onSelect: (planId: string | null) => void;
  onResumePlanning: (planId: string) => void;
  onOpenApproval: (planId: string) => void;
  onDeleted: (planId: string) => void;
  refreshKey: number;
}) {
  const [toDelete, setToDelete] = useState<{ plan_id: string; title: string } | null>(null);
  const deleteDialog = toDelete && (
    <DeletePlanDialog
      plan={toDelete}
      onClose={() => setToDelete(null)}
      onDeleted={() => {
        setToDelete(null);
        onDeleted(toDelete.plan_id);
      }}
    />
  );

  if (selectedPlanId) {
    return (
      <>
        <PlanDetailView
          planId={selectedPlanId}
          onBack={() => onSelect(null)}
          onResumePlanning={onResumePlanning}
          onOpenApproval={onOpenApproval}
          onDelete={(plan) => setToDelete(plan)}
          refreshKey={refreshKey}
        />
        {deleteDialog}
      </>
    );
  }

  return (
    <section className="section-block">
      <div className="section-heading">
        <div>
          <h2>Plan history</h2>
          <p>All plans persisted in the Beta Leonis task queue (SQLite), newest first.</p>
        </div>
        <span className="count-label">{plans.length} plans</span>
      </div>

      {!plans.length ? (
        <EmptyState icon={FolderKanban} title="No plans yet">
          Create one in the Plan Builder.
        </EmptyState>
      ) : (
        <div className="table-scroll">
          <table className="task-table plan-table">
            <thead>
              <tr>
                <th>Plan</th>
                <th>Created</th>
                <th>Tasks</th>
                <th>Agents</th>
                <th>Plan status</th>
                <th>Approval</th>
                <th>Execution</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {plans.map((plan) => (
                <tr
                  key={plan.plan_id}
                  className="clickable-row"
                  tabIndex={0}
                  onClick={() => onSelect(plan.plan_id)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      onSelect(plan.plan_id);
                    }
                  }}
                >
                  <td>
                    <strong>{planTitle(plan)}</strong>
                    <span className="table-subtitle">{plan.plan_id}</span>
                  </td>
                  <td>{formatDateTime(plan.created_at)}</td>
                  <td>{plan.task_count}</td>
                  <td>
                    <div className="chip-wrap">
                      {plan.assigned_agents.map((agent) => (
                        <AgentChip key={agent} agentId={agent} />
                      ))}
                      {!plan.assigned_agents.length && "—"}
                    </div>
                  </td>
                  <td>
                    <StatusBadge status={plan.status === "draft" ? plan.planning_status || "draft" : plan.status} />
                  </td>
                  <td>
                    <StatusBadge status={approvalLabel(plan)} />
                  </td>
                  <td>
                    <StatusBadge status={plan.execution_status} />
                  </td>
                  <td className="row-actions">
                    <button
                      type="button"
                      className="icon-button danger-icon"
                      title="Delete plan"
                      aria-label={`Delete plan ${planTitle(plan)}`}
                      onClick={(event) => {
                        event.stopPropagation();
                        setToDelete({ plan_id: plan.plan_id, title: planTitle(plan) });
                      }}
                      onKeyDown={(event) => event.stopPropagation()}
                    >
                      <Trash2 size={15} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {deleteDialog}
    </section>
  );
}

function PlanDetailView({
  planId,
  onBack,
  onResumePlanning,
  onOpenApproval,
  onDelete,
  refreshKey,
}: {
  planId: string;
  onBack: () => void;
  onResumePlanning: (planId: string) => void;
  onOpenApproval: (planId: string) => void;
  onDelete: (plan: { plan_id: string; title: string }) => void;
  refreshKey: number;
}) {
  const [details, setDetails] = useState<PlanDetails | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setDetails(await getPlanDetails(planId));
      setError("");
    } catch (err) {
      setError(errorMessage(err, "Unable to load plan."));
    }
  }, [planId]);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  const tasksById = useMemo(
    () => new Map((details?.tasks || []).map((task) => [task.task_id, task])),
    [details],
  );

  if (error && !details) {
    return (
      <section className="section-block">
        <button type="button" className="text-button" onClick={onBack}>
          <ArrowLeftIcon size={14} /> All plans
        </button>
        <InlineError message={error} />
      </section>
    );
  }

  if (!details) return <LoadingBlock label="Loading plan…" />;

  const { plan, summary, workflow, planning_session: planning } = details;
  const completed = summary.status_counts.completed || 0;
  const progress = summary.total ? Math.round((completed / summary.total) * 100) : 0;

  return (
    <>
      <section className="section-block">
        <button type="button" className="text-button" onClick={onBack}>
          <ArrowLeftIcon size={14} /> All plans
        </button>

        <div className="section-heading spaced">
          <div>
            <h2>{planTitle(plan)}</h2>
            <p className="mono-small">{plan.plan_id}</p>
          </div>
          <div className="button-row">
            {plan.status === "draft" && (
              <button type="button" className="primary-button" onClick={() => onResumePlanning(plan.plan_id)}>
                <Sparkles size={15} /> Continue in Plan Builder
              </button>
            )}
            {plan.status === "awaiting_approval" && (
              <button type="button" className="primary-button" onClick={() => onOpenApproval(plan.plan_id)}>
                <Gavel size={15} /> Open in Approval Center
              </button>
            )}
            <button
              type="button"
              className="danger-button"
              onClick={() => onDelete({ plan_id: plan.plan_id, title: planTitle(plan) })}
            >
              <Trash2 size={15} /> Delete plan
            </button>
          </div>
        </div>

        <InlineError message={error} />

        <div className="panel objective-panel">
          <h3>Objective</h3>
          <p>{plan.objective}</p>
          {planning && Object.keys(planning.project_details).length > 0 && (
            <dl className="kv two">
              {Object.entries(planning.project_details).map(([key, value]) => (
                <div key={key}>
                  <dt>{humanize(key)}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
          )}
        </div>
      </section>

      <section className="metric-grid">
        <div className="metric-card">
          <div className="metric-top">Plan status</div>
          <div className="metric-badge">
            <StatusBadge status={plan.status} />
          </div>
          <div className="metric-detail">Created {formatDateTime(plan.created_at)}</div>
        </div>
        <div className="metric-card">
          <div className="metric-top">Approval</div>
          <div className="metric-badge">
            <StatusBadge status={approvalLabel(plan)} />
          </div>
          <div className="metric-detail">
            {workflow
              ? workflow.pending_approval
                ? "LangGraph approval gate is waiting"
                : `Workflow: ${humanize(workflow.status)}`
              : "No workflow yet"}
          </div>
        </div>
        <div className="metric-card">
          <div className="metric-top">Execution</div>
          <div className="metric-badge">
            <StatusBadge status={plan.execution_status} />
          </div>
          <div className="progress" aria-label={`${progress}% of tasks completed`}>
            <span style={{ width: `${progress}%` }} />
          </div>
          <div className="metric-detail">
            {completed}/{summary.total} tasks completed
          </div>
        </div>
        <div className="metric-card">
          <div className="metric-top">Risk profile</div>
          <div className="risk-summary">
            {RISK_LEVELS.map((level) => (
              <span key={level} className={`risk risk-${level}`}>
                {level} {summary.risk_counts[level] || 0}
              </span>
            ))}
          </div>
          <div className="metric-detail">{summary.pending_approval} tasks pending approval</div>
        </div>
      </section>

      <section className="section-block">
        <div className="panel workflow-info">
          <h3>Workflow</h3>
          {plan.workflow_mode === "gated_auto" || plan.workflow_mode === "business_gated" ? (
            <>
              {plan.workflow_mode === "business_gated" ? (
                <p>
                  Business plan approval → Product Manager writes the requirements → <strong>requirements approval</strong>{" "}
                  in the Requirements Review Center → Architect, Developer, Code Reviewer and QA run automatically →
                  DevOps (manual).
                </p>
              ) : (
                <p>
                  Plan approval → Product Manager (manual) → <strong>requirements approval</strong> → Architect,
                  Developer, Code Reviewer and QA run automatically → DevOps (manual).
                </p>
              )}
              <div className="workflow-info-row">
                <span>
                  Requirements: <StatusBadge status={plan.requirements_state || "in_progress"} />
                </span>
                {plan.chain && (
                  <span>
                    Automatic chain: <StatusBadge
                      status={CHAIN_TONES[plan.chain.chain_state] || plan.chain.chain_state}
                      label={CHAIN_LABELS[plan.chain.chain_state] || plan.chain.chain_state}
                    />{" "}
                    {plan.chain.auto_completed}/{plan.chain.auto_total} done
                  </span>
                )}
              </div>
              {plan.auto_paused_reason && <p className="workflow-reason">Paused: {plan.auto_paused_reason}</p>}
              {plan.requirements_comment && (
                <p className="muted-text">Requirements decision comment: “{plan.requirements_comment}”</p>
              )}
            </>
          ) : (
            <p className="muted-text">
              Manual: every task is prepared, started and submitted by you in the Execution Queue.
            </p>
          )}
        </div>
      </section>

      {plan.decision_comment && (
        <section className="section-block">
          <div className="panel">
            <h3>Decision comment</h3>
            <p>{plan.decision_comment}</p>
          </div>
        </section>
      )}

      <section className="section-block">
        <div className="section-heading">
          <div>
            <h2>Tasks</h2>
            <p>Expand a task for its description, dependencies and execution progress.</p>
          </div>
          <span className="count-label">{details.tasks.length} tasks</span>
        </div>

        {details.tasks.length ? (
          <div className="task-card-list">
            {details.tasks.map((task) => (
              <TaskCard key={task.task_id} task={task} tasksById={tasksById} />
            ))}
          </div>
        ) : (
          <EmptyState icon={FolderKanban} title="No tasks imported yet">
            {plan.status === "draft" ? "Generate and import plan.json in the Plan Builder." : "This plan has no tasks."}
          </EmptyState>
        )}
      </section>

      {details.executions.length > 0 && (
        <section className="section-block">
          <div className="section-heading">
            <div>
              <h2>Execution history</h2>
              <p>Every interactive Claude Code attempt for this plan.</p>
            </div>
          </div>
          <div className="table-scroll">
            <table className="task-table">
              <thead>
                <tr>
                  <th>Task</th>
                  <th>Attempt</th>
                  <th>Status</th>
                  <th>Started</th>
                  <th>Finished</th>
                  <th>Outcome</th>
                </tr>
              </thead>
              <tbody>
                {details.executions.map((execution) => (
                  <tr key={execution.execution_id}>
                    <td>
                      <strong>{tasksById.get(execution.task_id)?.title || execution.task_id}</strong>
                      <span className="table-subtitle">{execution.execution_id}</span>
                    </td>
                    <td>{execution.attempt}</td>
                    <td>
                      <StatusBadge status={execution.status} />
                    </td>
                    <td>{formatDateTime(execution.started_at)}</td>
                    <td>{formatDateTime(execution.finished_at)}</td>
                    <td className="clip-cell">{execution.result_summary || execution.error || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </>
  );
}

function DeletePlanDialog({
  plan,
  onClose,
  onDeleted,
}: {
  plan: { plan_id: string; title: string };
  onClose: () => void;
  onDeleted: () => void;
}) {
  const notify = useToast();
  const [confirmText, setConfirmText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const confirmed = confirmText.trim().toUpperCase() === "DELETE";

  const submit = async () => {
    if (!confirmed || busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await deletePlan(plan.plan_id);
      notify(
        "success",
        `Plan deleted (${result.deleted.tasks} tasks, ${result.deleted.task_executions} executions removed). Workspace files were kept.`,
      );
      onDeleted();
    } catch (err) {
      setError(errorMessage(err, "Unable to delete the plan."));
      setBusy(false);
    }
  };

  return (
    <Dialog
      title="Delete this plan?"
      tone="danger"
      onClose={busy ? () => undefined : onClose}
      footer={
        <>
          <button type="button" className="secondary-button" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button type="button" className="danger-button" onClick={() => void submit()} disabled={!confirmed || busy}>
            <Trash2 size={15} /> {busy ? "Deleting…" : "Delete permanently"}
          </button>
        </>
      }
    >
      <p>
        <strong>{plan.title}</strong>
        <span className="mono-small block">{plan.plan_id}</span>
      </p>
      <p>
        This permanently removes the plan from Beta Leonis, with its tasks, execution history, approvals and activity
        events. It cannot be undone.
      </p>
      <p className="muted-text">
        Files Claude Code created in the plan&apos;s workspace folders are <strong>not</strong> deleted. A plan with a
        running task or an open Claude Code session cannot be deleted; stop and resolve it first.
      </p>
      <label className="form-field full">
        <span>
          Type <strong>DELETE</strong> to confirm
        </span>
        <input
          value={confirmText}
          onChange={(event) => setConfirmText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") void submit();
          }}
          autoComplete="off"
          spellCheck={false}
        />
      </label>
      <InlineError message={error} />
    </Dialog>
  );
}
