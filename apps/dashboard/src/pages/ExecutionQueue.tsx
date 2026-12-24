import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  Pause,
  Play,
  Workflow,
  Zap,
  Hammer,
  Lock,
  PlayCircle,
  RotateCcw,
  Rocket,
  Send,
  XCircle,
} from "lucide-react";

import {
  errorMessage,
  failExecution,
  cancelExecution,
  getExecutionDetails,
  getExecutionQueue,
  pauseAutoChain,
  prepareExecution,
  resumeAutoChain,
  retryTask,
  startExecution,
  submitExecution,
  type ExecutionDetails,
  type ExecutionQueue as Queue,
  type QueueItem,
  type WorkflowStatus,
} from "../api";
import {
  AgentChip,
  CopyField,
  Dialog,
  EmptyState,
  InlineError,
  LoadingBlock,
  RiskBadge,
  StatusBadge,
} from "../components/common";
import {
  CHAIN_LABELS,
  CHAIN_TONES,
  formatDateTime,
  planTitle,
  useToast,
} from "../lib/ui";
import { TerminalPanel } from "../components/TerminalPanel";

const GROUPS: Array<{ key: string; title: string; match: (item: QueueItem) => boolean }> = [
  { key: "progress", title: "In progress", match: (item) => item.task.status === "running" },
  { key: "ready", title: "Ready to dispatch", match: (item) => item.eligibility.eligible },
  { key: "failed", title: "Failed", match: (item) => item.task.status === "failed" },
  {
    key: "blocked",
    title: "Blocked",
    match: (item) => item.task.status === "blocked" || (item.task.status === "queued" && !item.eligibility.eligible),
  },
  { key: "done", title: "Completed", match: (item) => item.task.status === "completed" },
];

type ActionDialog = "submit" | "fail" | "cancel" | null;

export function ExecutionQueue({ onDataChanged }: { onDataChanged: () => void }) {
  const [queue, setQueue] = useState<Queue | null>(null);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setQueue(await getExecutionQueue());
      setError("");
    } catch (err) {
      setError(errorMessage(err, "Unable to load the execution queue."));
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(timer);
  }, [load]);

  if (!queue) return error ? <InlineError message={error} /> : <LoadingBlock label="Loading execution queue…" />;

  const activeTask = queue.active_sessions[0]?.ref_id;
  const selectedExists = selected && queue.items.some((item) => item.task.task_id === selected);
  const current =
    (selectedExists ? selected : null) ||
    activeTask ||
    queue.items.find((item) => item.task.status === "running")?.task.task_id ||
    queue.items.find((item) => item.eligibility.eligible)?.task.task_id ||
    null;

  return (
    <>
      <section className="task-summary">
        <span>
          Max concurrency: <strong>{queue.max_concurrency}</strong>
        </span>
        <span>
          Active Claude Code sessions: <strong>{queue.active_sessions.length}</strong>
        </span>
        <span>
          Dispatch:{" "}
          <strong>
            {queue.workflows?.length ? "manual + automatic chain after requirements approval" : "manual only"}
          </strong>
        </span>
        <span>
          Tasks in approved plans: <strong>{queue.count}</strong>
        </span>
      </section>
      <InlineError message={error} />

      {queue.workflows?.map((workflow) => (
        <WorkflowBanner
          key={workflow.plan_id}
          workflow={workflow}
          onChanged={() => {
            void load();
            onDataChanged();
          }}
        />
      ))}

      {!queue.items.length ? (
        <EmptyState icon={Rocket} title="No approved work">
          Tasks appear here after a plan is approved in the Approval Center.
        </EmptyState>
      ) : (
        <div className="queue-layout">
          <div className="queue-list">
            {GROUPS.map((group) => {
              const items = queue.items.filter(group.match);
              if (!items.length) return null;
              return (
                <div key={group.key} className="queue-group">
                  <h3>
                    {group.title} <span className="count-label">{items.length}</span>
                  </h3>
                  {items.map((item) => (
                    <button
                      key={item.task.task_id}
                      type="button"
                      className={`queue-item ${current === item.task.task_id ? "active" : ""}`}
                      onClick={() => setSelected(item.task.task_id)}
                    >
                      <div className="queue-item-top">
                        <strong>{item.task.title}</strong>
                        <StatusBadge status={item.latest_execution?.status === "awaiting_review" && item.task.status === "running" ? "awaiting_review" : item.task.status} />
                      </div>
                      <div className="queue-item-meta">
                        <AgentChip agentId={item.task.assigned_agent_id} />
                        <RiskBadge risk={item.task.risk_level} />
                        {item.eligibility.automatic && (
                          <span className="auto-chip" title="Runs automatically after requirements approval">
                            <Zap size={10} /> Auto
                          </span>
                        )}
                        <span className="muted-text">{planTitle(item.plan)}</span>
                      </div>
                      {!item.eligibility.eligible && item.task.status !== "running" && item.task.status !== "completed" && (
                        <div className="queue-reason">
                          <Lock size={11} /> {item.eligibility.reasons[0]}
                        </div>
                      )}
                    </button>
                  ))}
                </div>
              );
            })}
          </div>

          <div className="queue-detail">
            {current ? (
              <ExecutionPanel
                key={current}
                taskId={current}
                item={queue.items.find((item) => item.task.task_id === current) || null}
                onChanged={() => {
                  void load();
                  onDataChanged();
                }}
              />
            ) : (
              <EmptyState icon={Hammer} title="Select a task">
                Choose a task to prepare and run it in Claude Code.
              </EmptyState>
            )}
          </div>
        </div>
      )}
    </>
  );
}

