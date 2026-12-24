import { Check } from "lucide-react";

import type { BusinessWorkflowState } from "../api";

/** Business-first workflow progress. Every state comes from the backend. */
export function WorkflowStepper({ workflow }: { workflow: BusinessWorkflowState }) {
  return (
    <ol className="workflow-stepper" aria-label={`Workflow stage: ${workflow.label}`}>
      {workflow.steps.map((step, index) => (
        <li
          key={step.key}
          className={`workflow-step ${step.state}`}
          aria-current={step.state === "current" ? "step" : undefined}
        >
          <span className="workflow-step-marker">{step.state === "done" ? <Check size={11} /> : index + 1}</span>
          <span className="workflow-step-label">{step.label}</span>
        </li>
      ))}
    </ol>
  );
}

export function StageBadge({ workflow }: { workflow: BusinessWorkflowState }) {
  return <span className={`stage-badge stage-${workflow.stage}`}>{workflow.label}</span>;
}
