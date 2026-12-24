import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { CheckCircle2, ClipboardCheck, Gavel, MessageSquareWarning, ShieldCheck, XCircle } from "lucide-react";

import {
  approvePlan,
  approveRequirements,
  errorMessage,
  getPlanDetails,
  getRequirementsReview,
  rejectPlan,
  requestRequirementChanges,
  type PlanDetails,
  type PlanSummaryItem,
  type RequirementsReview,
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
  RISK_LEVELS,
  agentName,
  formatDateTime,
  planTitle,
  useToast,
} from "../lib/ui";
import { TaskCard } from "../components/TaskCard";

type Decision = "approve" | "reject";

const REQ_PREFIX = "req:";

export function ApprovalCenter({
  plans,
  selectedPlanId,
  onSelect,
  onDecided,
  refreshKey,
  businessPending = 0,
  onOpenBusinessPlanning,
  onOpenRequirementsReview,
}: {
  plans: PlanSummaryItem[];
  selectedPlanId: string | null;
  onSelect: (planId: string | null) => void;
  onDecided: () => void;
  refreshKey: number;
  businessPending?: number;
  onOpenBusinessPlanning?: () => void;
  onOpenRequirementsReview?: () => void;
}) {
  const pending = plans.filter((plan) => plan.status === "awaiting_approval");
  // Business-workflow plans are approved in Business Planning / Requirements Review.
  const requirements = plans.filter(
    (plan) => plan.requirements_state === "pending_review" && plan.workflow_mode !== "business_gated",
  );
  const businessRequirements = plans.filter(
    (plan) => plan.requirements_state === "pending_review" && plan.workflow_mode === "business_gated",
  ).length;
  const decided = plans
    .filter((plan) => plan.status === "approved" || plan.status === "rejected")
    .slice(0, 8);

  // Requirements reviews are selected as "req:<plan_id>".
  const selectedReq = selectedPlanId?.startsWith(REQ_PREFIX) ? selectedPlanId.slice(REQ_PREFIX.length) : null;
  const reqActive =
    selectedReq && plans.some((p) => p.plan_id === selectedReq && p.workflow_mode === "gated_auto")
      ? selectedReq
      : null;
  const activeId = reqActive
    ? null
    : selectedPlanId && plans.some((p) => p.plan_id === selectedPlanId)
      ? selectedPlanId
      : pending[0]?.plan_id || null;
  const showRequirements = reqActive || (!activeId && requirements[0]?.plan_id) || null;

  return (
    <div className="approval-layout">
      <aside className="approval-list" aria-label="Plans awaiting approval">
        {(businessPending > 0 || businessRequirements > 0) && (
          <div className="business-approvals-note">
            <h2>Business workflow</h2>
            {businessPending > 0 && (
              <button type="button" className="text-button" onClick={onOpenBusinessPlanning}>
                {businessPending} business plan(s) awaiting approval →
              </button>
            )}
            {businessRequirements > 0 && (
              <button type="button" className="text-button" onClick={onOpenRequirementsReview}>
                {businessRequirements} requirements specification(s) awaiting approval →
              </button>
            )}
          </div>
        )}
        {requirements.length > 0 && (
          <>
            <h2>Requirements awaiting approval</h2>
            {requirements.map((plan) => (
              <button
                key={`req-${plan.plan_id}`}
                type="button"
                className={`approval-item requirements ${plan.plan_id === showRequirements ? "active" : ""}`}
                onClick={() => onSelect(REQ_PREFIX + plan.plan_id)}
              >
                <strong>{planTitle(plan)}</strong>
                <span className="table-subtitle">Product Manager results ready for review</span>
              </button>
            ))}
            <h2 className="spaced">Plans awaiting approval</h2>
          </>
        )}
        {!requirements.length && <h2>Awaiting approval</h2>}
        {!pending.length && <p className="muted-text">No plans are waiting for a decision.</p>}
        {pending.map((plan) => (
          <button
            key={plan.plan_id}
            type="button"
            className={`approval-item ${plan.plan_id === activeId ? "active" : ""}`}
            onClick={() => onSelect(plan.plan_id)}
          >
            <strong>{planTitle(plan)}</strong>
            <span className="table-subtitle">
              {plan.task_count} tasks · {formatDateTime(plan.created_at)}
            </span>
          </button>
        ))}

        {decided.length > 0 && (
          <>
            <h2 className="spaced">Recent decisions</h2>
            {decided.map((plan) => (
              <button
                key={plan.plan_id}
                type="button"
                className={`approval-item ${plan.plan_id === activeId ? "active" : ""}`}
                onClick={() => onSelect(plan.plan_id)}
              >
                <strong>{planTitle(plan)}</strong>
                <StatusBadge status={plan.status} />
              </button>
            ))}
          </>
        )}
      </aside>

      <div className="approval-main">
        {showRequirements ? (
          <RequirementsDetail
            key={`req-${showRequirements}`}
            planId={showRequirements}
            onDecided={onDecided}
            refreshKey={refreshKey}
          />
        ) : activeId ? (
          <ApprovalDetail
            key={activeId}
            planId={activeId}
            onDecided={onDecided}
            refreshKey={refreshKey}
          />
        ) : (
          <EmptyState icon={Gavel} title="Nothing to review">
            Imported plans appear here until you approve or reject them.
          </EmptyState>
        )}
      </div>
    </div>
  );
}

