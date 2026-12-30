import { useCallback, useEffect, useId, useState } from "react";
import { Bot, Check, ExternalLink, Network, Pause, Play, ShieldAlert, ShieldCheck, Undo2, UserRound } from "lucide-react";

import {
  decideOrchestrator,
  getOrchestrator,
  type OrchestratorDecision,
  type OrchestratorItem,
  type OrchestratorOverview,
  type RequirementsChange,
} from "../api";
import { AgentChip, EmptyState, InlineError, LoadingBlock, StatusBadge } from "../components/common";
import { agentName, planTitle, useToast } from "../lib/ui";

interface Links {
  onOpenApproval: (planId: string) => void;
  onOpenRequirements: () => void;
  onOpenQueue: () => void;
}

const OWNER_BADGE = {
  human: { status: "awaiting-approval", label: "Needs you" },
  agent: { status: "running", label: "Agents working" },
  done: { status: "completed", label: "Finished" },
};

const SAVED: Record<OrchestratorDecision["action"], string> = {
  start: "Agent started. Answer its permission prompts in the Execution Queue.",
  accept: "Result accepted.",
  send_back: "Sent back with your feedback.",
  pause: "Paused. A running task is allowed to finish.",
  resume: "Resumed.",
  approve_change: "New version approved. The engineering work starts again on it.",
  reject_change: "Change rejected. The approved requirements are restored.",
};

const text = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback);

