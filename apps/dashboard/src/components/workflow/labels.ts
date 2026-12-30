import type { NodeState } from "../../lib/workflow/graph";

export const STATE_LABELS: Record<NodeState, string> = {
  idle: "Idle",
  queued: "Ready",
  running: "Running",
  checking: "Being checked",
  review: "Needs you",
  completed: "Completed",
  error: "Error",
  cancelled: "Cancelled",
};
