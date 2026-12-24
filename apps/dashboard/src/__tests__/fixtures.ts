// Test fixtures shaped like the /api/v1/business responses. Used only by tests;
// the application never reads these.
import type {
  BusinessPlanContent,
  BusinessPlanDetail,
  BusinessWorkflowState,
  RequirementsDetail,
  RequirementsDocument,
  RequirementsVersion,
} from "../api";

export const BP_ID = "a".repeat(32);
export const REQ_ID = "b".repeat(32);

const STEP_KEYS = [
  ["business_intake", "Business intake"],
  ["refinement_in_progress", "Refinement in progress"],
  ["awaiting_business_plan_approval", "Awaiting business plan approval"],
  ["product_manager_working", "Product Manager working"],
  ["requirements_ready", "Requirements ready"],
  ["awaiting_requirements_approval", "Awaiting requirements approval"],
  ["solution_architect_ready", "Solution Architect ready"],
  ["autonomous_engineering_active", "Autonomous engineering active"],
] as const;

export function workflow(stage: (typeof STEP_KEYS)[number][0]): BusinessWorkflowState {
  const index = STEP_KEYS.findIndex(([key]) => key === stage);
  return {
    stage,
    label: STEP_KEYS[index][1],
    error: null,
    steps: STEP_KEYS.map(([key, label], i) => ({
      key,
      label,
      state: i < index ? "done" : i === index ? "current" : "upcoming",
    })),
  };
}

export function planContent(overrides: Partial<BusinessPlanContent["priorities"]> = {}): BusinessPlanContent {
  return {
    title: "Employee Portal",
    business_context: {
      problem_statement: "HR tracks employees in spreadsheets.",
      business_objective: "Give HR one place to manage employees and attendance.",
      expected_value: "Less manual work",
      target_users: ["HR administrators"],
      stakeholders: ["HR"],
    },
    scope: {
      in_scope: ["Employee records", "Attendance"],
      out_of_scope: ["Payroll"],
      workflows: ["Onboard an employee"],
      business_rules: ["Only HR edits records"],
      constraints: [],
    },
    deliverables: {
      capability_groups: [{ name: "Employee management", description: "", features: ["Create employee"] }],
      expected_outcomes: ["HR stops using spreadsheets"],
      delivery_phases: [{ name: "Phase 1", goals: ["Records"] }],
      acceptance_criteria: ["HR can add an employee"],
    },
    assumptions: {
      confirmed: ["Single company"],
      to_confirm: ["Managers view their team only"],
      open_questions: ["Is leave management needed?"],
      risks: ["Data migration"],
      dependencies: [],
    },
    priorities: {
      must_have: ["Employee records", "Attendance"],
      should_have: ["Reporting"],
      could_have: [],
      future_scope: [],
      ...overrides,
    },
  };
}

export function businessDetail(
  options: { status?: "refining" | "approved"; versions?: number; jobStatus?: "idle" | "running" | "failed" } = {},
): BusinessPlanDetail {
  const status = options.status ?? "refining";
  const count = options.versions ?? 2;
  const versions = Array.from({ length: count }, (_, i) => count - i).map((version) => ({
    business_plan_id: BP_ID,
    version,
    plan: version === count ? planContent() : planContent({ should_have: [], must_have: ["Employee records"] }),
    change_summary: version > 1 ? ["Added attendance"] : [],
    changes:
      version > 1
        ? [
            { section: "priorities.must_have", type: "added" as const, item: "Attendance" },
            { section: "priorities", type: "reprioritized" as const, item: "Reporting", before: "could", after: "should" },
          ]
        : [],
    source_message_id: null,
    created_at: "2026-12-24T10:00:00Z",
  }));
  return {
    business_plan: {
      business_plan_id: BP_ID,
      title: "Employee Portal",
      initial_request: "I want an employee management application.",
      status,
      current_version: count,
      approved_version: status === "approved" ? count : null,
      approved_at: status === "approved" ? "2026-12-24T11:00:00Z" : null,
      plan_id: status === "approved" ? BP_ID : null,
      workspace: `business-${BP_ID}`,
      job_status: options.jobStatus ?? "idle",
      job_kind: null,
      job_started_at: null,
      last_error: null,
      created_at: "2026-12-24T09:00:00Z",
      updated_at: "2026-12-24T10:00:00Z",
    },
    messages: [
      { message_id: 1, role: "user", kind: "message", content: "I want an employee management application.", details: {}, created_at: "2026-12-24T09:00:00Z" },
      {
        message_id: 2,
        role: "assistant",
        kind: "questions",
        content: "A few questions first.",
        details: { questions: [{ question: "Who approves leave?", reason: "Defines roles" }] },
        created_at: "2026-12-24T09:01:00Z",
      },
      { message_id: 3, role: "system", kind: "plan_version", content: `Business plan version ${count} created`, details: { version: count, change_count: 2 }, created_at: "2026-12-24T10:00:00Z" },
    ],
    versions,
    approvals: [],
    requirements: status === "approved" ? { requirements_id: REQ_ID, status: "ready", current_version: 1, job_status: "idle" } : null,
    workflow: workflow(status === "approved" ? "awaiting_requirements_approval" : "awaiting_business_plan_approval"),
  };
}

