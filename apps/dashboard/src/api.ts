export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ||
  "http://127.0.0.1:8000"
).replace(/\/$/, "");

export const WS_BASE_URL = API_BASE_URL.replace(/^http/, "ws");

export interface TaskCounts {
  awaiting_approval: number;
  approved: number;
  queued: number;
  blocked: number;
  running: number;
  completed: number;
  failed: number;
  cancelled: number;
}

export interface Agent {
  agent_id: string;
  display_name: string;
  role: string;
  mission: string;
  capabilities: string[];
  status: string;
  execution: {
    configured_enabled: boolean;
    manual_execution_available: boolean;
    automatic_dispatch_enabled: boolean;
    execution_mode: string;
    runtime?: string;
    permission_mode?: string | null;
  };
  task_counts: TaskCounts;
  total_tasks: number;
  current_tasks: unknown[];
  recent_tasks: Task[];
  last_activity_at: string | null;
}

export interface MonitorOverview {
  service: string;
  status: string;
  registered_agents: number;
  busy_agents: number;
  idle_agents: number;
  manual_execution_agents: number;
  automatic_execution_enabled: boolean;
  total_tasks: number;
  task_counts: TaskCounts;
  agents: Agent[];
}

export interface Task {
  task_id: string;
  plan_id: string;
  title: string;
  description: string;
  assigned_agent_id: string;
  depends_on: string[];
  risk_level: string;
  status: string;
  requires_approval: boolean;
  attempt_count: number;
  max_attempts: number;
  last_error: string | null;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface ActivityEvent {
  event_id: number;
  plan_id: string;
  task_id: string | null;
  event_type: string;
  from_status: string | null;
  to_status: string | null;
  actor: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface PlanSummaryItem {
  plan_id: string;
  objective: string;
  project_name: string | null;
  status: string;
  execution_status: string;
  decision_comment: string | null;
  created_at: string;
  updated_at: string;
  planning_status: string | null;
  planning_workspace: string | null;
  planning_error: string | null;
  task_count: number;
  status_counts: Record<string, number>;
  risk_counts: Record<string, number>;
  agent_counts: Record<string, number>;
  assigned_agents: string[];
  workflow_mode?: WorkflowMode;
  requirements_state?: RequirementsState;
  requirements_status?: string | null;
  requirements_comment?: string | null;
  requirements_decided_at?: string | null;
  auto_paused_reason?: string | null;
  chain?: ChainSummary | null;
}

export type WorkflowMode = "manual" | "gated_auto" | "business_gated";
export type RequirementsState =
  | "not_applicable"
  | "not_required"
  | "in_progress"
  | "pending_review"
  | "change_proposed"
  | "approved";
export type ChainState =
  | "requirements_in_progress"
  | "awaiting_requirements_approval"
  | "requirements_change"
  | "paused"
  | "running"
  | "manual_devops"
  | "finished";

export interface ChainSummary {
  chain_state: ChainState;
  auto_completed: number;
  auto_total: number;
  devops_open: number;
  running_task_id: string | null;
}

export interface WorkflowStatus extends ChainSummary {
  plan_id: string;
  project_name: string | null;
  objective: string;
  requirements_state: RequirementsState;
  auto_paused_reason: string | null;
}

export interface ResultPreview {
  exists: boolean;
  content: string | null;
  truncated: boolean;
}

export interface RequirementsReview {
  plan: PlanSummaryItem;
  requirements_state: RequirementsState;
  requirements_tasks: Array<{
    task: Task;
    latest_execution: TaskExecution | null;
    result_preview: ResultPreview | null;
  }>;
  held_tasks: number;
  automatic_agents: string[];
  manual_agents: string[];
}

export interface PlanningSession {
  planning_id: string;
  project_name: string | null;
  objective: string;
  project_details: Record<string, string>;
  workspace: string;
  instruction_file: string;
  expected_output_file: string;
  status: string;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface TerminalSession {
  session_id: string;
  kind: "planning" | "execution";
  ref_id: string;
  plan_id: string;
  workspace: string;
  command: string[];
  status: string;
  active: boolean;
  pid: number | null;
  exit_code: number | null;
  created_at: string;
  started_at: string | null;
  ended_at: string | null;
  stop_requested: boolean;
  cols: number;
  rows: number;
}

export interface PlanningStatus extends PlanningSession {
  plan_status: string | null;
  plan_file: { exists: boolean; size: number | null; modified_at: string | null };
  terminal: TerminalSession | null;
  launch_command: string;
}

export interface PrepareResponse {
  planning_id: string;
  objective: string;
  project_name: string | null;
  project_details: Record<string, string>;
  status: string;
  workspace: string;
  instruction_file: string;
  expected_output_file: string;
  launch_command: string;
  message: string;
}

export interface PlanPreview {
  plan_file: { exists: boolean; size: number | null; modified_at: string | null };
  valid: boolean;
  errors: string[];
  tasks: Array<Partial<Task>>;
}

export interface OrchestrationResponse {
  run_id: string;
  objective: string;
  status: string;
  pending_approval: boolean;
  execution_status: string;
  plan: Record<string, unknown> | null;
}

export interface TaskExecution {
  execution_id: string;
  task_id: string;
  plan_id: string;
  agent_id: string;
  attempt: number;
  status: string;
  workspace: string;
  instruction_file: string;
  result_file: string;
  terminal_session_id: string | null;
  exit_code: number | null;
  result_summary: string | null;
  error: string | null;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  finished_at: string | null;
  mode?: "manual" | "auto" | "headless" | null;
}

export interface PlanDetails {
  plan: PlanSummaryItem;
  planning_session: PlanningSession | null;
  planning_workspace: string | null;
  workflow: {
    status: string;
    pending_approval: boolean;
    execution_status: string;
    approval: { approved: boolean; comment: string } | null;
  } | null;
  summary: {
    total: number;
    risk_counts: Record<string, number>;
    status_counts: Record<string, number>;
    agent_counts: Record<string, number>;
    pending_approval: number;
  };
  tasks: Task[];
  executions: TaskExecution[];
}

export interface Eligibility {
  eligible: boolean;
  reasons: string[];
  blocked_by: Array<{ task_id: string; title: string | null; status: string }>;
  agent_registered: boolean;
  requires_acknowledgement: boolean;
  permission_mode: string | null;
  requirements_gate?: string | null;
  automatic?: boolean;
  managed_by?: "requirements_review" | null;
}

export interface QueueItem {
  task: Task;
  plan: { plan_id: string; project_name: string | null; objective: string; workflow_mode?: WorkflowMode | null };
  eligibility: Eligibility;
  latest_execution: TaskExecution | null;
  terminal: TerminalSession | null;
}

export interface ExecutionQueue {
  max_concurrency: number;
  active_sessions: TerminalSession[];
  count: number;
  items: QueueItem[];
  workflows?: WorkflowStatus[];
}

export interface ExecutionDetails {
  task: Task;
  eligibility: Eligibility;
  executions: TaskExecution[];
  terminal: TerminalSession | null;
  result_preview: { exists: boolean; content: string | null; truncated: boolean } | null;
}

export interface ClaudeStatus {
  available: boolean;
  executable: string | null;
  version: string | null;
  auth: {
    checked: boolean;
    logged_in: boolean;
    auth_method: string | null;
    api_provider: string | null;
    subscription_type: string | null;
    first_party_account: boolean;
    error: string | null;
  };
  billing: string;
  child_environment: {
    allowlisted: boolean;
    api_key_variables_removed: boolean;
    server_has_api_key_variables: boolean;
  };
  isolation_notice: string;
  limits: Record<string, number>;
}

export class ApiError extends Error {
  status: number;
  errors: string[];

  constructor(status: number, message: string, errors: string[] = []) {
    super(message);
    this.status = status;
    this.errors = errors;
  }
}

function parseDetail(status: number, body: unknown): ApiError {
  const detail = (body as { detail?: unknown })?.detail;

  if (typeof detail === "string") {
    return new ApiError(status, detail);
  }

  if (Array.isArray(detail)) {
    // FastAPI / Pydantic validation errors.
    const errors = detail.map((item) => {
      const entry = item as { loc?: unknown[]; msg?: string };
      const field = (entry.loc || []).filter((part) => part !== "body").join(".");
      return field ? `${field}: ${entry.msg}` : String(entry.msg);
    });
    return new ApiError(status, errors[0] || "Validation failed", errors);
  }

  if (detail && typeof detail === "object") {
    const structured = detail as { message?: string; errors?: string[] };
    return new ApiError(
      status,
      structured.message || `Beta Leonis API error: ${status}`,
      structured.errors || [],
    );
  }

  return new ApiError(status, `Beta Leonis API error: ${status}`);
}

async function request<T>(
  path: string,
  options: { method?: string; body?: unknown } = {},
): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    method: options.method || "GET",
    headers: options.body === undefined ? undefined : { "Content-Type": "application/json" },
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });

