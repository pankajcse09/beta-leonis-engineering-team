import { useCallback, useEffect, useState, type FormEvent } from "react";

import {
  AlertTriangle,
  CheckCircle2,
  FileText,
  PlayCircle,
  RefreshCw,
  Sparkles,
  Upload,
} from "lucide-react";

import {
  ApiError,
  errorMessage,
  getPlanDetails,
  getPlanPreview,
  getPlanningStatus,
  importPlan,
  preparePlan,
  startPlanningSession,
  type ClaudeStatus,
  type PlanBuilderInput,
  type PlanDetails,
  type PlanPreview,
  type PlanningStatus,
  type Task,
} from "../api";
import {
  AgentChip,
  CopyField,
  InlineError,
  RiskBadge,
  StatusBadge,
} from "../components/common";
import {
  formatDateTime,
  useToast,
} from "../lib/ui";
import { TaskCard } from "../components/TaskCard";
import { TerminalPanel } from "../components/TerminalPanel";

const STEPS = [
  { key: "preparing", label: "Preparing" },
  { key: "awaiting_claude", label: "Waiting for Claude Code" },
  { key: "planning_in_progress", label: "Planning in progress" },
  { key: "plan_ready", label: "Plan ready" },
  { key: "importing", label: "Importing" },
  { key: "imported", label: "Imported" },
];

const DEFAULTS: PlanBuilderInput = {
  objective: "",
  project_name: "",
  technology_stack: "",
  programming_language: "",
  framework: "",
  database: "",
  architecture_requirements: "Layered, maintainable architecture with clear module boundaries.",
  testing_requirements: "Automated unit and integration tests for all core functionality.",
  deployment_requirements: "Container-based build. No external deployment without explicit human approval.",
  additional_constraints: "",
};

// Character limits mirror CreatePlanRequest in api/orchestration_schemas.py.
const OBJECTIVE_MIN = 5;
const OBJECTIVE_MAX = 2000;

const FIELDS: Array<{
  key: keyof PlanBuilderInput;
  label: string;
  placeholder: string;
  max: number;
  multiline?: boolean;
}> = [
  { key: "project_name", label: "Project name", placeholder: "Employee Portal", max: 120 },
  { key: "technology_stack", label: "Technology stack", placeholder: "e.g. Java 21, Spring Boot, React", max: 500 },
  { key: "programming_language", label: "Programming language", placeholder: "e.g. Java", max: 120 },
  { key: "framework", label: "Framework", placeholder: "e.g. Spring Boot 3", max: 200 },
  { key: "database", label: "Database", placeholder: "e.g. PostgreSQL", max: 200 },
  { key: "architecture_requirements", label: "Architecture requirements", placeholder: "", max: 2000, multiline: true },
  { key: "testing_requirements", label: "Testing requirements", placeholder: "", max: 2000, multiline: true },
  { key: "deployment_requirements", label: "Deployment requirements", placeholder: "", max: 2000, multiline: true },
  {
    key: "additional_constraints",
    label: "Additional constraints",
    placeholder: "Anything Claude must respect",
    max: 2000,
    multiline: true,
  },
];

/** "123 / 2,000" counter; turns amber near the limit and red at it. */
function CharCount({ length, max, id }: { length: number; max: number; id?: string }) {
  const tone = length >= max ? "at-limit" : length >= max * 0.9 ? "near-limit" : "";
  return (
    <small id={id} className={`char-count ${tone}`} aria-live={length >= max * 0.9 ? "polite" : "off"}>
      {length.toLocaleString()} / {max.toLocaleString()}
      {length >= max && " · limit reached"}
    </small>
  );
}

function Stepper({ current, failed }: { current: string; failed: boolean }) {
  const index = STEPS.findIndex((step) => step.key === current);

  return (
    <ol className="stepper" aria-label="Planning progress">
      {STEPS.map((step, position) => {
        const state =
          failed && position === index
            ? "todo"
            : position < index || current === "imported"
              ? "done"
              : position === index
                ? "current"
                : "todo";
        return (
          <li key={step.key} className={`step ${state}`} aria-current={state === "current" ? "step" : undefined}>
            <span className="step-dot">{state === "done" ? <CheckCircle2 size={13} /> : position + 1}</span>
            <span>{step.label}</span>
          </li>
        );
      })}
      {failed && (
        <li className="step failed" aria-current="step">
          <span className="step-dot">
            <AlertTriangle size={13} />
          </span>
          <span>Failed</span>
        </li>
      )}
    </ol>
  );
}