export function requirementsDocument(): RequirementsDocument {
  return {
    introduction: { purpose: "Manage employees", business_context: "HR", product_scope: "Records and attendance" },
    stakeholders: [{ name: "HR", description: "Owns employee data" }],
    user_roles: [{ role: "HR administrator", description: "Manages records", permissions: ["Edit employees"] }],
    business_objectives: [{ id: "OBJ-1", objective: "One place for employee data" }],
    capabilities: [{ id: "CAP-1", name: "Employee management", objective_ids: ["OBJ-1"] }],
    functional_requirements: [
      {
        id: "FR-001",
        title: "Create employee",
        description: "HR can create an employee record.",
        rationale: "Replace spreadsheets",
        priority: "must",
        stakeholders: ["HR"],
        acceptance_criteria: ["Record is saved"],
        dependencies: [],
        capability_id: "CAP-1",
        status: "confirmed",
      },
    ],
    non_functional_requirements: [
      {
        id: "NFR-001",
        category: "Security",
        title: "Restricted editing",
        description: "Only HR edits records.",
        measure: null,
        priority: "must",
        status: "assumption",
        acceptance_criteria: [],
      },
    ],
    user_stories: [
      {
        id: "US-001",
        role: "HR administrator",
        capability: "create an employee",
        benefit: "records are in one place",
        requirement_ids: ["FR-001"],
        acceptance_criteria: [{ id: "AC-001", text: "Given HR, when saving, then the record exists" }],
      },
    ],
    workflows: [],
    business_rules: [{ id: "BR-1", rule: "Only HR edits records" }],
    data_requirements: [],
    external_interactions: [],
    constraints: [],
    dependencies: [],
    risks: [],
    assumptions: [{ id: "AS-1", text: "Managers view their team only" }],
    open_questions: [{ id: "Q-1", question: "Is leave management needed?", impact: "Scope" }],
  };
}

export function requirementsVersion(errors: string[] = []): RequirementsVersion {
  return {
    requirements_id: REQ_ID,
    version: 2,
    business_plan_version: 2,
    document: requirementsDocument(),
    stats: {
      functional_requirements: 1,
      non_functional_requirements: 1,
      user_stories: 1,
      acceptance_criteria: 2,
      open_questions: 1,
      unconfirmed_assumptions: 2,
      workflows: 0,
      business_objectives: 1,
    },
    validation: { errors, warnings: [], coverage: errors.length ? "partial" : "complete" },
    change_summary: [],
    changes: [],
    feedback: null,
    reply: "Here are the requirements.",
    created_at: "2026-12-24T11:30:00Z",
  };
}

export function requirementsDetail(
  options: { errors?: string[]; status?: "ready" | "approved"; scopeChange?: boolean } = {},
): RequirementsDetail {
  const business = businessDetail({ status: "approved" }).business_plan;
  const version = requirementsVersion(options.errors);
  const approved = options.status === "approved";
  return {
    requirements: {
      requirements_id: REQ_ID,
      business_plan_id: BP_ID,
      plan_id: BP_ID,
      pm_task_id: "aaaaaaaa-req",
      architect_task_id: "aaaaaaaa-arch",
      status: options.status ?? "ready",
      current_version: 2,
      approved_version: approved ? 2 : null,
      approved_at: approved ? "2026-12-24T12:00:00Z" : null,
      pending_scope_change: options.scopeChange
        ? { feedback: "Add payroll", explanation: "Payroll is out of scope in the approved plan.", reply: "" }
        : null,
      job_status: "idle",
      job_kind: null,
      job_started_at: null,
      last_error: null,
      created_at: "2026-12-24T11:00:00Z",
      updated_at: "2026-12-24T11:30:00Z",
    },
    business_plan: business,
    approved_business_plan: null,
    version,
    traceability: {
      rows: [
        {
          objective_id: "OBJ-1",
          objective: "One place for employee data",
          capability_id: "CAP-1",
          capability: "Employee management",
          requirement_id: "FR-001",
          requirement: "Create employee",
          story_ids: ["US-001"],
          criteria_count: 1,
          covered: true,
        },
      ],
      objectives_total: 1,
      objectives_covered: 1,
      uncovered_objectives: [],
      requirements_without_stories: [],
    },
    versions: [
      { ...version, document: undefined } as unknown as RequirementsDetail["versions"][number],
      { ...version, version: 1, document: undefined } as unknown as RequirementsDetail["versions"][number],
    ],
    approvals: [],
    pm_task: null,
    architect_task: null,
    workflow: workflow(approved ? "solution_architect_ready" : "awaiting_requirements_approval"),
  };
}

type Handler = (body: unknown, url: URL) => { status?: number; json: unknown };

/** Route-based fetch stub. Records every call for assertions. */
export function stubFetch(routes: Record<string, Handler>) {
  const calls: Array<{ method: string; path: string; body: unknown }> = [];
  const fetchMock = async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input));
    const method = (init?.method || "GET").toUpperCase();
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, path: url.pathname, body });
    const handler = routes[`${method} ${url.pathname}`];
    if (!handler) return new Response(JSON.stringify({ detail: `No stub for ${method} ${url.pathname}` }), { status: 404 });
    const result = handler(body, url);
    return new Response(JSON.stringify(result.json), {
      status: result.status ?? 200,
      headers: { "Content-Type": "application/json" },
    });
  };
  return { fetchMock, calls };
}