  const body = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw parseDetail(response.status, body);
  }

  return body as T;
}

const post = <T>(path: string, body: unknown = {}) =>
  request<T>(path, { method: "POST", body });

const enc = encodeURIComponent;

// ------------------------------------------------------------------
// Existing monitoring endpoints
// ------------------------------------------------------------------

export function getHealth() {
  return request<{ status: string; service: string }>("/health");
}

export function getMonitor() {
  return request<MonitorOverview>("/api/v1/agents/monitor");
}

export function getAgents() {
  return request<{ count: number; items: Agent[] }>("/api/v1/agents");
}

export function getTasks() {
  return request<{ count: number; items: Task[] }>("/api/v1/tasks?limit=500");
}

export function getActivityEvents(limit = 100, afterEventId?: number) {
  const cursor = afterEventId === undefined ? "" : `&after_event_id=${afterEventId}`;

  return request<{ count: number; items: ActivityEvent[] }>(
    `/api/v1/events?limit=${limit}${cursor}`,
  );
}

/** A plan's audit events, oldest first. Used to replay a run. */
export function getPlanEvents(planId: string) {
  return request<{ count: number; items: ActivityEvent[] }>(
    `/api/v1/orchestration/runs/${enc(planId)}/events?limit=500`,
  );
}

// ------------------------------------------------------------------
// Claude Code
// ------------------------------------------------------------------