export function Orchestrator({
  refreshKey,
  onDataChanged,
  ...links
}: Links & { refreshKey: number; onDataChanged: () => void }) {
  const [data, setData] = useState<OrchestratorOverview | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(
    () =>
      getOrchestrator()
        .then((response) => {
          setData(response);
          setError("");
        })
        .catch((err) => setError(text(err, "Unable to load the Orchestrator."))),
    [],
  );

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  const changed = () => {
    void load();
    onDataChanged();
  };

  if (!data) return error ? <InlineError message={error} /> : <LoadingBlock label="Loading the Orchestrator…" />;

  return (
    <>
      <InlineError message={error} />
      <section className="section-block">
        <div className="section-heading">
          <div>
            <h2>Coordination</h2>
            <p>Every agent reports here. Findings go back to the agent that caused them; anything risky waits for you.</p>
          </div>
          <span className="count-label">{data.waiting_for_you} waiting for you</span>
        </div>
        {data.items.length === 0 ? (
          <EmptyState icon={Network} title="Nothing to coordinate yet">
            Plans that use the automatic workflow appear here once they are ready for approval.
          </EmptyState>
        ) : (
          <div className="orch-list">
            {data.items.map((item) => (
              // A new step starts with an empty form.
              <PlanCard
                key={`${item.plan_id}:${item.step.kind}:${item.step.task_id}:${item.step.change?.version ?? ""}`}
                item={item}
                onChanged={changed}
                {...links}
              />
            ))}
          </div>
        )}
      </section>

      <section className="section-block">
        <div className="section-heading">
          <div>
            <h2>Security gate</h2>
            <p>
              Ordinary code checks the project after every task, whatever the agent reports. It never changes your files,
              and it does not replace a full security scan.
            </p>
          </div>
        </div>
        <ul className="orch-rules">
          {data.guardrails.map((rule) => (
            <li key={rule.rule}>
              <ShieldCheck size={16} aria-hidden />
              <div>
                <strong>{rule.title}</strong>
                <span>{rule.description}</span>
              </div>
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}

/** Exactly what the human would approve. */
function Change({ change, by }: { change: RequirementsChange; by: string | null }) {
  return (
    <div className="orch-change">
      <p>
        You approved version {change.approved_version}. This would be version {change.version}
        {by ? `, proposed by the ${agentName(by)}` : ""}. If you approve it, all engineering work done so far runs again
        on the new version. If you reject it, the approved files are restored.
      </p>
      {change.request && (
        <blockquote>
          <strong>Requested change:</strong> {change.request}
        </blockquote>
      )}
      {change.files.map((file) => (
        <details key={file.path} open={change.files.length < 4}>
          <summary>
            {file.path} <span className="muted-text">{file.status}</span>
          </summary>
          <pre>
            {file.diff.split("\n").map((line, index) => (
              <span key={index} className={line.startsWith("+") ? "added" : line.startsWith("-") ? "removed" : ""}>
                {line || " "}
              </span>
            ))}
          </pre>
          {file.truncated && <p>Only the first lines are shown. Open the file to read all of it.</p>}
        </details>
      ))}
    </div>
  );
}

function PlanCard({ item, onChanged, ...links }: Links & { item: OrchestratorItem; onChanged: () => void }) {
  const { step } = item;
  const notify = useToast();
  const id = useId();
  const targets = step.send_back_targets ?? [];
  const [comment, setComment] = useState("");
  const [target, setTarget] = useState(targets[0]?.task_id ?? "");
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const badge = OWNER_BADGE[step.owner];
  const can = (action: OrchestratorDecision["action"]) => step.actions.includes(action);

  const decide = async (decision: OrchestratorDecision) => {
    setBusy(true);
    try {
      await decideOrchestrator(item.plan_id, { task_id: step.task_id, ...decision });
      notify("success", SAVED[decision.action]);
    } catch (err) {
      notify("error", text(err, "The decision was not saved."));
    } finally {
      setBusy(false);
      onChanged();
    }
  };

  return (
    <article className={`panel orch-card ${step.owner}`} aria-label={planTitle(item)}>
      <header className="orch-head">
        <h3>{planTitle(item)}</h3>
        <StatusBadge status={badge.status} label={badge.label} />
      </header>

      <ol className="orch-tasks" aria-label="Tasks">
        {item.tasks.map((task) => (
          <li key={task.task_id} className={task.task_id === step.task_id ? "current" : ""} title={task.title}>
            <AgentChip agentId={task.assigned_agent_id} />
            <StatusBadge status={task.status} />
            {task.attempt_count > 1 && <span className="muted-text">attempt {task.attempt_count}</span>}
          </li>
        ))}
      </ol>

      <div className="orch-step">
        {step.owner === "human" ? <UserRound size={18} aria-hidden /> : <Bot size={18} aria-hidden />}
        <div>
          <strong>
            {step.change
              ? "Approval needed again"
              : step.agent_id ? `${agentName(step.agent_id)}: ${step.title}` : step.owner === "done" ? "Done" : "Next step"}
          </strong>
          <p>{step.message}</p>
        </div>
      </div>

      {step.change && <Change change={step.change} by={step.agent_id} />}

      {(step.findings.length > 0 || step.observations.length > 0 || step.risk) && (
        <ul className="orch-findings" aria-label="Findings">
          {step.risk && (
            <li>
              <ShieldAlert size={14} aria-hidden /> Reviewer's own risk rating: {step.risk}
              {step.risk_note && `. ${step.risk_note}`}
            </li>
          )}
          {step.observations.map((item, index) => (
            <li key={index}>
              <ShieldAlert size={14} aria-hidden /> {item.kind} {item.level}, for the {agentName(item.agent_id)}:{" "}
              {item.text}
            </li>
          ))}
          {step.findings.map((finding) => (
            <li key={finding.message}>
              <ShieldAlert size={14} aria-hidden /> Guardrail: {finding.message}
            </li>
          ))}
        </ul>
      )}

      {step.change && (
        <div className="orch-form">
          <label htmlFor={`${id}-comment`}>Comment (required to reject)</label>
          <textarea
            id={`${id}-comment`}
            rows={2}
            maxLength={2000}
            value={comment}
            onChange={(event) => setComment(event.target.value)}
            placeholder="Why, so the agent can continue"
          />
        </div>
      )}

      {step.kind === "review_result" && (
        <div className="orch-form">
          <label htmlFor={`${id}-comment`}>Comment (required to send back)</label>
          <textarea
            id={`${id}-comment`}
            rows={3}
            maxLength={2000}
            value={comment}
            onChange={(event) => setComment(event.target.value)}
            placeholder="What has to change, or why you accept it"
          />
          {can("send_back") && targets.length > 1 && (
            <label>
              Send back to{" "}
              <select value={target} onChange={(event) => setTarget(event.target.value)}>
                {targets.map((option) => (
                  <option key={option.task_id} value={option.task_id}>
                    {option.title}
                  </option>
                ))}
              </select>
            </label>
          )}
          {can("accept") && step.needs_acknowledgement && (
            <label className="orch-check">
              <input
                type="checkbox"
                checked={acknowledged}
                onChange={(event) => setAcknowledged(event.target.checked)}
              />
              I read the result and accept the risk
            </label>
          )}
        </div>
      )}

      <div className="button-row">
        {step.change && (
          <>
            <button
              type="button"
              className="success-button"
              disabled={busy}
              onClick={() => void decide({ action: "approve_change", comment, version: step.change!.version })}
            >
              <Check size={14} /> Approve new version
            </button>
            <button
              type="button"
              className="danger-button"
              disabled={busy || comment.trim().length < 5}
              onClick={() => void decide({ action: "reject_change", comment, version: step.change!.version })}
            >
              <Undo2 size={14} /> Reject and restore
            </button>
          </>
        )}
        {can("accept") && (
          <button
            type="button"
            className="success-button"
            disabled={busy || (step.needs_acknowledgement && !acknowledged)}
            onClick={() => void decide({ action: "accept", comment, acknowledge: acknowledged })}
          >
            <Check size={14} /> Accept result
          </button>
        )}
        {can("send_back") && (
          <button
            type="button"
            className="danger-button"
            disabled={busy || comment.trim().length < 5}
            onClick={() => void decide({ action: "send_back", comment, target_task_id: target })}
          >
            <Undo2 size={14} /> Send back
          </button>
        )}
        {can("start") && (
          <button
            type="button"
            className="primary-button"
            disabled={busy}
            onClick={() => void decide({ action: "start" })}
          >
            <Play size={14} /> Start {step.agent_id && agentName(step.agent_id)}
          </button>
        )}
        {can("resume") && (
          <button
            type="button"
            className="primary-button"
            disabled={busy}
            onClick={() => void decide({ action: "resume" })}
          >
            <Play size={14} /> Resume
          </button>
        )}
        {item.can_pause && (
          <button
            type="button"
            className="secondary-button"
            disabled={busy}
            onClick={() => void decide({ action: "pause" })}
          >
            <Pause size={14} /> Pause
          </button>
        )}
        {(step.kind === "approve_plan" || step.kind === "approve_requirements") && (
          <button type="button" className="primary-button" onClick={() => links.onOpenApproval(item.plan_id)}>
            Open Approval Center <ExternalLink size={14} />
          </button>
        )}
        {step.kind === "requirements_review" && (
          <button type="button" className="primary-button" onClick={links.onOpenRequirements}>
            Open Requirements Review <ExternalLink size={14} />
          </button>
        )}
        {(step.kind === "working" || step.kind === "review_result") && (
          <button type="button" className="secondary-button" onClick={links.onOpenQueue}>
            Open Execution Queue <ExternalLink size={14} />
          </button>
        )}
      </div>
    </article>
  );
}