export function PlanBuilder({
  claude,
  activePlanningId,
  setActivePlanningId,
  onOpenPlan,
  onDataChanged,
}: {
  claude: ClaudeStatus | null;
  activePlanningId: string | null;
  setActivePlanningId: (id: string | null) => void;
  onOpenPlan: (planId: string) => void;
  onDataChanged: () => void;
}) {
  const notify = useToast();
  const [form, setForm] = useState<PlanBuilderInput>(DEFAULTS);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState("");

  const [status, setStatus] = useState<PlanningStatus | null>(null);
  const [statusError, setStatusError] = useState("");
  const [preview, setPreview] = useState<PlanPreview | null>(null);
  const [starting, setStarting] = useState(false);
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState<{ message: string; errors: string[] } | null>(null);
  const [imported, setImported] = useState<PlanDetails | null>(null);

  const loadStatus = useCallback(async () => {
    if (!activePlanningId) return;
    try {
      const next = await getPlanningStatus(activePlanningId);
      setStatus(next);
      setStatusError("");
    } catch (err) {
      setStatusError(errorMessage(err, "Unable to load planning status."));
      if (err instanceof ApiError && err.status === 404) {
        setActivePlanningId(null);
      }
    }
  }, [activePlanningId, setActivePlanningId]);

  // Reset local view state whenever another planning session is selected.
  useEffect(() => {
    setStatus(null);
    setPreview(null);
    setImported(null);
    setImportError(null);
    setStatusError("");
  }, [activePlanningId]);

  useEffect(() => {
    if (!activePlanningId) return;
    void loadStatus();
    const timer = window.setInterval(() => void loadStatus(), 2000);
    return () => window.clearInterval(timer);
  }, [activePlanningId, loadStatus]);

  const planExists = status?.plan_file.exists ?? false;
  const planModified = status?.plan_file.modified_at ?? null;

  const loadPreview = useCallback(async () => {
    if (!activePlanningId) return;
    try {
      setPreview(await getPlanPreview(activePlanningId));
    } catch (err) {
      notify("error", errorMessage(err, "Unable to validate plan.json."));
    }
  }, [activePlanningId, notify]);

  useEffect(() => {
    if (planExists) void loadPreview();
  }, [planExists, planModified, loadPreview]);

  useEffect(() => {
    if (status?.status === "imported" && !imported && activePlanningId) {
      void getPlanDetails(activePlanningId).then(setImported).catch(() => undefined);
    }
  }, [status?.status, imported, activePlanningId]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (submitting) return;

    if (form.objective.trim().length < OBJECTIVE_MIN) {
      setFormError(
        `Describe the project objective (${OBJECTIVE_MIN}–${OBJECTIVE_MAX.toLocaleString()} characters).`,
      );
      return;
    }

    setSubmitting(true);
    setFormError("");

    const payload = Object.fromEntries(
      Object.entries(form).filter(([, value]) => typeof value === "string" && value.trim()),
    ) as unknown as PlanBuilderInput;

    try {
      const prepared = await preparePlan(payload);
      setActivePlanningId(prepared.planning_id);
      notify("success", "Planning workspace prepared.");
      onDataChanged();
    } catch (err) {
      setFormError(errorMessage(err, "Unable to prepare the plan."));
    } finally {
      setSubmitting(false);
    }
  };

  const startSession = async () => {
    if (!activePlanningId || starting) return;
    setStarting(true);
    try {
      await startPlanningSession(activePlanningId);
      notify("success", "Claude Code planning session started.");
      await loadStatus();
    } catch (err) {
      notify("error", errorMessage(err, "Unable to start Claude Code."));
    } finally {
      setStarting(false);
    }
  };

  const runImport = async () => {
    if (!activePlanningId || importing) return;
    setImporting(true);
    setImportError(null);
    try {
      await importPlan(activePlanningId);
      notify("success", "Plan imported and waiting for approval.");
      await loadStatus();
      setImported(await getPlanDetails(activePlanningId));
      onDataChanged();
    } catch (err) {
      const apiError = err instanceof ApiError ? err : null;
      setImportError({
        message: errorMessage(err, "Import failed."),
        errors: apiError?.errors || [],
      });
      notify("error", "Plan import failed. plan.json was preserved for correction.");
      await loadStatus();
    } finally {
      setImporting(false);
    }
  };

  // ----------------------------------------------------------------
  // Form view
  // ----------------------------------------------------------------

  if (!activePlanningId) {
    return (
      <section className="section-block">
        <div className="section-heading">
          <div>
            <h2>New engineering plan</h2>
            <p>
              Beta Leonis prepares a planning workspace; Claude Code (your Claude subscription) writes
              <code> plan.json</code>; you import and approve it.
            </p>
          </div>
        </div>

        <form className="form-card" onSubmit={(event) => void submit(event)} noValidate>
          <label className="form-field full">
            <span className="field-head">
              <span>
                Project objective <em>required</em>
              </span>
              <CharCount length={form.objective.length} max={OBJECTIVE_MAX} id="objective-count" />
            </span>
            <textarea
              required
              rows={4}
              minLength={OBJECTIVE_MIN}
              maxLength={OBJECTIVE_MAX}
              value={form.objective}
              placeholder="Build a … application with … so that …"
              onChange={(event) => setForm({ ...form, objective: event.target.value })}
              aria-invalid={Boolean(formError)}
              aria-describedby="objective-hint objective-count"
            />
            <small id="objective-hint" className="field-hint">
              Between {OBJECTIVE_MIN} and {OBJECTIVE_MAX.toLocaleString()} characters. Put longer detail in the
              optional fields below.
            </small>
          </label>

          <div className="form-grid">
            {FIELDS.map((field) => (
              <label key={field.key} className={`form-field ${field.multiline ? "full" : ""}`}>
                <span className="field-head">
                  <span>{field.label}</span>
                  <CharCount length={(form[field.key] || "").length} max={field.max} />
                </span>
                {field.multiline ? (
                  <textarea
                    rows={2}
                    maxLength={field.max}
                    value={form[field.key] || ""}
                    placeholder={field.placeholder}
                    onChange={(event) => setForm({ ...form, [field.key]: event.target.value })}
                  />
                ) : (
                  <input
                    type="text"
                    maxLength={field.max}
                    value={form[field.key] || ""}
                    placeholder={field.placeholder}
                    onChange={(event) => setForm({ ...form, [field.key]: event.target.value })}
                  />
                )}
              </label>
            ))}
          </div>

          <InlineError message={formError} />

          <div className="form-actions">
            <button type="button" className="secondary-button" onClick={() => setForm(DEFAULTS)} disabled={submitting}>
              Reset
            </button>
            <button type="submit" className="primary-button" disabled={submitting}>
              {submitting ? <RefreshCw size={15} className="spinning" /> : <Sparkles size={15} />}
              {submitting ? "Preparing…" : "Create Plan"}
            </button>
          </div>
        </form>
      </section>
    );
  }

  // ----------------------------------------------------------------
  // Planning session view
  // ----------------------------------------------------------------

  const current = importing ? "importing" : status?.status || "preparing";
  const failed = current === "failed";
  const terminal = status?.terminal || null;
  const sessionActive = Boolean(terminal?.active);
  const canStart =
    Boolean(claude?.available) && !sessionActive && !["imported", "importing"].includes(current);
  const canImport = planExists && !sessionActive && !["imported", "importing"].includes(current);

  return (
    <>
      <section className="section-block">
        <div className="section-heading">
          <div>
            <h2>{status?.project_name || "Planning session"}</h2>
            <p>{status?.objective || "Loading planning session…"}</p>
          </div>
          <button type="button" className="secondary-button" onClick={() => setActivePlanningId(null)}>
            Start a new plan
          </button>
        </div>

        <Stepper current={failed ? "plan_ready" : current} failed={failed} />
        <InlineError message={statusError} />
        {failed && status?.last_error && (
          <InlineError message="The last import attempt failed" errors={status.last_error.split("; ")} />
        )}
      </section>

      {status && (
        <section className="two-column">
          <div className="panel">
            <h3>Planning handoff</h3>
            <dl className="kv">
              <div>
                <dt>Planning ID</dt>
                <dd>
                  <code>{status.planning_id}</code>
                </dd>
              </div>
              <div>
                <dt>Status</dt>
                <dd>
                  <StatusBadge status={current} />
                </dd>
              </div>
              <div>
                <dt>Created</dt>
                <dd>{formatDateTime(status.created_at)}</dd>
              </div>
              <div>
                <dt>plan.json</dt>
                <dd>
                  {status.plan_file.exists
                    ? `Present · ${status.plan_file.size} bytes · ${formatDateTime(status.plan_file.modified_at)}`
                    : "Not generated yet"}
                </dd>
              </div>
            </dl>
            <CopyField label="Workspace" value={status.workspace} />
            <CopyField label="Instruction file" value={status.instruction_file} />
            <CopyField label="Expected output file" value={status.expected_output_file} />
          </div>

          <div className="panel">
            <h3>Claude Code</h3>
            {claude ? (
              <dl className="kv">
                <div>
                  <dt>CLI</dt>
                  <dd>{claude.available ? claude.version || "Installed" : "Not found"}</dd>
                </div>
                <div>
                  <dt>Account</dt>
                  <dd>
                    {claude.auth.logged_in
                      ? `${claude.auth.auth_method} · ${claude.auth.api_provider} · ${claude.auth.subscription_type}`
                      : claude.auth.error || "Not signed in"}
                  </dd>
                </div>
                <div>
                  <dt>Billing</dt>
                  <dd>{claude.billing}</dd>
                </div>
              </dl>
            ) : (
              <p className="muted-text">Checking Claude Code…</p>
            )}

            <p className="panel-note">
              The session reads <code>CLAUDE_TASK.md</code> and may only write <code>plan.json</code>. Shell and web
              fetch tools are denied; Claude Code asks you before writing.
            </p>

            <div className="button-row">
              <button type="button" className="primary-button" disabled={!canStart || starting} onClick={() => void startSession()}>
                <PlayCircle size={15} />
                {starting ? "Starting…" : terminal ? "Start new Claude Code session" : "Start Claude Code session"}
              </button>
            </div>

            <details className="manual-handoff">
              <summary>Manual handoff (run Claude Code in your own terminal)</summary>
              <CopyField label="Launch command" value={status.launch_command} />
            </details>
          </div>
        </section>
      )}

      {terminal && (
        <section className="section-block">
          <TerminalPanel key={terminal.session_id} session={terminal} onSessionUpdate={() => void loadStatus()} />
        </section>
      )}

      {status && current !== "imported" && (
        <section className="section-block">
          <div className="section-heading">
            <div>
              <h2>Generated plan</h2>
              <p>Validated by Beta Leonis before import. Nothing is persisted until you import.</p>
            </div>
            <div className="button-row">
              <button type="button" className="secondary-button" disabled={!planExists} onClick={() => void loadPreview()}>
                <RefreshCw size={14} /> Re-validate
              </button>
              <button type="button" className="primary-button" disabled={!canImport || importing} onClick={() => void runImport()}>
                <Upload size={15} />
                {importing ? "Importing…" : "Import Plan"}
              </button>
            </div>
          </div>

          {sessionActive && planExists && (
            <div className="blocked-note">Stop or finish the Claude Code session before importing.</div>
          )}

          {importError && <InlineError message={importError.message} errors={importError.errors} />}

          {!planExists ? (
            <div className="empty-state">
              <FileText size={26} />
              <h3>Waiting for plan.json</h3>
              <p>Start a Claude Code session, or run the launch command manually.</p>
            </div>
          ) : preview ? (
            <>
              {preview.valid ? (
                <div className="success-note">
                  <CheckCircle2 size={15} /> plan.json is valid · {preview.tasks.length} tasks
                </div>
              ) : (
                <InlineError message="plan.json has validation problems" errors={preview.errors} />
              )}
              <PreviewTable tasks={preview.tasks} />
            </>
          ) : (
            <div className="loading-state">Validating plan.json…</div>
          )}
        </section>
      )}

      {current === "imported" && imported && (
        <section className="section-block">
          <div className="section-heading">
            <div>
              <h2>Imported plan</h2>
              <p>
                Persisted in the task queue · status <StatusBadge status={imported.plan.status} />
              </p>
            </div>
            <button type="button" className="primary-button" onClick={() => onOpenPlan(imported.plan.plan_id)}>
              Review in Plans
            </button>
          </div>
          <div className="task-card-list">
            {imported.tasks.map((task: Task) => (
              <TaskCard
                key={task.task_id}
                task={task}
                tasksById={new Map(imported.tasks.map((item) => [item.task_id, item]))}
              />
            ))}
          </div>
        </section>
      )}
    </>
  );
}

function PreviewTable({ tasks }: { tasks: Array<Partial<Task>> }) {
  if (!tasks.length) return null;

  return (
    <div className="table-scroll">
      <table className="task-table">
        <thead>
          <tr>
            <th>Task</th>
            <th>Agent</th>
            <th>Risk</th>
            <th>Depends on</th>
          </tr>
        </thead>
        <tbody>
          {tasks.map((task, index) => (
            <tr key={`${task.task_id}-${index}`}>
              <td>
                <strong>{task.title || "(untitled)"}</strong>
                <span className="table-subtitle">{task.task_id}</span>
              </td>
              <td>{task.assigned_agent_id ? <AgentChip agentId={task.assigned_agent_id} /> : "—"}</td>
              <td>{task.risk_level ? <RiskBadge risk={task.risk_level} /> : "—"}</td>
              <td className="mono-small">{(task.depends_on || []).join(", ") || "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