function ApprovalDetail({
  planId,
  onDecided,
  refreshKey,
}: {
  planId: string;
  onDecided: () => void;
  refreshKey: number;
}) {
  const notify = useToast();
  const [details, setDetails] = useState<PlanDetails | null>(null);
  const [error, setError] = useState("");
  const [dialog, setDialog] = useState<Decision | null>(null);
  const [comment, setComment] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [dialogError, setDialogError] = useState("");
  const inFlight = useRef(false);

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

  const closeDialog = useCallback(() => {
    if (!inFlight.current) {
      setDialog(null);
      setDialogError("");
    }
  }, []);

  if (!details) {
    return error ? <InlineError message={error} /> : <LoadingBlock label="Loading plan…" />;
  }

  const { plan, summary, workflow } = details;
  const awaiting = plan.status === "awaiting_approval" && Boolean(workflow?.pending_approval);

  const decide = async () => {
    if (!dialog || inFlight.current) return;

    if (dialog === "reject" && comment.trim().length < 3) {
      setDialogError("A rejection reason is required.");
      return;
    }

    inFlight.current = true;
    setSubmitting(true);
    setDialogError("");

    try {
      const result =
        dialog === "approve"
          ? await approvePlan(planId, comment.trim())
          : await rejectPlan(planId, comment.trim());

      notify(
        "success",
        result.status === "approved"
          ? "Plan approved. Tasks are queued — nothing runs until you dispatch it."
          : "Plan rejected. All tasks were cancelled.",
      );
      setDialog(null);
      setComment("");
      await load();
      onDecided();
    } catch (err) {
      setDialogError(errorMessage(err, "The decision could not be recorded."));
      await load();
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  };

  return (
    <>
      <section className="section-block">
        <div className="section-heading">
          <div>
            <h2>{planTitle(plan)}</h2>
            <p className="mono-small">{plan.plan_id}</p>
          </div>
          <StatusBadge status={plan.status} />
        </div>

        <div className="panel objective-panel">
          <h3>Objective</h3>
          <p>{plan.objective}</p>
        </div>
      </section>

      <section className="metric-grid five">
        <div className="metric-card">
          <div className="metric-top">Total tasks</div>
          <div className="metric-value">{summary.total}</div>
          <div className="metric-detail">{summary.pending_approval} pending approval</div>
        </div>
        {RISK_LEVELS.map((level) => (
          <div className="metric-card" key={level}>
            <div className="metric-top">
              <span className={`risk risk-${level}`}>{level} risk</span>
            </div>
            <div className="metric-value">{summary.risk_counts[level] || 0}</div>
            <div className="metric-detail">tasks</div>
          </div>
        ))}
      </section>

      <section className="section-block">
        <div className="panel">
          <h3>Tasks per agent</h3>
          <div className="agent-count-grid">
            {Object.entries(summary.agent_counts).map(([agent, count]) => (
              <div key={agent} className="agent-count">
                <AgentChip agentId={agent} />
                <strong>{count}</strong>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="section-block">
        <div className="decision-bar">
          <div>
            <ShieldCheck size={18} />
            {awaiting ? (
              <span>
                The LangGraph approval gate is waiting for your decision. Approving queues tasks; it does
                <strong> not</strong> start any execution.
              </span>
            ) : (
              <span>
                Decision recorded: <StatusBadge status={plan.status} />
                {plan.decision_comment ? ` — “${plan.decision_comment}”` : ""}
              </span>
            )}
          </div>
          <div className="button-row">
            <button
              type="button"
              className="danger-button"
              disabled={!awaiting || submitting}
              onClick={() => {
                setComment("");
                setDialog("reject");
              }}
            >
              <XCircle size={15} /> Reject Plan
            </button>
            <button
              type="button"
              className="success-button"
              disabled={!awaiting || submitting}
              onClick={() => {
                setComment("");
                setDialog("approve");
              }}
            >
              <CheckCircle2 size={15} /> Approve Plan
            </button>
          </div>
        </div>
      </section>

      <section className="section-block">
        <div className="section-heading">
          <div>
            <h2>Tasks to review</h2>
            <p>Expand each task to inspect description, dependencies and risk.</p>
          </div>
        </div>
        <div className="task-card-list">
          {details.tasks.map((task) => (
            <TaskCard key={task.task_id} task={task} tasksById={tasksById} />
          ))}
        </div>
      </section>

      {dialog && (
        <Dialog
          title={dialog === "approve" ? "Approve this plan?" : "Reject this plan?"}
          tone={dialog === "approve" ? "success" : "danger"}
          onClose={closeDialog}
          footer={
            <>
              <button type="button" className="secondary-button" onClick={closeDialog} disabled={submitting}>
                Cancel
              </button>
              <button
                type="button"
                className={dialog === "approve" ? "success-button" : "danger-button"}
                onClick={() => void decide()}
                disabled={submitting}
              >
                {submitting ? "Submitting…" : dialog === "approve" ? "Confirm approval" : "Confirm rejection"}
              </button>
            </>
          }
        >
          <p>
            <strong>{planTitle(plan)}</strong> — {summary.total} tasks across{" "}
            {Object.keys(summary.agent_counts).map(agentName).join(", ")}.
          </p>
          {dialog === "approve" && plan.workflow_mode === "gated_auto" ? (
            <p className="muted-text">
              Approval does not start execution. You run the Product Manager tasks, then approve the requirements;
              after that the Architect, Developer, Code Reviewer and QA tasks run automatically one at a time.
              DevOps tasks stay manual.
            </p>
          ) : dialog === "approve" ? (
            <p className="muted-text">
              {summary.risk_counts.high || 0} high and {summary.risk_counts.critical || 0} critical risk tasks will
              still require explicit acknowledgement before execution. Approval does not start execution.
            </p>
          ) : (
            <p className="muted-text">All tasks will be cancelled. This decision cannot be undone.</p>
          )}
          <label className="form-field full">
            <span>
              {dialog === "approve" ? "Approval comment (optional)" : "Rejection reason"}
              {dialog === "reject" && <em>required</em>}
            </span>
            <textarea
              rows={3}
              maxLength={1000}
              value={comment}
              onChange={(event) => setComment(event.target.value)}
            />
          </label>
          <InlineError message={dialogError} />
        </Dialog>
      )}
    </>
  );
}

type RequirementsDecision = "approve" | "changes";

function RequirementsDetail({
  planId,
  onDecided,
  refreshKey,
}: {
  planId: string;
  onDecided: () => void;
  refreshKey: number;
}) {
  const notify = useToast();
  const [review, setReview] = useState<RequirementsReview | null>(null);
  const [error, setError] = useState("");
  const [dialog, setDialog] = useState<RequirementsDecision | null>(null);
  const [text, setText] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [dialogError, setDialogError] = useState("");
  const inFlight = useRef(false);

  const load = useCallback(async () => {
    try {
      setReview(await getRequirementsReview(planId));
      setError("");
    } catch (err) {
      setError(errorMessage(err, "Unable to load the requirements review."));
    }
  }, [planId]);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  const closeDialog = useCallback(() => {
    if (!inFlight.current) {
      setDialog(null);
      setDialogError("");
    }
  }, []);

  if (!review) {
    return error ? <InlineError message={error} /> : <LoadingBlock label="Loading requirements…" />;
  }

  const { plan } = review;
  const pending = review.requirements_state === "pending_review";

  const decide = async () => {
    if (!dialog || inFlight.current) return;

    if (dialog === "changes" && text.trim().length < 5) {
      setDialogError("Describe the changes you need (at least 5 characters).");
      return;
    }

    inFlight.current = true;
    setSubmitting(true);
    setDialogError("");

    try {
      if (dialog === "approve") {
        await approveRequirements(planId, text.trim());
        notify("success", "Requirements approved. The automatic chain starts with the next ready task.");
      } else {
        await requestRequirementChanges(planId, text.trim());
        notify("info", "Changes requested. The Product Manager tasks are back in the Execution Queue.");
      }
      setDialog(null);
      setText("");
      await load();
      onDecided();
    } catch (err) {
      setDialogError(errorMessage(err, "The decision could not be recorded."));
      await load();
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  };

  return (
    <>
      <section className="section-block">
        <div className="section-heading">
          <div>
            <h2>
              <ClipboardCheck size={18} className="inline-icon" /> Requirements review — {planTitle(plan)}
            </h2>
            <p className="mono-small">{plan.plan_id}</p>
          </div>
          <StatusBadge status={review.requirements_state} />
        </div>

        <div className="panel objective-panel">
          <h3>What happens next</h3>
          <p>
            {review.held_tasks} task{review.held_tasks === 1 ? " is" : "s are"} held until you decide. If you
            approve, Beta Leonis runs the{" "}
            {review.automatic_agents.map(agentName).join(", ")} tasks automatically, one at a time, and completes
            each one when Claude Code reports <code>BETA-LEONIS-STATUS: COMPLETE</code>. You still answer Claude Code&apos;s
            permission prompts in the terminal. DevOps tasks stay manual. If you request changes, the Product
            Manager tasks are reopened with your feedback.
          </p>
        </div>
      </section>

      <section className="section-block">
        <div className="section-heading">
          <div>
            <h2>Product Manager results</h2>
            <p>Review each result before approving.</p>
          </div>
        </div>
        <div className="requirements-results">
          {review.requirements_tasks.map(({ task, latest_execution, result_preview }) => (
            <article key={task.task_id} className="panel requirements-result">
              <div className="section-heading">
                <div>
                  <h3>{task.title}</h3>
                  <p className="mono-small">{task.task_id}</p>
                </div>
                <StatusBadge status={task.status} />
              </div>
              {latest_execution?.result_summary && (
                <>
                  <h4>Submitted summary</h4>
                  <p className="pre-wrap">{latest_execution.result_summary}</p>
                </>
              )}
              {result_preview?.exists ? (
                <details>
                  <summary>RESULT.md{result_preview.truncated ? " (truncated)" : ""}</summary>
                  <pre className="result-preview">{result_preview.content}</pre>
                </details>
              ) : (
                <p className="muted-text">No RESULT.md found for the latest attempt.</p>
              )}
              {latest_execution && (
                <p className="mono-small">Workspace: {latest_execution.workspace}</p>
              )}
            </article>
          ))}
        </div>
      </section>

      <section className="section-block">
        <div className="decision-bar">
          <div>
            <ShieldCheck size={18} />
            {pending ? (
              <span>The requirements gate is waiting for your decision.</span>
            ) : (
              <span>
                Requirements: <StatusBadge status={review.requirements_state} />
                {plan.requirements_comment ? ` — “${plan.requirements_comment}”` : ""}
              </span>
            )}
          </div>
          <div className="button-row">
            <button
              type="button"
              className="danger-button"
              disabled={!pending || submitting}
              onClick={() => {
                setText("");
                setDialog("changes");
              }}
            >
              <MessageSquareWarning size={15} /> Request changes
            </button>
            <button
              type="button"
              className="success-button"
              disabled={!pending || submitting}
              onClick={() => {
                setText("");
                setDialog("approve");
              }}
            >
              <CheckCircle2 size={15} /> Approve requirements
            </button>
          </div>
        </div>
      </section>

      {dialog && (
        <Dialog
          title={dialog === "approve" ? "Approve the requirements?" : "Request changes to the requirements?"}
          tone={dialog === "approve" ? "success" : "danger"}
          onClose={closeDialog}
          footer={
            <>
              <button type="button" className="secondary-button" onClick={closeDialog} disabled={submitting}>
                Cancel
              </button>
              <button
                type="button"
                className={dialog === "approve" ? "success-button" : "danger-button"}
                onClick={() => void decide()}
                disabled={submitting}
              >
                {submitting ? "Submitting…" : dialog === "approve" ? "Approve and start chain" : "Request changes"}
              </button>
            </>
          }
        >
          {dialog === "approve" ? (
            <p className="muted-text">
              The {review.automatic_agents.map(agentName).join(" → ")} tasks will start automatically, one at a
              time, and be completed when Claude Code reports <code>BETA-LEONIS-STATUS: COMPLETE</code>. High-risk tasks in
              this chain are acknowledged by this approval. Anything else pauses the chain for you. DevOps stays
              manual.
            </p>
          ) : (
            <p className="muted-text">
              The Product Manager tasks are reopened and your feedback is added to their instructions. Dependent
              tasks are held again.
            </p>
          )}
          <label className="form-field full">
            <span>
              {dialog === "approve" ? "Approval comment (optional)" : "Changes needed"}
              {dialog === "changes" && <em>required</em>}
            </span>
            <textarea rows={3} maxLength={2000} value={text} onChange={(event) => setText(event.target.value)} />
          </label>
          <InlineError message={dialogError} />
        </Dialog>
      )}
    </>
  );
}
