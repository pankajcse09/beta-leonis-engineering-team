import { useEffect, useState } from "react";

import {
  AlertTriangle,
  Briefcase,
  CheckCircle2,
  ClipboardCheck,
  Loader2,
  RotateCcw,
  Send,
  XCircle,
} from "lucide-react";

import {
  acceptScopeChange,
  approveRequirementsVersion,
  dismissScopeChange,
  errorMessage,
  getRequirements,
  getRequirementsList,
  requestRequirementsChanges,
  retryRequirements,
  sendRequirementsFeedback,
  type RequirementsDetail,
  type RequirementsDocument,
  type RequirementsListItem,
  type RequirementsVersion,
  type Traceability,
} from "../api";
import { Dialog, EmptyState, InlineError, LoadingBlock, StatusBadge } from "../components/common";
import { StageBadge, WorkflowStepper } from "../components/WorkflowStepper";
import { formatDateTime, useToast } from "../lib/ui";
import { ChangesDialog } from "./BusinessPlanning";

type Tab = "srs" | "functional" | "nfr" | "stories" | "workflows" | "trace" | "open" | "versions";

const TABS: Array<{ key: Tab; label: string }> = [
  { key: "srs", label: "SRS" },
  { key: "functional", label: "Functional" },
  { key: "nfr", label: "Non-functional" },
  { key: "stories", label: "User stories" },
  { key: "workflows", label: "Workflows" },
  { key: "trace", label: "Traceability" },
  { key: "open", label: "Assumptions & questions" },
  { key: "versions", label: "Versions" },
];

