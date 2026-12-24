import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";

import {
  AlertTriangle,
  ArrowRight,
  Briefcase,
  CheckCircle2,
  ClipboardCheck,
  History,
  Loader2,
  MessageSquare,
  Plus,
  RotateCcw,
  Send,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";

import {
  approveBusinessPlan,
  createBusinessPlan,
  errorMessage,
  getBusinessPlan,
  getBusinessPlans,
  requestBusinessChanges,
  retryBusinessPlan,
  sendBusinessMessage,
  type BusinessMessage,
  type BusinessPlanContent,
  type BusinessPlanDetail,
  type BusinessPlanListItem,
  type BusinessPlanVersion,
  type PlanChange,
} from "../api";
import { Dialog, EmptyState, InlineError, LoadingBlock } from "../components/common";
import { StageBadge, WorkflowStepper } from "../components/WorkflowStepper";
import { formatDateTime, useToast } from "../lib/ui";

const MAX_REQUEST = 8000;

const QUICK_ACTIONS = [
  { label: "Add requirement", prefix: "Add requirement: " },
  { label: "Remove requirement", prefix: "Remove requirement: " },
  { label: "Edit scope", prefix: "Scope change: " },
  { label: "Change priorities", prefix: "Priority change: " },
  { label: "Clarify assumption", prefix: "Clarification: " },
];

const BUCKETS: Array<{ key: keyof BusinessPlanContent["priorities"]; label: string; short: string }> = [
  { key: "must_have", label: "Must have", short: "must" },
  { key: "should_have", label: "Should have", short: "should" },
  { key: "could_have", label: "Could have", short: "could" },
  { key: "future_scope", label: "Future scope", short: "future" },
];

export function BusinessPlanning({
  selectedId,
  onSelect,
  onOpenRequirements,
}: {
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  onOpenRequirements: (requirementsId: string) => void;
}) {
  const [items, setItems] = useState<BusinessPlanListItem[] | null>(null);
  const [listError, setListError] = useState("");
  const [creating, setCreating] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const response = await getBusinessPlans();
        if (!cancelled) {
          setItems(response.items);
          setListError("");
        }
      } catch (err) {
        if (!cancelled) setListError(errorMessage(err, "Unable to load business plans."));
      }
    };
    void load();
    const timer = window.setInterval(load, 5000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [refreshKey]);

  const showForm = creating || (!selectedId && items !== null && items.length === 0);

  return (
    <section className="business-layout">
      <aside className="panel business-list" aria-label="Business plans">
        <div className="business-list-head">
          <h3>Business plans</h3>
          <button
            type="button"
            className="primary-button small"
            onClick={() => {
              onSelect(null);
              setCreating(true);
            }}
          >
            <Plus size={13} /> New
          </button>
        </div>
        <InlineError message={listError} />
        {items === null ? (
          <LoadingBlock label="Loading…" />
        ) : !items.length ? (
          <p className="muted-text">No business plans yet.</p>
        ) : (
          <ul className="business-items">
            {items.map((item) => (
              <li key={item.business_plan_id}>
                <button
                  type="button"
                  className={`business-item ${selectedId === item.business_plan_id ? "selected" : ""}`}
                  onClick={() => {
                    setCreating(false);
                    onSelect(item.business_plan_id);
                  }}
                >
                  <strong>{item.title}</strong>
                  <StageBadge workflow={item.workflow} />
                  <span className="mono-small">
                    {item.current_version ? `v${item.current_version}` : "no plan yet"} · {formatDateTime(item.updated_at)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </aside>

      <div className="business-main">
        {showForm ? (
          <NewBusinessPlanForm
            onCreated={(detail) => {
              setCreating(false);
              setRefreshKey((key) => key + 1);
              onSelect(detail.business_plan.business_plan_id);
            }}
            onCancel={items?.length ? () => setCreating(false) : undefined}
          />
        ) : selectedId ? (
          <BusinessPlanDetailView
            key={selectedId}
            businessPlanId={selectedId}
            onChanged={() => setRefreshKey((key) => key + 1)}
            onOpenRequirements={onOpenRequirements}
          />
        ) : (
          <EmptyState icon={Briefcase} title="Select a business plan">
            Or start a new one with <strong>New</strong>.
          </EmptyState>
        )}
      </div>
    </section>
  );
}

function NewBusinessPlanForm({
  onCreated,
  onCancel,
}: {
  onCreated: (detail: BusinessPlanDetail) => void;
  onCancel?: () => void;
}) {
  const notify = useToast();
  const [text, setText] = useState("");
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (text.trim().length < 10) {
      setError("Describe the business need in at least 10 characters.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const detail = await createBusinessPlan(text.trim(), title.trim() || undefined);
      notify("success", "Business planning started. Beta Leonis is reading your request.");
      onCreated(detail);
    } catch (err) {
      setError(errorMessage(err, "Unable to start business planning."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="panel business-intake" onSubmit={(event) => void submit(event)} noValidate>
      <h2>Describe your business need</h2>
      <p className="muted-text">
        Plain language is enough. No programming language, framework, database or architecture is needed: Beta Leonis
        asks business questions, drafts a business plan with you, and the specialist agents decide the technology
        later, after your two approvals.
      </p>
      <label className="form-field full">
        <span className="field-head">
          <span>
            Business requirement <em>required</em>
          </span>
          <small className="char-count">
            {text.length.toLocaleString()} / {MAX_REQUEST.toLocaleString()}
          </small>
        </span>
        <textarea
          rows={6}
          maxLength={MAX_REQUEST}
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder="I want an employee management application where HR can manage employees, departments, attendance and employee reporting."
          aria-invalid={Boolean(error)}
        />
      </label>
      <label className="form-field full">
        <span>Name (optional)</span>
        <input value={title} maxLength={120} onChange={(event) => setTitle(event.target.value)} placeholder="Employee Portal" />
      </label>
      <InlineError message={error} />
      <div className="form-actions">
        {onCancel && (
          <button type="button" className="secondary-button" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
        )}
        <button type="submit" className="primary-button" disabled={busy}>
          <Sparkles size={15} /> {busy ? "Starting…" : "Start business planning"}
        </button>
      </div>
    </form>
  );
}

function BusinessPlanDetailView({
  businessPlanId,
  onChanged,
  onOpenRequirements,
}: {
  businessPlanId: string;
  onChanged: () => void;
  onOpenRequirements: (requirementsId: string) => void;
}) {
  const notify = useToast();
  const [detail, setDetail] = useState<BusinessPlanDetail | null>(null);
  const [error, setError] = useState("");
  const [selectedVersion, setSelectedVersion] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  const [edits, setEdits] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState<"approve" | "changes" | null>(null);
  const [tick, setTick] = useState(0);
  const composer = useRef<HTMLTextAreaElement>(null);

  const working = detail?.business_plan.job_status === "running";
  const pmWorking = detail?.workflow.stage === "product_manager_working";

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const response = await getBusinessPlan(businessPlanId);
        if (!cancelled) {
          setDetail(response);
          setError("");
        }
      } catch (err) {
        if (!cancelled) setError(errorMessage(err, "Unable to load the business plan."));
      }
    };
    void load();
    const timer = window.setInterval(load, working || pmWorking ? 1500 : 6000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [businessPlanId, working, pmWorking, tick]);

  const versions = useMemo(() => detail?.versions ?? [], [detail]);
  const latest = versions[0] ?? null;
  const shown: BusinessPlanVersion | null =
    versions.find((version) => version.version === selectedVersion) ?? latest;
  const isLatest = Boolean(shown && latest && shown.version === latest.version);

  if (!detail) return error ? <InlineError message={error} /> : <LoadingBlock label="Loading business plan…" />;

  const { business_plan: plan, workflow } = detail;
  const approved = plan.status === "approved";
  const canEdit = !approved && !working;
  const canDecide = canEdit && isLatest && plan.status === "refining" && Boolean(latest);

  const reload = () => setTick((value) => value + 1);

  const send = async (body: { message?: string; force_plan?: boolean; edits?: string[] }) => {
    setBusy(true);
    try {
      const response = await sendBusinessMessage(businessPlanId, body);
      setDetail(response);
      setDraft("");
      setEdits([]);
      setSelectedVersion(null);
      onChanged();
    } catch (err) {
      notify("error", errorMessage(err, "Unable to send the message."));
    } finally {
      setBusy(false);
    }
  };

  const addEdit = (edit: string) => setEdits((current) => (current.includes(edit) ? current : [...current, edit]));

  return (
    <div className="business-detail">
      <div className="section-heading spaced">
        <div>
          <h2>{plan.title}</h2>
          <p className="mono-small">
            {plan.business_plan_id} · {plan.current_version ? `latest version ${plan.current_version}` : "no plan yet"}
            {plan.approved_version ? ` · approved version ${plan.approved_version}` : ""}
          </p>
        </div>
        <StageBadge workflow={workflow} />
      </div>

      <WorkflowStepper workflow={workflow} />

      {workflow.error && plan.job_status === "failed" && (
        <div className="inline-alert danger" role="alert">
          <AlertTriangle size={15} />
          <span>{workflow.error}</span>
          <button
            type="button"
            className="secondary-button small"
            onClick={async () => {
              try {
                setDetail(await retryBusinessPlan(businessPlanId));
              } catch (err) {
                notify("error", errorMessage(err, "Unable to retry."));
              }
            }}
          >
            <RotateCcw size={13} /> Retry
          </button>
        </div>
      )}

      {approved && (
        <div className="inline-alert success">
          <CheckCircle2 size={15} />
          <span>
            Business plan version {plan.approved_version} approved {formatDateTime(plan.approved_at)}.{" "}
            {pmWorking
              ? "The Product Manager is writing the software requirements."
              : "The requirements are in the Requirements Review Center."}
          </span>
          {detail.requirements && (
            <button
              type="button"
              className="primary-button small"
              onClick={() => onOpenRequirements(detail.requirements!.requirements_id)}
            >
              <ClipboardCheck size={13} /> Open Requirements Review
            </button>
          )}
        </div>
      )}

      <div className="business-columns">
        <section className="panel conversation" aria-label="Conversation">
          <h3>
            <MessageSquare size={15} className="inline-icon" /> Conversation
          </h3>
          <ol className="message-list">
            {detail.messages.map((message) => (
              <MessageItem key={message.message_id} message={message} onShowVersion={setSelectedVersion} />
            ))}
            {working && (
              <li className="message assistant thinking" aria-live="polite">
                <Loader2 size={14} className="spinning" /> Beta Leonis is thinking…
              </li>
            )}
          </ol>

          {!approved && (
            <form
              className="composer"
              onSubmit={(event) => {
                event.preventDefault();
                if (draft.trim()) void send({ message: draft.trim() });
              }}
            >
              <div className="quick-actions" role="group" aria-label="Quick actions">
                {QUICK_ACTIONS.map((action) => (
                  <button
                    key={action.label}
                    type="button"
                    className="chip-button"
                    disabled={!canEdit}
                    onClick={() => {
                      setDraft((value) => (value ? `${value}\n${action.prefix}` : action.prefix));
                      composer.current?.focus();
                    }}
                  >
                    {action.label}
                  </button>
                ))}
              </div>
              <textarea
                ref={composer}
                rows={3}
                maxLength={MAX_REQUEST}
                value={draft}
                disabled={!canEdit}
                aria-label="Message to Beta Leonis"
                placeholder={
                  latest
                    ? "Answer questions or describe changes: add, remove or clarify business requirements…"
                    : "Answer Beta Leonis's questions or add more business detail…"
                }
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && draft.trim()) {
                    event.preventDefault();
                    void send({ message: draft.trim() });
                  }
                }}
              />
              <div className="composer-actions">
                <small className="muted-text">⌘/Ctrl + Enter to send</small>
                {!latest && (
                  <button
                    type="button"
                    className="secondary-button small"
                    disabled={!canEdit || busy}
                    onClick={() => void send({ message: draft.trim() || undefined, force_plan: true })}
                  >
                    <Sparkles size={13} /> Generate plan now
                  </button>
                )}
                <button type="submit" className="primary-button small" disabled={!canEdit || busy || !draft.trim()}>
                  <Send size={13} /> Send
                </button>
              </div>
            </form>
          )}
        </section>

        <section className="panel plan-preview" aria-label="Business plan">
          {!shown ? (
            <EmptyState icon={Briefcase} title="No plan yet">
              Beta Leonis drafts the business plan once it understands the need. Answer its questions, or choose
              <strong> Generate plan now</strong>.
            </EmptyState>
          ) : (
            <>
              <div className="plan-preview-head">
                <h3>Business plan</h3>
                <label className="inline-select">
                  <History size={13} />
                  <select
                    aria-label="Plan version"
                    value={shown.version}
                    onChange={(event) => setSelectedVersion(Number(event.target.value))}
                  >
                    {versions.map((version) => (
                      <option key={version.version} value={version.version}>
                        Version {version.version}
                        {version.version === plan.approved_version ? " (approved)" : ""}
                        {version.version === latest?.version ? " (latest)" : ""}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              {!isLatest && (
                <p className="inline-alert info">
                  Viewing version {shown.version}. The latest is version {latest?.version}; earlier versions are
                  read-only.
                </p>
              )}

              <ChangesPanel version={shown} />

              <PlanView plan={shown.plan} editable={canEdit && isLatest} onEdit={addEdit} />

              {edits.length > 0 && (
                <div className="staged-edits">
                  <h4>Staged edits</h4>
                  <ul>
                    {edits.map((edit) => (
                      <li key={edit}>
                        <span>{edit}</span>
                        <button
                          type="button"
                          className="icon-button"
                          aria-label={`Remove staged edit ${edit}`}
                          onClick={() => setEdits((current) => current.filter((item) => item !== edit))}
                        >
                          <X size={12} />
                        </button>
                      </li>
                    ))}
                  </ul>
                  <button
                    type="button"
                    className="primary-button small"
                    disabled={!canEdit || busy}
                    onClick={() => void send({ message: draft.trim() || undefined, edits })}
                  >
                    <RotateCcw size={13} /> Regenerate refined plan
                  </button>
                </div>
              )}

              {canDecide && (
                <div className="review-decision-bar">
                  <span className="muted-text">Version {latest!.version} is ready for your decision.</span>
                  <button type="button" className="secondary-button" onClick={() => setDialog("changes")}>
                    Request Further Changes
                  </button>
                  <button type="button" className="success-button" onClick={() => setDialog("approve")}>
                    <CheckCircle2 size={15} /> Approve Business Plan
                  </button>
                </div>
              )}
            </>
          )}
        </section>
      </div>

      {dialog === "approve" && latest && (
        <ApproveBusinessDialog
          version={latest}
          onClose={() => setDialog(null)}
          onApproved={(response) => {
            setDialog(null);
            setDetail(response);
            onChanged();
            notify("success", "Business plan approved. The Product Manager is generating the requirements.");
          }}
          onConflict={reload}
          businessPlanId={businessPlanId}
        />
      )}
      {dialog === "changes" && (
        <ChangesDialog
          onClose={() => setDialog(null)}
          onSubmit={async (comment) => {
            const response = await requestBusinessChanges(businessPlanId, comment);
            setDialog(null);
            setDetail(response);
            onChanged();
          }}
        />
      )}
    </div>
  );
}

function MessageItem({ message, onShowVersion }: { message: BusinessMessage; onShowVersion: (v: number) => void }) {
  if (message.role === "system") {
    return (
      <li className={`message system ${message.kind}`}>
        {message.kind === "plan_version" && message.details.version ? (
          <button type="button" className="text-button" onClick={() => onShowVersion(message.details.version!)}>
            {message.content}
            {message.details.change_count ? ` (${message.details.change_count} changes)` : ""} <ArrowRight size={12} />
          </button>
        ) : (
          <span>{message.content}</span>
        )}
        <time>{formatDateTime(message.created_at)}</time>
      </li>
    );
  }

  return (
    <li className={`message ${message.role}`}>
      <div className="message-meta">
        <strong>{message.role === "user" ? "You" : "Beta Leonis"}</strong>
        {message.kind === "feedback" && <span className="mini-tag">change request</span>}
        <time>{formatDateTime(message.created_at)}</time>
      </div>
      <p className="pre-wrap">{message.content}</p>
      {message.details.questions && message.details.questions.length > 0 && (
        <ol className="question-list">
          {message.details.questions.map((question) => (
            <li key={question.question}>
              <strong>{question.question}</strong>
              {question.reason && <span className="muted-text"> — {question.reason}</span>}
            </li>
          ))}
        </ol>
      )}
      {message.details.change_summary && message.details.change_summary.length > 0 && (
        <ul className="change-summary">
          {message.details.change_summary.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      )}
    </li>
  );
}

function changeText(change: PlanChange) {
  if (change.type === "reprioritized") return `${change.item}: ${change.before} → ${change.after}`;
  if (change.type === "changed") return change.item ?? "updated";
  return `${change.item}${change.after && change.type === "added" ? ` (${change.after})` : ""}`;
}

function ChangesPanel({ version }: { version: BusinessPlanVersion }) {
  if (version.version === 1) {
    return <p className="muted-text small-note">First version — nothing to compare yet.</p>;
  }
  return (
    <details className="changes-panel" open>
      <summary>
        What changed in version {version.version} ({version.changes.length})
      </summary>
      {version.changes.length === 0 ? (
        <p className="muted-text">No structural changes detected.</p>
      ) : (
        <ul>
          {version.changes.map((change, index) => (
            <li key={`${change.section}-${index}`} className={`change ${change.type}`}>
              <span className="change-type">{change.type}</span>
              <span className="change-section">{change.section}</span>
              <span>{changeText(change)}</span>
            </li>
          ))}
        </ul>
      )}
    </details>
  );
}

function ItemList({
  items,
  editable,
  onRemove,
}: {
  items: string[];
  editable?: boolean;
  onRemove?: (item: string) => void;
}) {
  if (!items.length) return <p className="muted-text">—</p>;
  return (
    <ul className="plan-items">
      {items.map((item) => (
        <li key={item}>
          <span>{item}</span>
          {editable && onRemove && (
            <button type="button" className="icon-button danger-icon" title="Remove" aria-label={`Remove ${item}`} onClick={() => onRemove(item)}>
              <Trash2 size={12} />
            </button>
          )}
        </li>
      ))}
    </ul>
  );
}

export function PlanView({
  plan,
  editable = false,
  onEdit,
}: {
  plan: BusinessPlanContent;
  editable?: boolean;
  onEdit?: (edit: string) => void;
}) {
  const remove = (item: string) => onEdit?.(`remove: ${item}`);
  const ctx = plan.business_context;

  return (
    <div className="plan-view">
      <section>
        <h4>Business context</h4>
        <dl className="kv">
          <div><dt>Problem</dt><dd>{ctx.problem_statement || "—"}</dd></div>
          <div><dt>Objective</dt><dd>{ctx.business_objective || "—"}</dd></div>
          <div><dt>Business value</dt><dd>{ctx.expected_value || "—"}</dd></div>
          <div><dt>Target users</dt><dd>{ctx.target_users.join(", ") || "—"}</dd></div>
          <div><dt>Stakeholders</dt><dd>{ctx.stakeholders.join(", ") || "—"}</dd></div>
        </dl>
      </section>

      <section>
        <h4>Scope</h4>
        <div className="two-col">
          <div>
            <h5>In scope</h5>
            <ItemList items={plan.scope.in_scope} editable={editable} onRemove={remove} />
          </div>
          <div>
            <h5>Out of scope</h5>
            <ItemList items={plan.scope.out_of_scope} editable={editable} onRemove={remove} />
          </div>
        </div>
        <h5>Key business workflows</h5>
        <ItemList items={plan.scope.workflows} />
        <h5>Business rules</h5>
        <ItemList items={plan.scope.business_rules} editable={editable} onRemove={remove} />
        <h5>Constraints</h5>
        <ItemList items={plan.scope.constraints} />
      </section>

      <section>
        <h4>Proposed deliverables</h4>
        {plan.deliverables.capability_groups.map((group) => (
          <div key={group.name} className="capability-group">
            <h5>{group.name}</h5>
            {group.description && <p className="muted-text">{group.description}</p>}
            <ItemList items={group.features} />
          </div>
        ))}
        <h5>Expected outcomes</h5>
        <ItemList items={plan.deliverables.expected_outcomes} />
        <h5>Delivery phases</h5>
        {plan.deliverables.delivery_phases.length ? (
          <ol className="plan-items">
            {plan.deliverables.delivery_phases.map((phase) => (
              <li key={phase.name}>
                <span>
                  <strong>{phase.name}</strong> — {phase.goals.join("; ")}
                </span>
              </li>
            ))}
          </ol>
        ) : (
          <p className="muted-text">—</p>
        )}
        <h5>Business acceptance criteria</h5>
        <ItemList items={plan.deliverables.acceptance_criteria} />
      </section>

      <section>
        <h4>Assumptions and questions</h4>
        <div className="two-col">
          <div>
            <h5>Confirmed assumptions</h5>
            <ItemList items={plan.assumptions.confirmed} />
          </div>
          <div>
            <h5>Assumptions to confirm</h5>
            <ul className="plan-items">
              {plan.assumptions.to_confirm.map((item) => (
                <li key={item}>
                  <span>{item}</span>
                  {editable && onEdit && (
                    <button type="button" className="chip-button" onClick={() => onEdit(`confirm assumption: ${item}`)}>
                      Confirm
                    </button>
                  )}
                </li>
              ))}
              {!plan.assumptions.to_confirm.length && <p className="muted-text">—</p>}
            </ul>
          </div>
        </div>
        <h5>Open questions</h5>
        <ItemList items={plan.assumptions.open_questions} />
        <div className="two-col">
          <div>
            <h5>Risks</h5>
            <ItemList items={plan.assumptions.risks} />
          </div>
          <div>
            <h5>Dependencies</h5>
            <ItemList items={plan.assumptions.dependencies} />
          </div>
        </div>
      </section>

      <section>
        <h4>Priorities</h4>
        <div className="priority-grid">
          {BUCKETS.map((bucket) => (
            <div key={bucket.key} className={`priority-col ${bucket.key}`}>
              <h5>{bucket.label}</h5>
              <ul className="plan-items">
                {plan.priorities[bucket.key].map((item) => (
                  <li key={item}>
                    <span>{item}</span>
                    {editable && onEdit && (
                      <span className="item-actions">
                        <select
                          aria-label={`Move ${item}`}
                          value=""
                          onChange={(event) => {
                            if (event.target.value) onEdit(`priority: ${item} -> ${event.target.value}`);
                          }}
                        >
                          <option value="">Move…</option>
                          {BUCKETS.filter((other) => other.key !== bucket.key).map((other) => (
                            <option key={other.key} value={other.short}>
                              {other.label}
                            </option>
                          ))}
                        </select>
                        <button type="button" className="icon-button danger-icon" aria-label={`Remove ${item}`} onClick={() => remove(item)}>
                          <Trash2 size={12} />
                        </button>
                      </span>
                    )}
                  </li>
                ))}
                {!plan.priorities[bucket.key].length && <li className="muted-text">—</li>}
              </ul>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

function ApproveBusinessDialog({
  businessPlanId,
  version,
  onClose,
  onApproved,
  onConflict,
}: {
  businessPlanId: string;
  version: BusinessPlanVersion;
  onClose: () => void;
  onApproved: (detail: BusinessPlanDetail) => void;
  onConflict: () => void;
}) {
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const plan = version.plan;
  const outstanding = plan.assumptions.open_questions.length + plan.assumptions.to_confirm.length;

  const approve = async () => {
    setBusy(true);
    setError("");
    try {
      onApproved(await approveBusinessPlan(businessPlanId, version.version, comment.trim() || undefined));
    } catch (err) {
      setError(errorMessage(err, "Unable to approve the business plan."));
      onConflict();
      setBusy(false);
    }
  };

  return (
    <Dialog
      title={`Approve business plan version ${version.version}?`}
      tone="success"
      onClose={busy ? () => undefined : onClose}
      footer={
        <>
          <button type="button" className="secondary-button" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button type="button" className="success-button" onClick={() => void approve()} disabled={busy}>
            <CheckCircle2 size={15} /> {busy ? "Approving…" : "Approve Business Plan"}
          </button>
        </>
      }
    >
      <div className="approval-summary">
        <p>
          <strong>Objective.</strong> {plan.business_context.business_objective || "—"}
        </p>
        <div className="summary-grid">
          <div><span>In scope</span><strong>{plan.scope.in_scope.length}</strong></div>
          <div><span>Out of scope</span><strong>{plan.scope.out_of_scope.length}</strong></div>
          <div><span>Capabilities</span><strong>{plan.deliverables.capability_groups.length}</strong></div>
          <div><span>Deliverable phases</span><strong>{plan.deliverables.delivery_phases.length}</strong></div>
          <div><span>Must have</span><strong>{plan.priorities.must_have.length}</strong></div>
          <div><span>Business risks</span><strong>{plan.assumptions.risks.length}</strong></div>
        </div>
        <p><strong>Key capabilities.</strong> {plan.deliverables.capability_groups.map((g) => g.name).join(", ") || "—"}</p>
        <p><strong>Major deliverables.</strong> {plan.deliverables.expected_outcomes.join("; ") || "—"}</p>
        <p><strong>Assumptions.</strong> {[...plan.assumptions.confirmed, ...plan.assumptions.to_confirm].join("; ") || "—"}</p>
        <p><strong>Business risks.</strong> {plan.assumptions.risks.join("; ") || "—"}</p>
        <p><strong>Priorities.</strong> Must: {plan.priorities.must_have.join(", ") || "—"}. Should: {plan.priorities.should_have.join(", ") || "—"}.</p>
        {outstanding > 0 && (
          <p className="inline-alert warning">
            <AlertTriangle size={14} /> {plan.assumptions.open_questions.length} open question(s) and{" "}
            {plan.assumptions.to_confirm.length} unconfirmed assumption(s) remain. The Product Manager will carry them
            into the requirements as open items.
          </p>
        )}
        <p className="muted-text">
          Approving creates the engineering plan and starts the <strong>Product Manager</strong>, who writes the software
          requirements for your second review. No architecture or coding starts until you approve the requirements.
        </p>
      </div>
      <label className="form-field full">
        <span>Approval comment (optional)</span>
        <textarea rows={2} maxLength={2000} value={comment} onChange={(event) => setComment(event.target.value)} />
      </label>
      <InlineError message={error} />
    </Dialog>
  );
}

export function ChangesDialog({
  title = "Request further changes",
  label = "What should change?",
  onClose,
  onSubmit,
}: {
  title?: string;
  label?: string;
  onClose: () => void;
  onSubmit: (comment: string) => Promise<void>;
}) {
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const submit = async () => {
    if (comment.trim().length < 5) {
      setError("Describe the change in at least 5 characters.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await onSubmit(comment.trim());
    } catch (err) {
      setError(errorMessage(err, "Unable to send the change request."));
      setBusy(false);
    }
  };

  return (
    <Dialog
      title={title}
      onClose={busy ? () => undefined : onClose}
      footer={
        <>
          <button type="button" className="secondary-button" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button type="button" className="primary-button" onClick={() => void submit()} disabled={busy}>
            <Send size={14} /> {busy ? "Sending…" : "Send change request"}
          </button>
        </>
      }
    >
      <label className="form-field full">
        <span>
          {label} <em>required</em>
        </span>
        <textarea rows={4} maxLength={4000} value={comment} onChange={(event) => setComment(event.target.value)} />
      </label>
      <InlineError message={error} />
    </Dialog>
  );
}