function ExecutionPanel({
  taskId,
  item,
  onChanged,
}: {
  taskId: string;
  item: QueueItem | null;
  onChanged: () => void;
}) {
  const notify = useToast();
  const [details, setDetails] = useState<ExecutionDetails | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [acknowledged, setAcknowledged] = useState(false);
  const [dialog, setDialog] = useState<ActionDialog>(null);
  const [text, setText] = useState("");
  const [dialogError, setDialogError] = useState("");
  const inFlight = useRef(false);

  const load = useCallback(async () => {
    try {
      setDetails(await getExecutionDetails(taskId));
      setError("");
    } catch (err) {
      setError(errorMessage(err, "Unable to load task execution."));
    }
  }, [taskId]);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(timer);
  }, [load]);

  const run = useCallback(
    async (action: () => Promise<unknown>, success: string) => {
      if (inFlight.current) return false;
      inFlight.current = true;
      setBusy(true);
      try {
        await action();
        notify("success", success);
        await load();
        onChanged();
        return true;
      } catch (err) {
        const message = errorMessage(err, "Action failed.");
        notify("error", message);
        setDialogError(message);
        await load();
        return false;
      } finally {
        inFlight.current = false;
        setBusy(false);
      }
    },
    [load, notify, onChanged],
  );

  const tasksPlan = item?.plan;
  const latest = details?.executions[0] || null;
  const terminal = details?.terminal || null;

  const stage = useMemo(() => {
    if (!details) return "loading";
    const status = details.task.status;
    if (status === "completed") return "completed";
    if (status === "failed") return "failed";
    if (status === "running") {
      if (terminal?.active) return "running";
      return "review";
    }
    if (latest?.status === "prepared") return "prepared";
    return details.eligibility.eligible ? "eligible" : "blocked";
  }, [details, latest, terminal]);

  if (!details) return error ? <InlineError message={error} /> : <LoadingBlock label="Loading task…" />;

  const { task, eligibility } = details;
  const managed = eligibility.managed_by === "requirements_review";
  const attemptsLeft = task.max_attempts - task.attempt_count;

  const closeDialog = () => {
    if (!inFlight.current) {
      setDialog(null);
      setDialogError("");
    }
  };

  const confirmDialog = async () => {
    setDialogError("");
    if (dialog === "submit") {
      if (text.trim().length < 10) return setDialogError("Write a result summary of at least 10 characters.");
      if (await run(() => submitExecution(taskId, text.trim()), "Task completed. Dependent tasks were re-evaluated.")) setDialog(null);
    } else if (dialog === "fail") {
      if (text.trim().length < 3) return setDialogError("A failure reason is required.");
      if (await run(() => failExecution(taskId, text.trim()), "Task marked as failed.")) setDialog(null);
    } else if (dialog === "cancel") {
      if (text.trim().length < 3) return setDialogError("A cancellation reason is required.");
      if (await run(() => cancelExecution(taskId, text.trim()), "Execution cancelled; the task is back in the queue.")) setDialog(null);
    }
  };

  return (
    <div className="execution-panel">
      <div className="section-heading">
        <div>
          <h2>{task.title}</h2>
          <p className="mono-small">
            {task.task_id}
            {tasksPlan ? ` · ${planTitle(tasksPlan)}` : ""}
          </p>
        </div>
        <StatusBadge status={stage === "review" ? "awaiting_review" : task.status} />
      </div>

      <div className="panel">
        <p className="task-description">{task.description}</p>
        <div className="queue-item-meta">
          <AgentChip agentId={task.assigned_agent_id} />
          <RiskBadge risk={task.risk_level} />
          <span className="muted-text">
            Attempts {task.attempt_count}/{task.max_attempts}
          </span>
          {eligibility.permission_mode && (
            <span className="muted-text">Claude Code permission mode: {eligibility.permission_mode}</span>
          )}
        </div>
      </div>

      <InlineError message={error} />

      {managed && (
        <div className="panel managed-note">
          <h3>Managed by the Requirements Review Center</h3>
          <p className="panel-note">
            In the business workflow the Product Manager writes the software requirements from your approved business
            plan, and you review them in the Requirements Review Center. Approving the requirements there completes this
            task and starts the Solution Architect. It cannot be started, submitted or cancelled from this queue.
          </p>
        </div>
      )}

      {!managed && stage === "blocked" && (
        <div className="blocked-note">
          <Lock size={13} />
          <div>
            <strong>Not eligible for execution</strong>
            <ul>
              {eligibility.reasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {!managed && (stage === "eligible" || stage === "prepared") && (
        <div className="panel">
          <h3>{stage === "eligible" ? "1. Prepare execution" : "2. Launch Claude Code"}</h3>
          {eligibility.automatic && stage === "eligible" && (
            <p className="panel-note auto-note">
              <Zap size={12} /> Beta Leonis starts this task automatically when it is next in the chain. You can also start
              it yourself; a manually started task is completed manually.
            </p>
          )}
          {eligibility.requires_acknowledgement && stage === "eligible" && (
            <label className="ack-box">
              <input type="checkbox" checked={acknowledged} onChange={(event) => setAcknowledged(event.target.checked)} />
              <span>
                <AlertTriangle size={13} /> This is a sensitive task ({task.risk_level} risk
                {task.assigned_agent_id === "devops_engineer" ? ", DevOps" : ""}). I approve starting it and will review
                every Claude Code permission prompt.
              </span>
            </label>
          )}
          {stage === "eligible" ? (
            <>
              <p className="panel-note">
                Creates the plan workspace and writes agent-specific instructions to
                <code> .beta-leonis/tasks/{task.task_id}/TASK.md</code>.
              </p>
              <button
                type="button"
                className="primary-button"
                disabled={busy || (eligibility.requires_acknowledgement && !acknowledged)}
                onClick={() => void run(() => prepareExecution(taskId, acknowledged), "Execution prepared.")}
              >
                <Hammer size={15} /> Prepare Execution
              </button>
            </>
          ) : (
            <>
              {latest && <CopyField label="Workspace" value={latest.workspace} />}
              {latest && <CopyField label="Instructions" value={latest.instruction_file} />}
              <div className="button-row">
                <button
                  type="button"
                  className="primary-button"
                  disabled={busy}
                  onClick={() => void run(() => startExecution(taskId), "Claude Code session started.")}
                >
                  <PlayCircle size={15} /> Start Claude Code
                </button>
                <button type="button" className="secondary-button" disabled={busy} onClick={() => { setText(""); setDialog("cancel"); }}>
                  Discard
                </button>
              </div>
            </>
          )}
        </div>
      )}

      {terminal && (
        <TerminalPanel key={terminal.session_id} session={terminal} onSessionUpdate={() => void load()} />
      )}

      {!managed && (stage === "running" || stage === "review") && (
        <div className="panel">
          <h3>{stage === "running" ? "Claude Code is working" : "3. Review the result"}</h3>
          <p className="panel-note">
            {stage === "running" && latest?.mode === "auto"
              ? "Automatic task: answer any permission prompts in the terminal. Beta Leonis completes the task when RESULT.md ends with BETA-LEONIS-STATUS: COMPLETE and the session is idle; anything else pauses the chain for you."
              : stage === "running"
                ? "Monitor the terminal and answer permission prompts. Stop the session when Claude Code has finished."
                : latest?.mode === "auto"
                  ? "This automatic task did not finish cleanly, so the chain is paused. Review the result, then submit, fail or cancel it and resume the chain."
                  : "Claude Code has exited. The task stays running until you explicitly submit, fail or cancel it."}
          </p>

          {details.result_preview?.exists ? (
            <details className="result-preview" open={stage === "review"}>
              <summary>RESULT.md{details.result_preview.truncated ? " (truncated)" : ""}</summary>
              <pre>{details.result_preview.content}</pre>
            </details>
          ) : (
            <p className="muted-text">No RESULT.md has been written yet.</p>
          )}

          <div className="button-row">
            {stage === "review" && (
              <button
                type="button"
                className="secondary-button"
                disabled={busy}
                onClick={() => void run(() => startExecution(taskId), "Claude Code session resumed.")}
              >
                <PlayCircle size={15} /> Resume Claude Code
              </button>
            )}
            <button
              type="button"
              className="success-button"
              disabled={busy || stage === "running"}
              onClick={() => {
                setText("");
                setDialog("submit");
              }}
            >
              <Send size={15} /> Submit completion
            </button>
            <button
              type="button"
              className="danger-button"
              disabled={busy || stage === "running"}
              onClick={() => {
                setText("");
                setDialog("fail");
              }}
            >
              <XCircle size={15} /> Mark failed
            </button>
            <button
              type="button"
              className="secondary-button"
              disabled={busy}
              onClick={() => {
                setText("");
                setDialog("cancel");
              }}
            >
              <Ban size={15} /> Cancel execution
            </button>
          </div>
        </div>
      )}

      {stage === "failed" && (
        <div className="panel">
          <h3>Execution failed</h3>
          {task.last_error && <InlineError message={task.last_error} />}
          <p className="panel-note">
            {attemptsLeft > 0
              ? `${attemptsLeft} attempt${attemptsLeft === 1 ? "" : "s"} remaining. The workspace has been preserved.`
              : "Maximum attempts reached. The workspace has been preserved for inspection."}
          </p>
          <button
            type="button"
            className="primary-button"
            disabled={busy || attemptsLeft <= 0}
            onClick={() => void run(() => retryTask(taskId), "Task returned to the queue for another attempt.")}
          >
            <RotateCcw size={15} /> Retry task
          </button>
        </div>
      )}

      {stage === "completed" && (
        <div className="success-note">
          <CheckCircle2 size={15} /> Completed {formatDateTime(task.completed_at)}
        </div>
      )}

      {details.executions.length > 0 && (
        <div className="panel">
          <h3>Execution history</h3>
          <div className="table-scroll flat">
            <table className="task-table compact">
              <thead>
                <tr>
                  <th>Attempt</th>
                  <th>Status</th>
                  <th>Started</th>
                  <th>Finished</th>
                  <th>Exit</th>
                  <th>Outcome</th>
                </tr>
              </thead>
              <tbody>
                {details.executions.map((execution) => (
                  <tr key={execution.execution_id}>
                    <td>{execution.attempt}</td>
                    <td>
                      <StatusBadge status={execution.status} />
                    </td>
                    <td>{formatDateTime(execution.started_at)}</td>
                    <td>{formatDateTime(execution.finished_at)}</td>
                    <td>{execution.exit_code ?? "—"}</td>
                    <td className="clip-cell">{execution.result_summary || execution.error || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {dialog && (
        <Dialog
          title={
            dialog === "submit"
              ? "Submit task completion"
              : dialog === "fail"
                ? "Mark task as failed"
                : "Cancel execution"
          }
          tone={dialog === "submit" ? "success" : "danger"}
          onClose={closeDialog}
          footer={
            <>
              <button type="button" className="secondary-button" onClick={closeDialog} disabled={busy}>
                Back
              </button>
              <button
                type="button"
                className={dialog === "submit" ? "success-button" : "danger-button"}
                disabled={busy}
                onClick={() => void confirmDialog()}
              >
                {busy ? "Submitting…" : dialog === "submit" ? "Complete task" : dialog === "fail" ? "Mark failed" : "Cancel execution"}
              </button>
            </>
          }
        >
          {dialog === "submit" && (
            <>
              <p>
                You confirm that you reviewed Claude Code's work for <strong>{task.title}</strong>. Completing the task
                unlocks tasks that depend on it.
              </p>
              {details.result_preview?.exists && (
                <button
                  type="button"
                  className="text-button"
                  onClick={() => setText((details.result_preview?.content || "").slice(0, 8000))}
                >
                  Use RESULT.md as the starting point
                </button>
              )}
            </>
          )}
          {dialog === "fail" && <p>The attempt is recorded as failed. You can retry within the attempt limit.</p>}
          {dialog === "cancel" && (
            <p>Any running Claude Code session is stopped and the task returns to the queue. The workspace is kept.</p>
          )}
          <label className="form-field full">
            <span>
              {dialog === "submit" ? "Result summary" : "Reason"} <em>required</em>
            </span>
            <textarea rows={dialog === "submit" ? 7 : 3} maxLength={8000} value={text} onChange={(event) => setText(event.target.value)} />
          </label>
          <InlineError message={dialogError} />
        </Dialog>
      )}
    </div>
  );
}

function WorkflowBanner({ workflow, onChanged }: { workflow: WorkflowStatus; onChanged: () => void }) {
  const notify = useToast();
  const [busy, setBusy] = useState(false);
  const state = workflow.chain_state;
  const percent = workflow.auto_total ? Math.round((workflow.auto_completed / workflow.auto_total) * 100) : 0;

  const act = async (action: "pause" | "resume") => {
    setBusy(true);
    try {
      if (action === "pause") {
        await pauseAutoChain(workflow.plan_id);
        notify("info", "Automatic chain paused. The running task (if any) continues until it finishes.");
      } else {
        await resumeAutoChain(workflow.plan_id);
        notify("success", "Automatic chain resumed.");
      }
      onChanged();
    } catch (err) {
      notify("error", errorMessage(err, "Unable to change the automatic chain."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className={`workflow-banner ${CHAIN_TONES[state] || ""}`} aria-label="Automatic chain status">
      <div className="workflow-banner-main">
        <Workflow size={18} />
        <div>
          <strong>{planTitle(workflow)}</strong>
          <span className="muted-text">
            Automatic chain (Architect → Developer → Code Reviewer → QA) · {workflow.auto_completed}/
            {workflow.auto_total} done
            {workflow.devops_open ? ` · ${workflow.devops_open} DevOps task(s) manual` : ""}
          </span>
          {state === "paused" && workflow.auto_paused_reason && (
            <span className="workflow-reason">
              <AlertTriangle size={12} /> {workflow.auto_paused_reason}
            </span>
          )}
        </div>
      </div>
      <div className="workflow-banner-side">
        <div className="workflow-progress" aria-label={`Automatic chain ${percent}% complete`}>
          <span style={{ width: `${percent}%` }} />
        </div>
        <StatusBadge status={CHAIN_TONES[state] || state} label={CHAIN_LABELS[state] || state} />
        {state === "running" && (
          <button type="button" className="secondary-button small" disabled={busy} onClick={() => void act("pause")}>
            <Pause size={13} /> Pause
          </button>
        )}
        {state === "paused" && (
          <button type="button" className="primary-button small" disabled={busy} onClick={() => void act("resume")}>
            <Play size={13} /> Resume
          </button>
        )}
      </div>
    </section>
  );
}