export function RequirementsReview({
  selectedId,
  onSelect,
  onOpenBusinessPlan,
}: {
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  onOpenBusinessPlan: (businessPlanId: string) => void;
}) {
  const [items, setItems] = useState<RequirementsListItem[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const response = await getRequirementsList();
        if (!cancelled) {
          setItems(response.items);
          setError("");
        }
      } catch (err) {
        if (!cancelled) setError(errorMessage(err, "Unable to load requirements."));
      }
    };
    void load();
    const timer = window.setInterval(load, 5000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, []);

  const active = selectedId ?? items?.[0]?.requirements_id ?? null;

  return (
    <section className="business-layout">
      <aside className="panel business-list" aria-label="Requirements specifications">
        <div className="business-list-head">
          <h3>Specifications</h3>
        </div>
        <InlineError message={error} />
        {items === null ? (
          <LoadingBlock label="Loading…" />
        ) : !items.length ? (
          <p className="muted-text">
            Requirements appear here after you approve a business plan in <strong>Business Planning</strong>.
          </p>
        ) : (
          <ul className="business-items">
            {items.map((item) => (
              <li key={item.requirements_id}>
                <button
                  type="button"
                  className={`business-item ${active === item.requirements_id ? "selected" : ""}`}
                  onClick={() => onSelect(item.requirements_id)}
                >
                  <strong>{item.title}</strong>
                  <StageBadge workflow={item.workflow} />
                  <span className="mono-small">
                    {item.current_version ? `v${item.current_version}` : "generating"}
                    {item.stats ? ` · ${item.stats.functional_requirements} FR · ${item.stats.user_stories} stories` : ""}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </aside>
      <div className="business-main">
        {active ? (
          <RequirementsDetailView key={active} requirementsId={active} onOpenBusinessPlan={onOpenBusinessPlan} />
        ) : (
          items !== null && (
            <EmptyState icon={ClipboardCheck} title="No requirements yet">
              Approve a business plan first. The Product Manager then writes the software requirements here.
            </EmptyState>
          )
        )}
      </div>
    </section>
  );
}

function RequirementsDetailView({
  requirementsId,
  onOpenBusinessPlan,
}: {
  requirementsId: string;
  onOpenBusinessPlan: (businessPlanId: string) => void;
}) {
  const notify = useToast();
  const [detail, setDetail] = useState<RequirementsDetail | null>(null);
  const [error, setError] = useState("");
  const [version, setVersion] = useState<number | undefined>(undefined);
  const [tab, setTab] = useState<Tab>("srs");
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState<"approve" | "changes" | null>(null);
  const [tick, setTick] = useState(0);

  const working = detail?.requirements.job_status === "running";

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const response = await getRequirements(requirementsId, version);
        if (!cancelled) {
          setDetail(response);
          setError("");
        }
      } catch (err) {
        if (!cancelled) setError(errorMessage(err, "Unable to load the requirements."));
      }
    };
    void load();
    const timer = window.setInterval(load, working ? 1500 : 6000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [requirementsId, version, working, tick]);

  if (!detail) return error ? <InlineError message={error} /> : <LoadingBlock label="Loading requirements…" />;

  const { requirements: spec, workflow, business_plan: business } = detail;
  const shown = detail.version;
  const isLatest = Boolean(shown && shown.version === spec.current_version);
  const approved = spec.status === "approved";
  const businessReopened = business.status !== "approved";
  const canRevise = !approved && !working && !businessReopened && Boolean(spec.current_version);
  const canApprove = canRevise && isLatest && shown !== null && shown.validation.errors.length === 0 && !spec.pending_scope_change;

  const sendFeedback = async () => {
    setBusy(true);
    try {
      setDetail(await sendRequirementsFeedback(requirementsId, feedback.trim()));
      setFeedback("");
      setVersion(undefined);
    } catch (err) {
      notify("error", errorMessage(err, "Unable to send the feedback."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="business-detail">
      <div className="section-heading spaced">
        <div>
          <h2>Requirements — {business.title}</h2>
          <p className="mono-small">
            {spec.requirements_id} · based on business plan version {business.approved_version ?? "—"}
          </p>
        </div>
        <div className="button-row">
          <button type="button" className="secondary-button small" onClick={() => onOpenBusinessPlan(business.business_plan_id)}>
            <Briefcase size={13} /> Business plan
          </button>
          <StageBadge workflow={workflow} />
        </div>
      </div>

      <WorkflowStepper workflow={workflow} />

      {working && (
        <div className="inline-alert info" aria-live="polite">
          <Loader2 size={15} className="spinning" />
          <span>
            The Product Manager is {spec.job_kind === "revise" ? "revising" : "writing"} the requirements (started{" "}
            {formatDateTime(spec.job_started_at)}). This can take a few minutes.
          </span>
        </div>
      )}
      {spec.job_status === "failed" && spec.last_error && (
        <div className="inline-alert danger" role="alert">
          <AlertTriangle size={15} />
          <span>{spec.last_error}</span>
          <button
            type="button"
            className="secondary-button small"
            onClick={async () => {
              try {
                setDetail(await retryRequirements(requirementsId));
              } catch (err) {
                notify("error", errorMessage(err, "Unable to retry."));
              }
            }}
          >
            <RotateCcw size={13} /> Retry
          </button>
        </div>
      )}
      {businessReopened && (
        <div className="inline-alert warning">
          <AlertTriangle size={15} />
          <span>The business plan was reopened for a scope change. Re-approve it in Business Planning; the requirements are then regenerated.</span>
        </div>
      )}
      {spec.pending_scope_change && (
        <div className="inline-alert warning scope-change" role="alert">
          <AlertTriangle size={15} />
          <div>
            <strong>This request changes the approved business scope.</strong>
            <p className="pre-wrap">{spec.pending_scope_change.explanation}</p>
            <p className="muted-text">Your request: “{spec.pending_scope_change.feedback}”. The requirements were not changed.</p>
            <div className="button-row">
              <button
                type="button"
                className="primary-button small"
                onClick={async () => {
                  try {
                    await acceptScopeChange(requirementsId);
                    notify("info", "The business plan is open for refinement. Re-approve it to regenerate the requirements.");
                    onOpenBusinessPlan(business.business_plan_id);
                  } catch (err) {
                    notify("error", errorMessage(err, "Unable to reopen the business plan."));
                  }
                }}
              >
                Revise business plan
              </button>
              <button
                type="button"
                className="secondary-button small"
                onClick={async () => {
                  try {
                    setDetail(await dismissScopeChange(requirementsId));
                  } catch (err) {
                    notify("error", errorMessage(err, "Unable to dismiss."));
                  }
                }}
              >
                Discard request
              </button>
            </div>
          </div>
        </div>
      )}
      {approved && (
        <div className="inline-alert success">
          <CheckCircle2 size={15} />
          <span>
            Requirements version {spec.approved_version} approved {formatDateTime(spec.approved_at)}. The approved package
            is in <code>.beta-leonis/approved/</code>; the Solution Architect
            {detail.architect_task ? ` task is ${detail.architect_task.status}` : " receives it next"}, and the automatic
            chain continues in the Execution Queue.
          </span>
        </div>
      )}

      {!shown ? (
        !working && <EmptyState icon={ClipboardCheck} title="No requirements version yet">The Product Manager has not produced a version.</EmptyState>
      ) : (
        <>
          <ApprovalSummary version={shown} traceability={detail.traceability} latest={isLatest} />

          <div className="tab-bar" role="tablist">
            {TABS.map((item) => (
              <button
                key={item.key}
                type="button"
                role="tab"
                aria-selected={tab === item.key}
                className={`tab-button ${tab === item.key ? "active" : ""}`}
                onClick={() => setTab(item.key)}
              >
                {item.label}
              </button>
            ))}
            <label className="inline-select tab-version">
              <select
                aria-label="Requirements version"
                value={shown.version}
                onChange={(event) => setVersion(Number(event.target.value))}
              >
                {detail.versions.map((item) => (
                  <option key={item.version} value={item.version}>
                    Version {item.version}
                    {item.version === spec.approved_version ? " (approved)" : ""}
                    {item.version === spec.current_version ? " (latest)" : ""}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="panel tab-panel" role="tabpanel">
            {tab === "srs" && <SrsView doc={shown.document} />}
            {tab === "functional" && <FunctionalTable doc={shown.document} />}
            {tab === "nfr" && <NfrTable doc={shown.document} />}
            {tab === "stories" && <StoriesView doc={shown.document} />}
            {tab === "workflows" && <WorkflowsView doc={shown.document} />}
            {tab === "trace" && detail.traceability && <TraceabilityView trace={detail.traceability} />}
            {tab === "open" && <OpenItemsView doc={shown.document} />}
            {tab === "versions" && <VersionsView detail={detail} onSelect={(v) => { setVersion(v); setTab("srs"); }} />}
          </div>

          {!approved && (
            <section className="panel requirements-feedback">
              <h3>Refine the requirements</h3>
              <p className="panel-note">
                For example: “Only HR administrators can delete employees”, “Add department-level reporting”, “Remove this
                feature from the first release”. Changes that alter the approved business scope are sent back to business
                plan refinement.
              </p>
              <textarea
                rows={3}
                maxLength={4000}
                value={feedback}
                disabled={!canRevise}
                aria-label="Feedback for the Product Manager"
                onChange={(event) => setFeedback(event.target.value)}
              />
              <div className="review-decision-bar">
                <button
                  type="button"
                  className="secondary-button"
                  disabled={!canRevise || busy || feedback.trim().length < 3}
                  onClick={() => void sendFeedback()}
                >
                  <Send size={14} /> Send to Product Manager
                </button>
                <button type="button" className="secondary-button" disabled={!canRevise} onClick={() => setDialog("changes")}>
                  Request Changes
                </button>
                <button type="button" className="success-button" disabled={!canApprove} onClick={() => setDialog("approve")}>
                  <CheckCircle2 size={15} /> Approve Requirements
                </button>
              </div>
              {!isLatest && <p className="muted-text">Select the latest version to approve.</p>}
              {shown.validation.errors.length > 0 && isLatest && (
                <p className="muted-text">Approval is blocked until the validation errors are fixed (request changes).</p>
              )}
            </section>
          )}
        </>
      )}

      {dialog === "approve" && shown && (
        <ApproveRequirementsDialog
          version={shown}
          traceability={detail.traceability}
          onClose={() => setDialog(null)}
          onApprove={async (comment) => {
            const response = await approveRequirementsVersion(requirementsId, shown.version, comment);
            setDialog(null);
            setDetail(response);
            notify("success", "Requirements approved. The Solution Architect starts automatically.");
          }}
          onConflict={() => setTick((value) => value + 1)}
        />
      )}
      {dialog === "changes" && (
        <ChangesDialog
          title="Request changes to the requirements"
          label="What should the Product Manager change?"
          onClose={() => setDialog(null)}
          onSubmit={async (comment) => {
            setDetail(await requestRequirementsChanges(requirementsId, comment));
            setDialog(null);
            setVersion(undefined);
          }}
        />
      )}
    </div>
  );
}

function ApprovalSummary({
  version,
  traceability,
  latest,
}: {
  version: RequirementsVersion;
  traceability: Traceability | null;
  latest: boolean;
}) {
  const stats = version.stats;
  return (
    <section className="panel approval-summary-panel" aria-label="Requirements summary">
      <div className="summary-grid wide">
        <div><span>Version</span><strong>{version.version}{latest ? "" : " (older)"}</strong></div>
        <div><span>Functional</span><strong>{stats.functional_requirements}</strong></div>
        <div><span>Non-functional</span><strong>{stats.non_functional_requirements}</strong></div>
        <div><span>User stories</span><strong>{stats.user_stories}</strong></div>
        <div><span>Acceptance criteria</span><strong>{stats.acceptance_criteria}</strong></div>
        <div><span>Unresolved questions</span><strong>{stats.open_questions}</strong></div>
        <div><span>Unconfirmed assumptions</span><strong>{stats.unconfirmed_assumptions}</strong></div>
        <div>
          <span>Coverage</span>
          <strong className={`coverage ${version.validation.coverage}`}>
            {version.validation.coverage}
            {traceability ? ` (${traceability.objectives_covered}/${traceability.objectives_total})` : ""}
          </strong>
        </div>
      </div>
      {version.validation.errors.length > 0 && (
        <div className="validation errors">
          <strong><XCircle size={13} className="inline-icon" />Validation errors (block approval)</strong>
          <ul>{version.validation.errors.map((item) => <li key={item}>{item}</li>)}</ul>
        </div>
      )}
      {version.validation.warnings.length > 0 && (
        <details className="validation warnings">
          <summary><AlertTriangle size={13} className="inline-icon" />{version.validation.warnings.length} warning(s)</summary>
          <ul>{version.validation.warnings.map((item) => <li key={item}>{item}</li>)}</ul>
        </details>
      )}
      {version.reply && <p className="muted-text pre-wrap">Product Manager: {version.reply}</p>}
    </section>
  );
}

function List({ items }: { items: string[] }) {
  return items.length ? <ul>{items.map((item) => <li key={item}>{item}</li>)}</ul> : <p className="muted-text">—</p>;
}

function SrsView({ doc }: { doc: RequirementsDocument }) {
  return (
    <article className="srs-view">
      <h3>1. Introduction</h3>
      <p><strong>Purpose.</strong> {doc.introduction.purpose || "—"}</p>
      <p><strong>Business context.</strong> {doc.introduction.business_context || "—"}</p>
      <p><strong>Product scope.</strong> {doc.introduction.product_scope || "—"}</p>
      <h3>2. Stakeholders and user roles</h3>
      <table className="task-table compact">
        <thead><tr><th>Stakeholder</th><th>Description</th></tr></thead>
        <tbody>{doc.stakeholders.map((s) => <tr key={s.name}><td>{s.name}</td><td>{s.description}</td></tr>)}</tbody>
      </table>
      <table className="task-table compact">
        <thead><tr><th>Role</th><th>Description</th><th>Permissions</th></tr></thead>
        <tbody>
          {doc.user_roles.map((r) => (
            <tr key={r.role}><td>{r.role}</td><td>{r.description}</td><td>{r.permissions.join("; ")}</td></tr>
          ))}
        </tbody>
      </table>
      <h3>3. Business objectives and capabilities</h3>
      <ul>{doc.business_objectives.map((o) => <li key={o.id}><strong>{o.id}</strong> {o.objective}</li>)}</ul>
      <ul>{doc.capabilities.map((c) => <li key={c.id}><strong>{c.id}</strong> {c.name} <span className="muted-text">→ {c.objective_ids.join(", ")}</span></li>)}</ul>
      <h3>4. Business rules</h3>
      <ul>{doc.business_rules.map((r) => <li key={r.id}><strong>{r.id}</strong> {r.rule}</li>)}</ul>
      <h3>5. Data requirements (business level)</h3>
      <table className="task-table compact">
        <thead><tr><th>Entity</th><th>Description</th><th>Key attributes</th></tr></thead>
        <tbody>
          {doc.data_requirements.map((d) => (
            <tr key={d.entity}><td>{d.entity}</td><td>{d.description}</td><td>{d.key_attributes.join(", ")}</td></tr>
          ))}
        </tbody>
      </table>
      <h3>6. External interactions</h3>
      <List items={doc.external_interactions} />
      <h3>7. Constraints</h3>
      <List items={doc.constraints} />
      <h3>8. Dependencies</h3>
      <List items={doc.dependencies} />
      <h3>9. Risks</h3>
      <table className="task-table compact">
        <thead><tr><th>Risk</th><th>Impact</th><th>Mitigation</th></tr></thead>
        <tbody>{doc.risks.map((r) => <tr key={r.risk}><td>{r.risk}</td><td>{r.impact}</td><td>{r.mitigation}</td></tr>)}</tbody>
      </table>
      <p className="muted-text">
        Functional and non-functional requirements, user stories, workflows, traceability and open items are in the
        other tabs. The full SRS is also written to the project workspace as <code>SRS.md</code>.
      </p>
    </article>
  );
}

function FunctionalTable({ doc }: { doc: RequirementsDocument }) {
  return (
    <div className="table-scroll">
      <table className="task-table req-table">
        <thead>
          <tr><th>ID</th><th>Requirement</th><th>Priority</th><th>Stakeholders</th><th>Acceptance criteria</th><th>Depends on</th><th>Status</th></tr>
        </thead>
        <tbody>
          {doc.functional_requirements.map((fr) => (
            <tr key={fr.id}>
              <td className="mono-small">{fr.id}{fr.capability_id ? <><br />{fr.capability_id}</> : null}</td>
              <td>
                <strong>{fr.title}</strong>
                <p>{fr.description}</p>
                {fr.rationale && <p className="muted-text">Rationale: {fr.rationale}</p>}
              </td>
              <td><span className={`priority-tag ${fr.priority}`}>{fr.priority}</span></td>
              <td>{fr.stakeholders.join(", ") || "—"}</td>
              <td><List items={fr.acceptance_criteria} /></td>
              <td>{fr.dependencies.join(", ") || "—"}</td>
              <td><StatusBadge status={fr.status === "confirmed" ? "completed" : "pending_review"} label={fr.status} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function NfrTable({ doc }: { doc: RequirementsDocument }) {
  return (
    <div className="table-scroll">
      <table className="task-table req-table">
        <thead>
          <tr><th>ID</th><th>Category</th><th>Requirement</th><th>Measure</th><th>Priority</th><th>Status</th></tr>
        </thead>
        <tbody>
          {doc.non_functional_requirements.map((nfr) => (
            <tr key={nfr.id}>
              <td className="mono-small">{nfr.id}</td>
              <td>{nfr.category}</td>
              <td><strong>{nfr.title}</strong><p>{nfr.description}</p><List items={nfr.acceptance_criteria} /></td>
              <td>{nfr.measure || <span className="muted-text">To be confirmed</span>}</td>
              <td><span className={`priority-tag ${nfr.priority}`}>{nfr.priority}</span></td>
              <td><StatusBadge status={nfr.status === "confirmed" ? "completed" : "pending_review"} label={nfr.status} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function StoriesView({ doc }: { doc: RequirementsDocument }) {
  return (
    <div className="story-list">
      {doc.user_stories.map((story) => (
        <article key={story.id} className="story-card">
          <header>
            <span className="mono-small">{story.id}</span>
            <span className="muted-text">{story.requirement_ids.join(", ")}</span>
          </header>
          <p>
            As a <strong>{story.role}</strong>, I want <strong>{story.capability}</strong>, so that{" "}
            <strong>{story.benefit}</strong>.
          </p>
          <ul>
            {story.acceptance_criteria.map((ac) => (
              <li key={ac.id}><span className="mono-small">{ac.id}</span> {ac.text}</li>
            ))}
          </ul>
        </article>
      ))}
    </div>
  );
}

function WorkflowsView({ doc }: { doc: RequirementsDocument }) {
  if (!doc.workflows.length) return <p className="muted-text">No workflows documented.</p>;
  return (
    <div className="story-list">
      {doc.workflows.map((wf) => (
        <article key={wf.id} className="story-card">
          <header><span className="mono-small">{wf.id}</span><strong>{wf.name}</strong></header>
          <p className="muted-text">Actors: {wf.actors.join(", ") || "—"}</p>
          <h5>Main flow</h5>
          <ol>{wf.main_flow.map((step, i) => <li key={`${i}-${step}`}>{step}</li>)}</ol>
          <h5>Alternative flows</h5>
          <List items={wf.alternative_flows} />
          <h5>Exception flows</h5>
          <List items={wf.exception_flows} />
          <h5>Business rules</h5>
          <List items={wf.business_rules} />
        </article>
      ))}
    </div>
  );
}

function TraceabilityView({ trace }: { trace: Traceability }) {
  return (
    <>
      <p>
        Business objectives covered: <strong>{trace.objectives_covered}</strong> of {trace.objectives_total}
        {trace.uncovered_objectives.length ? ` · not covered: ${trace.uncovered_objectives.join(", ")}` : ""}
      </p>
      <div className="table-scroll">
        <table className="task-table req-table">
          <thead>
            <tr><th>Business objective</th><th>Capability</th><th>Requirement</th><th>User stories</th><th>Criteria</th><th>Covered</th></tr>
          </thead>
          <tbody>
            {trace.rows.map((row, index) => (
              <tr key={`${row.objective_id}-${row.requirement_id}-${index}`} className={row.covered ? "" : "uncovered"}>
                <td><span className="mono-small">{row.objective_id}</span> {row.objective}</td>
                <td>{row.capability_id ? <><span className="mono-small">{row.capability_id}</span> {row.capability}</> : "—"}</td>
                <td>{row.requirement_id ? <><span className="mono-small">{row.requirement_id}</span> {row.requirement}</> : "—"}</td>
                <td>{row.story_ids.join(", ") || "—"}</td>
                <td>{row.criteria_count}</td>
                <td>{row.covered ? <CheckCircle2 size={14} className="ok-icon" aria-label="covered" /> : <XCircle size={14} className="bad-icon" aria-label="not covered" />}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {trace.requirements_without_stories.length > 0 && (
        <p className="muted-text">Requirements without user stories: {trace.requirements_without_stories.join(", ")}</p>
      )}
    </>
  );
}

function OpenItemsView({ doc }: { doc: RequirementsDocument }) {
  const confirmed = [...doc.functional_requirements, ...doc.non_functional_requirements].filter((r) => r.status === "confirmed");
  const assumed = [...doc.functional_requirements, ...doc.non_functional_requirements].filter((r) => r.status === "assumption");
  return (
    <div className="open-items">
      <section>
        <h4>Confirmed requirements ({confirmed.length})</h4>
        <p className="muted-text">{confirmed.map((r) => r.id).join(", ") || "—"}</p>
      </section>
      <section>
        <h4>Assumptions requiring confirmation ({doc.assumptions.length + assumed.length})</h4>
        <ul>
          {doc.assumptions.map((a) => <li key={a.id}><span className="mono-small">{a.id}</span> {a.text}</li>)}
          {assumed.map((r) => <li key={r.id}><span className="mono-small">{r.id}</span> {r.title} <span className="muted-text">(requirement marked as assumption)</span></li>)}
        </ul>
      </section>
      <section>
        <h4>Unresolved business decisions ({doc.open_questions.length})</h4>
        <ul>
          {doc.open_questions.map((q) => (
            <li key={q.id}><span className="mono-small">{q.id}</span> {q.question}{q.impact ? <span className="muted-text"> — {q.impact}</span> : null}</li>
          ))}
        </ul>
      </section>
    </div>
  );
}

function VersionsView({ detail, onSelect }: { detail: RequirementsDetail; onSelect: (version: number) => void }) {
  return (
    <div className="table-scroll">
      <table className="task-table req-table">
        <thead>
          <tr><th>Version</th><th>Business plan</th><th>Created</th><th>Feedback</th><th>Changes</th><th>Validation</th></tr>
        </thead>
        <tbody>
          {detail.versions.map((item) => (
            <tr key={item.version}>
              <td>
                <button type="button" className="text-button" onClick={() => onSelect(item.version)}>
                  Version {item.version}
                </button>
                {item.version === detail.requirements.approved_version && <StatusBadge status="approved" />}
              </td>
              <td>v{item.business_plan_version}</td>
              <td>{formatDateTime(item.created_at)}</td>
              <td>{item.feedback || <span className="muted-text">initial</span>}</td>
              <td>
                {item.changes.length ? (
                  <ul className="compact-list">{item.changes.slice(0, 8).map((c, i) => <li key={i}>{c.type} · {c.item}</li>)}</ul>
                ) : (
                  <span className="muted-text">—</span>
                )}
              </td>
              <td>{item.validation.errors.length ? `${item.validation.errors.length} error(s)` : "OK"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {detail.approvals.length > 0 && (
        <>
          <h4>Decisions</h4>
          <ul className="compact-list">
            {detail.approvals.map((a) => (
              <li key={a.approval_id}>
                {formatDateTime(a.created_at)} · version {a.version} · <strong>{a.decision.replace("_", " ")}</strong>
                {a.comment ? ` — “${a.comment}”` : ""}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

function ApproveRequirementsDialog({
  version,
  traceability,
  onClose,
  onApprove,
  onConflict,
}: {
  version: RequirementsVersion;
  traceability: Traceability | null;
  onClose: () => void;
  onApprove: (comment?: string) => Promise<void>;
  onConflict: () => void;
}) {
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const stats = version.stats;

  const approve = async () => {
    setBusy(true);
    setError("");
    try {
      await onApprove(comment.trim() || undefined);
    } catch (err) {
      setError(errorMessage(err, "Unable to approve the requirements."));
      onConflict();
      setBusy(false);
    }
  };

  return (
    <Dialog
      title={`Approve requirements version ${version.version}?`}
      tone="success"
      onClose={busy ? () => undefined : onClose}
      footer={
        <>
          <button type="button" className="secondary-button" onClick={onClose} disabled={busy}>Cancel</button>
          <button type="button" className="success-button" onClick={() => void approve()} disabled={busy}>
            <CheckCircle2 size={15} /> {busy ? "Approving…" : "Approve Requirements"}
          </button>
        </>
      }
    >
      <div className="summary-grid">
        <div><span>Functional</span><strong>{stats.functional_requirements}</strong></div>
        <div><span>Non-functional</span><strong>{stats.non_functional_requirements}</strong></div>
        <div><span>User stories</span><strong>{stats.user_stories}</strong></div>
        <div><span>Acceptance criteria</span><strong>{stats.acceptance_criteria}</strong></div>
        <div><span>Unresolved questions</span><strong>{stats.open_questions}</strong></div>
        <div><span>Unconfirmed assumptions</span><strong>{stats.unconfirmed_assumptions}</strong></div>
      </div>
      <p>
        Coverage: <strong>{version.validation.coverage}</strong>
        {traceability ? ` — ${traceability.objectives_covered} of ${traceability.objectives_total} business objectives` : ""}.
      </p>
      {(stats.open_questions > 0 || stats.unconfirmed_assumptions > 0) && (
        <p className="inline-alert warning">
          <AlertTriangle size={14} /> Open questions and unconfirmed assumptions stay marked as such in the approved
          package; the Solution Architect is told not to treat them as confirmed.
        </p>
      )}
      <p className="muted-text">
        Approving completes the Product Manager task, writes the approved business plan and requirements to the project
        workspace, and lets the <strong>Solution Architect</strong> start automatically. Developer, Code Reviewer and QA
        follow through automatic hand-offs; DevOps stays manual.
      </p>
      <label className="form-field full">
        <span>Approval comment (optional)</span>
        <textarea rows={2} maxLength={2000} value={comment} onChange={(event) => setComment(event.target.value)} />
      </label>
      <InlineError message={error} />
    </Dialog>
  );
}