export function getClaudeStatus() {
  return request<ClaudeStatus>("/api/v1/claude/status");
}

export function getTerminalSessions() {
  return request<{ items: TerminalSession[] }>("/api/v1/terminal/sessions");
}

export function stopTerminalSession(sessionId: string) {
  return post<TerminalSession>(`/api/v1/terminal/sessions/${enc(sessionId)}/stop`);
}

export function terminalStreamUrl(sessionId: string) {
  return `${WS_BASE_URL}/api/v1/terminal/sessions/${enc(sessionId)}/stream`;
}

// ------------------------------------------------------------------
// Planning
// ------------------------------------------------------------------

export interface PlanBuilderInput {
  objective: string;
  project_name?: string;
  technology_stack?: string;
  programming_language?: string;
  framework?: string;
  database?: string;
  architecture_requirements?: string;
  testing_requirements?: string;
  deployment_requirements?: string;
  additional_constraints?: string;
}

export function preparePlan(input: PlanBuilderInput) {
  return post<PrepareResponse>("/api/v1/orchestration/plans/prepare", input);
}

export function getPlanningStatus(planningId: string) {
  return request<PlanningStatus>(`/api/v1/orchestration/planning/${enc(planningId)}`);
}

export function getPlanPreview(planningId: string) {
  return request<PlanPreview>(`/api/v1/orchestration/planning/${enc(planningId)}/preview`);
}

export function startPlanningSession(planningId: string) {
  return post<TerminalSession>(`/api/v1/orchestration/planning/${enc(planningId)}/session`);
}

export function importPlan(planningId: string, objective?: string) {
  return post<OrchestrationResponse>("/api/v1/orchestration/plans/import", {
    planning_id: planningId,
    ...(objective ? { objective } : {}),
  });
}

// ------------------------------------------------------------------
// Plans & approval
// ------------------------------------------------------------------

export function getPlans() {
  return request<{ count: number; items: PlanSummaryItem[] }>("/api/v1/orchestration/plans");
}

