import { createContext, useContext } from "react";

import type { PlanSummaryItem, Task } from "../api";

import {
  Bot,
  ClipboardList,
  CodeXml,
  Container,
  DraftingCompass,
  FlaskConical,
  ScanSearch,
} from "lucide-react";

export const AGENT_NAMES: Record<string, string> = {
  product_manager: "Product Manager",
  solution_architect: "Solution Architect",
  developer: "Software Developer",
  code_reviewer: "Code Reviewer",
  qa_engineer: "QA Engineer",
  devops_engineer: "DevOps Engineer",
};

export const AGENT_ICONS: Record<string, typeof Bot> = {
  product_manager: ClipboardList,
  solution_architect: DraftingCompass,
  developer: CodeXml,
  code_reviewer: ScanSearch,
  qa_engineer: FlaskConical,
  devops_engineer: Container,
};

export const RISK_LEVELS = ["low", "medium", "high", "critical"] as const;

export function agentName(agentId: string) {
  return AGENT_NAMES[agentId] || agentId.replaceAll("_", " ");
}

export function humanize(value: string | null | undefined) {
  return (value || "").replaceAll("_", " ");
}

export function formatDateTime(value: string | null | undefined) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

export function shortId(value: string, length = 8) {
  return value.length > length ? value.slice(0, length) : value;
}

export function planTitle(plan: { project_name?: string | null; objective: string }) {
  if (plan.project_name) return plan.project_name;
  return plan.objective.length > 70 ? `${plan.objective.slice(0, 70)}…` : plan.objective;
}


export type ToastTone = "success" | "error" | "info";

export const ToastContext = createContext<(tone: ToastTone, message: string) => void>(() => {});

export function useToast() {
  return useContext(ToastContext);
}

export function blockedExplanation(task: Task, tasksById: Map<string, Task>): string | null {
  if (task.status !== "blocked" && task.status !== "queued" && task.status !== "awaiting_approval") {
    return null;
  }

  const pending = task.depends_on
    .map((id) => tasksById.get(id))
    .filter((dep): dep is Task => !dep || dep.status !== "completed")
    .map((dep) => (dep ? `${dep.title} (${humanize(dep.status)})` : "an unknown task"));

  if (task.status === "awaiting_approval") {
    return "Waiting for the plan to be approved in the Approval Center.";
  }

  if (!pending.length) return null;

  return `Blocked until ${pending.length === 1 ? "this dependency is" : "these dependencies are"} completed: ${pending.join(", ")}.`;
}


// Human-readable labels for persisted event types.
export const EVENT_LABELS: Record<string, string> = {
  business_plan_approved: "Business plan approved",
  business_plan_reopened: "Business plan reopened",
  requirements_generation_started: "Product Manager started requirements",
  requirements_version_ready: "Requirements ready for review",
  requirements_scope_change_proposed: "Scope change needs business approval",
  requirements_generation_failed: "Requirements generation failed",
  planning_prepared: "Plan created",
  planning_session_started: "Planning session started",
  claude_connected: "Claude Code connected",
  planning_session_ended: "Planning session ended",
  plan_generated: "Plan generated",
  plan_import_failed: "Plan import failed",
  plan_imported: "Plan imported",
  planning_completed: "Planning completed",
  plan_import_reverted: "Plan import reverted",
  plan_created: "Plan created",
  task_created: "Task created",
  plan_approved: "Plan approved",
  plan_rejected: "Plan rejected",
  approval_decision: "Approval decision",
  dependency_satisfied: "Task queued (dependencies met)",
  task_execution_prepared: "Task execution prepared",
  task_execution_started: "Task execution started",
  task_execution_resumed: "Task execution resumed",
  task_claimed: "Task claimed",
  claude_task_session_ended: "Claude Code task session ended",
  task_result_submitted: "Task result submitted",
  task_completed: "Task completed",
  task_failed: "Task failed",
  task_cancelled: "Task cancelled",
  task_retry_queued: "Task retry queued",
  task_execution_discarded: "Prepared execution discarded",
  requirements_approved: "Requirements approved",
  requirements_changes_requested: "Requirement changes requested",
  requirements_task_reopened: "Requirements task reopened",
  dependency_reopened: "Task held again (dependency reopened)",
  auto_task_dispatched: "Orchestrator started the task",
  auto_chain_paused: "Orchestrator stopped for you",
  auto_chain_resumed: "Orchestrator resumed",
  guardrails_passed: "Security gate passed",
  guardrails_stopped: "Security gate stopped the task",
  guardrails_accepted: "Security finding accepted by you",
  observation_routed: "Finding routed to the responsible agent",
  requirements_change_proposed: "Requirements changed, approval withdrawn",
  requirements_change_approved: "New requirements version approved",
  requirements_change_rejected: "Change rejected, approved version restored",
  task_reopened: "Task runs again for the new requirements",
  task_sent_back: "Task sent back for changes",
};

export const CHAIN_LABELS: Record<string, string> = {
  requirements_in_progress: "Product Manager working",
  awaiting_requirements_approval: "Waiting for requirements approval",
  requirements_change: "Requirements changed, approval needed",
  paused: "Paused",
  running: "Running automatically",
  manual_devops: "Waiting for manual DevOps tasks",
  finished: "Finished",
};

export const CHAIN_TONES: Record<string, string> = {
  requirements_in_progress: "queued",
  awaiting_requirements_approval: "awaiting-approval",
  requirements_change: "awaiting-approval",
  paused: "failed",
  running: "running",
  manual_devops: "blocked",
  finished: "completed",
};

export const EVENT_TONES: Record<string, string> = {
  business_plan_approved: "completed",
  requirements_version_ready: "awaiting-approval",
  requirements_scope_change_proposed: "awaiting-approval",
  requirements_generation_failed: "failed",
  business_plan_reopened: "blocked",
  plan_approved: "completed",
  task_completed: "completed",
  planning_completed: "completed",
  plan_generated: "completed",
  task_failed: "failed",
  plan_import_failed: "failed",
  plan_rejected: "cancelled",
  task_cancelled: "cancelled",
  claude_connected: "running",
  task_execution_started: "running",
  requirements_approved: "completed",
  requirements_changes_requested: "cancelled",
  auto_task_dispatched: "running",
  auto_chain_paused: "failed",
  auto_chain_resumed: "running",
};

// Details shown in the feed; long or internal fields are omitted.
export const DETAIL_KEYS = [
  "version",
  "business_plan_version",
  "functional_requirements",
  "user_stories",
  "project_name",
  "planning_status",
  "task_count",
  "comment",
  "assigned_agent",
  "agent",
  "attempt",
  "exit_code",
  "result_file_present",
  "reason",
  "error",
  "result_summary",
  "acknowledged_by",
  "mode",
  "workflow_mode",
];

export function eventLabel(eventType: string) {
  return EVENT_LABELS[eventType] || humanize(eventType);
}


export function approvalLabel(plan: PlanSummaryItem) {
  if (plan.status === "draft") return "not imported";
  if (plan.status === "awaiting_approval") return "pending";
  return plan.status;
}