export function getPlanDetails(planId: string) {
  return request<PlanDetails>(`/api/v1/orchestration/plans/${enc(planId)}`);
}

export function approvePlan(runId: string, comment: string) {
  return post<OrchestrationResponse>(`/api/v1/orchestration/runs/${enc(runId)}/approve`, {
    comment: comment || null,
  });
}

export function rejectPlan(runId: string, comment: string) {
  return post<OrchestrationResponse>(`/api/v1/orchestration/runs/${enc(runId)}/reject`, {
    comment,
  });
}

// ------------------------------------------------------------------
// Execution
// ------------------------------------------------------------------

export function getExecutionQueue() {
  return request<ExecutionQueue>("/api/v1/execution/queue");
}

export function getExecutionDetails(taskId: string) {
  return request<ExecutionDetails>(`/api/v1/tasks/${enc(taskId)}/executions`);
}

export function prepareExecution(taskId: string, acknowledgeSensitive: boolean) {
  return post<TaskExecution>(`/api/v1/tasks/${enc(taskId)}/execution/prepare`, {
    acknowledge_sensitive: acknowledgeSensitive,
  });
}

export function startExecution(taskId: string) {
  return post<TerminalSession>(`/api/v1/tasks/${enc(taskId)}/execution/start`);
}

export function submitExecution(taskId: string, resultSummary: string) {
  return post<{ task: Task; unlocked_tasks: string[] }>(
    `/api/v1/tasks/${enc(taskId)}/execution/submit`,
    { result_summary: resultSummary },
  );
}

export function failExecution(taskId: string, reason: string) {
  return post<{ task: Task }>(`/api/v1/tasks/${enc(taskId)}/execution/fail`, { reason });
}

export function cancelExecution(taskId: string, reason: string) {
  return post<{ task: Task }>(`/api/v1/tasks/${enc(taskId)}/execution/cancel`, { reason });
}

export function retryTask(taskId: string) {
  return post<{ task: Task }>(`/api/v1/tasks/${enc(taskId)}/retry`);
}

// ------------------------------------------------------------------
// Requirements approval and automatic chain (gated workflow)
// ------------------------------------------------------------------

export function getRequirementsReview(planId: string) {
  return request<RequirementsReview>(`/api/v1/orchestration/plans/${enc(planId)}/requirements`);
}

export function approveRequirements(planId: string, comment: string) {
  return post<{ plan: PlanSummaryItem }>(`/api/v1/orchestration/plans/${enc(planId)}/requirements/approve`, {
    comment: comment || null,
  });
}

export function requestRequirementChanges(planId: string, reason: string) {
  return post<{ plan: PlanSummaryItem }>(
    `/api/v1/orchestration/plans/${enc(planId)}/requirements/request-changes`,
    { reason },
  );
}

export function pauseAutoChain(planId: string, reason?: string) {
  return post<{ plan: PlanSummaryItem }>(`/api/v1/orchestration/plans/${enc(planId)}/auto-chain/pause`, {
    reason: reason || null,
  });
}

export function resumeAutoChain(planId: string) {
  return post<{ plan: PlanSummaryItem }>(`/api/v1/orchestration/plans/${enc(planId)}/auto-chain/resume`);
}

export function errorMessage(err: unknown, fallback = "Request failed."): string {
  if (err instanceof ApiError) {
    return err.errors.length > 1 ? `${err.message} (${err.errors.length} issues)` : err.message;
  }
  return err instanceof Error ? err.message : fallback;
}

export interface DeletePlanResult {
  plan_id: string;
  deleted: { tasks: number; task_executions: number; task_events: number };
}

/** Permanently delete a plan from Beta Leonis. Workspace files on disk are kept. */
export function deletePlan(planId: string) {
  return request<DeletePlanResult>(`/api/v1/orchestration/plans/${enc(planId)}`, { method: "DELETE" });
}

// ------------------------------------------------------------------
// Business Planning and Requirements Review (business-first workflow)
// ------------------------------------------------------------------

export type WorkflowStageKey =
  | "business_intake"
  | "refinement_in_progress"
  | "awaiting_business_plan_approval"
  | "product_manager_working"
  | "requirements_ready"
  | "awaiting_requirements_approval"
  | "solution_architect_ready"
  | "autonomous_engineering_active"
  | "completed";

export interface WorkflowStep {
  key: WorkflowStageKey;
  label: string;
  state: "done" | "current" | "upcoming";
}

export interface BusinessWorkflowState {
  stage: WorkflowStageKey;
  label: string;
  steps: WorkflowStep[];
  error: string | null;
}

export type JobStatus = "idle" | "running" | "failed";

export interface BusinessPlanRecord {
  business_plan_id: string;
  title: string;
  initial_request: string;
  status: "intake" | "refining" | "approved";
  current_version: number | null;
  approved_version: number | null;
  approved_at: string | null;
  plan_id: string | null;
  workspace: string;
  job_status: JobStatus;
  job_kind: string | null;
  job_started_at: string | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface BusinessPlanListItem extends BusinessPlanRecord {
  requirements_id: string | null;
  workflow: BusinessWorkflowState;
}

export interface ClarifyingQuestion {
  question: string;
  reason: string;
}

export interface BusinessMessage {
  message_id: number;
  role: "user" | "assistant" | "system";
  kind: "message" | "feedback" | "questions" | "plan_version" | "decision" | "error";
  content: string;
  details: {
    questions?: ClarifyingQuestion[];
    change_summary?: string[];
    edits?: string[];
    version?: number;
    change_count?: number;
    decision?: string;
    comment?: string | null;
  };
  created_at: string;
}

export interface BusinessPlanContent {
  title: string;
  business_context: {
    problem_statement: string;
    business_objective: string;
    expected_value: string;
    target_users: string[];
    stakeholders: string[];
  };
  scope: {
    in_scope: string[];
    out_of_scope: string[];
    workflows: string[];
    business_rules: string[];
    constraints: string[];
  };
  deliverables: {
    capability_groups: Array<{ name: string; description: string; features: string[] }>;
    expected_outcomes: string[];
    delivery_phases: Array<{ name: string; goals: string[] }>;
    acceptance_criteria: string[];
  };
  assumptions: {
    confirmed: string[];
    to_confirm: string[];
    open_questions: string[];
    risks: string[];
    dependencies: string[];
  };
  priorities: {
    must_have: string[];
    should_have: string[];
    could_have: string[];
    future_scope: string[];
  };
}

export interface PlanChange {
  section: string;
  type: "added" | "removed" | "changed" | "reprioritized";
  item?: string;
  before?: string;
  after?: string;
}

export interface BusinessPlanVersion {
  business_plan_id: string;
  version: number;
  plan: BusinessPlanContent;
  change_summary: string[];
  changes: PlanChange[];
  source_message_id: number | null;
  created_at: string;
}

export interface Decision {
  approval_id: string;
  version: number;
  decision: "approved" | "changes_requested" | "approval_failed";
  comment: string | null;
  actor: string;
  created_at: string;
}

export interface BusinessPlanDetail {
  business_plan: BusinessPlanRecord;
  messages: BusinessMessage[];
  versions: BusinessPlanVersion[];
  approvals: Array<Decision & { plan?: BusinessPlanContent | null }>;
  requirements: {
    requirements_id: string;
    status: string;
    current_version: number | null;
    job_status: JobStatus;
  } | null;
  workflow: BusinessWorkflowState;
}

export type ReqPriority = "must" | "should" | "could" | "wont";
export type ReqStatus = "confirmed" | "assumption";

export interface FunctionalRequirement {
  id: string;
  title: string;
  description: string;
  rationale: string;
  priority: ReqPriority;
  stakeholders: string[];
  acceptance_criteria: string[];
  dependencies: string[];
  capability_id: string | null;
  status: ReqStatus;
}

export interface NonFunctionalRequirement {
  id: string;
  category: string;
  title: string;
  description: string;
  measure: string | null;
  priority: ReqPriority;
  status: ReqStatus;
  acceptance_criteria: string[];
}

export interface UserStory {
  id: string;
  role: string;
  capability: string;
  benefit: string;
  requirement_ids: string[];
  acceptance_criteria: Array<{ id: string; text: string }>;
}

export interface RequirementsDocument {
  introduction: { purpose: string; business_context: string; product_scope: string };
  stakeholders: Array<{ name: string; description: string }>;
  user_roles: Array<{ role: string; description: string; permissions: string[] }>;
  business_objectives: Array<{ id: string; objective: string }>;
  capabilities: Array<{ id: string; name: string; objective_ids: string[] }>;
  functional_requirements: FunctionalRequirement[];
  non_functional_requirements: NonFunctionalRequirement[];
  user_stories: UserStory[];
  workflows: Array<{
    id: string;
    name: string;
    actors: string[];
    main_flow: string[];
    alternative_flows: string[];
    exception_flows: string[];
    business_rules: string[];
  }>;
  business_rules: Array<{ id: string; rule: string }>;
  data_requirements: Array<{ entity: string; description: string; key_attributes: string[] }>;
  external_interactions: string[];
  constraints: string[];
  dependencies: string[];
  risks: Array<{ risk: string; impact: string; mitigation: string }>;
  assumptions: Array<{ id: string; text: string }>;
  open_questions: Array<{ id: string; question: string; impact: string }>;
}

export interface RequirementsStats {
  functional_requirements: number;
  non_functional_requirements: number;
  user_stories: number;
  acceptance_criteria: number;
  open_questions: number;
  unconfirmed_assumptions: number;
  workflows: number;
  business_objectives: number;
}

export interface RequirementsValidation {
  errors: string[];
  warnings: string[];
  coverage: "complete" | "partial" | "none";
}

export interface RequirementsVersionSummary {
  requirements_id: string;
  version: number;
  business_plan_version: number;
  stats: RequirementsStats;
  validation: RequirementsValidation;
  change_summary: string[];
  changes: PlanChange[];
  feedback: string | null;
  reply: string | null;
  created_at: string;
}

export interface RequirementsVersion extends RequirementsVersionSummary {
  document: RequirementsDocument;
}

export interface TraceabilityRow {
  objective_id: string;
  objective: string;
  capability_id: string | null;
  capability: string | null;
  requirement_id: string | null;
  requirement: string | null;
  story_ids: string[];
  criteria_count: number;
  covered: boolean;
}

export interface Traceability {
  rows: TraceabilityRow[];
  objectives_total: number;
  objectives_covered: number;
  uncovered_objectives: string[];
  requirements_without_stories: string[];
}

export interface RequirementsRecord {
  requirements_id: string;
  business_plan_id: string;
  plan_id: string;
  pm_task_id: string;
  architect_task_id: string | null;
  status: "generating" | "ready" | "approved";
  current_version: number | null;
  approved_version: number | null;
  approved_at: string | null;
  pending_scope_change: { feedback: string; explanation: string; reply: string } | null;
  job_status: JobStatus;
  job_kind: string | null;
  job_started_at: string | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface RequirementsListItem extends RequirementsRecord {
  title: string;
  stats: RequirementsStats | null;
  workflow: BusinessWorkflowState;
}

export interface RequirementsDetail {
  requirements: RequirementsRecord;
  business_plan: BusinessPlanRecord;
  approved_business_plan: BusinessPlanVersion | null;
  version: RequirementsVersion | null;
  traceability: Traceability | null;
  versions: RequirementsVersionSummary[];
  approvals: Array<Decision & { artifacts?: Record<string, unknown> }>;
  pm_task: Task | null;
  architect_task: Task | null;
  workflow: BusinessWorkflowState;
}

const BUSINESS = "/api/v1/business";

export function getBusinessPlans() {
  return request<{ items: BusinessPlanListItem[] }>(`${BUSINESS}/plans`);
}

export function createBusinessPlan(requestText: string, title?: string) {
  return post<BusinessPlanDetail>(`${BUSINESS}/plans`, { request: requestText, title: title || null });
}

export function getBusinessPlan(id: string) {
  return request<BusinessPlanDetail>(`${BUSINESS}/plans/${enc(id)}`);
}

export function sendBusinessMessage(id: string, body: { message?: string; force_plan?: boolean; edits?: string[] }) {
  return post<BusinessPlanDetail>(`${BUSINESS}/plans/${enc(id)}/messages`, body);
}

export function requestBusinessChanges(id: string, comment: string) {
  return post<BusinessPlanDetail>(`${BUSINESS}/plans/${enc(id)}/request-changes`, { comment });
}

export function approveBusinessPlan(id: string, version: number, comment?: string) {
  return post<BusinessPlanDetail>(`${BUSINESS}/plans/${enc(id)}/approve`, { version, comment: comment || null });
}

export function retryBusinessPlan(id: string) {
  return post<BusinessPlanDetail>(`${BUSINESS}/plans/${enc(id)}/retry`);
}

export function getRequirementsList() {
  return request<{ items: RequirementsListItem[] }>(`${BUSINESS}/requirements`);
}

export function getRequirements(id: string, version?: number) {
  return request<RequirementsDetail>(`${BUSINESS}/requirements/${enc(id)}${version ? `?version=${version}` : ""}`);
}

export function sendRequirementsFeedback(id: string, feedback: string) {
  return post<RequirementsDetail>(`${BUSINESS}/requirements/${enc(id)}/feedback`, { feedback });
}

export function requestRequirementsChanges(id: string, comment: string) {
  return post<RequirementsDetail>(`${BUSINESS}/requirements/${enc(id)}/request-changes`, { comment });
}

export function approveRequirementsVersion(id: string, version: number, comment?: string) {
  return post<RequirementsDetail>(`${BUSINESS}/requirements/${enc(id)}/approve`, { version, comment: comment || null });
}

export function retryRequirements(id: string) {
  return post<RequirementsDetail>(`${BUSINESS}/requirements/${enc(id)}/retry`);
}

export function acceptScopeChange(id: string) {
  return post<RequirementsDetail>(`${BUSINESS}/requirements/${enc(id)}/scope-change/accept`);
}

export function dismissScopeChange(id: string) {
  return post<RequirementsDetail>(`${BUSINESS}/requirements/${enc(id)}/scope-change/dismiss`);
}

// ------------------------------------------------------------------
// Orchestrator
// ------------------------------------------------------------------

export type OrchestratorAction =
  | "start"
  | "accept"
  | "send_back"
  | "pause"
  | "resume"
  | "approve_change"
  | "reject_change";

/** A change to the approved requirements that waits for a new approval. */
export interface RequirementsChange {
  version: number;
  approved_version: number;
  request: string | null;
  files: Array<{ path: string; status: "added" | "changed" | "deleted"; diff: string; truncated: boolean }>;
}

export interface OrchestratorStep {
  owner: "human" | "agent" | "done";
  kind: string;
  message: string;
  task_id: string | null;
  title: string | null;
  agent_id: string | null;
  actions: OrchestratorAction[];
  send_back_targets?: Array<{ task_id: string; title: string }>;
  findings: Array<{ rule: string; message: string }>;
  observations: Array<{ kind: string; level: string; text: string; agent_id: string }>;
  risk: string | null;
  risk_note: string;
  needs_acknowledgement: boolean;
  change: RequirementsChange | null;
}

export interface OrchestratorItem {
  plan_id: string;
  project_name: string | null;
  objective: string;
  step: OrchestratorStep;
  tasks: Array<Pick<Task, "task_id" | "title" | "assigned_agent_id" | "status" | "attempt_count">>;
  can_pause: boolean;
}

export interface OrchestratorOverview {
  waiting_for_you: number;
  items: OrchestratorItem[];
  guardrails: Array<{ rule: string; title: string; description: string }>;
  max_rework_rounds: number;
}

export interface OrchestratorDecision {
  action: OrchestratorAction;
  task_id?: string | null;
  comment?: string;
  target_task_id?: string;
  acknowledge?: boolean;
  version?: number;
}

export function getOrchestrator() {
  return request<OrchestratorOverview>("/api/v1/orchestrator");
}

export function decideOrchestrator(planId: string, decision: OrchestratorDecision) {
  return post<OrchestratorItem>(`/api/v1/orchestrator/plans/${enc(planId)}/decisions`, decision);
}
