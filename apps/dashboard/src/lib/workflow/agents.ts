import { AGENT_ICONS } from "../ui";
import { BrainCircuit, type LucideIcon } from "lucide-react";

export interface AgentProfile {
  icon: LucideIcon;
  /** Icon colour on the dark canvas. */
  tint: string;
  inputs: string[];
  outputs: string[];
}

/**
 * Inputs and outputs per agent. Outputs mirror `deliverables` in
 * agents/cli_policies.py; update both together.
 */
export const AGENT_PROFILES: Record<string, AgentProfile> = {
  planner: {
    icon: BrainCircuit,
    tint: "#c4b5fd",
    inputs: ["Your business need or project objective"],
    outputs: ["A task plan with an agent, dependencies and risk level per task"],
  },
  product_manager: {
    icon: AGENT_ICONS.product_manager,
    tint: "#fcd34d",
    inputs: ["Approved plan"],
    outputs: ["Requirements", "User stories", "Acceptance criteria", "Assumptions and open questions"],
  },
  solution_architect: {
    icon: AGENT_ICONS.solution_architect,
    tint: "#5eead4",
    inputs: ["Approved requirements"],
    outputs: ["Architecture", "Data model", "API contracts", "Decision records", "Security design"],
  },
  developer: {
    icon: AGENT_ICONS.developer,
    tint: "#93c5fd",
    inputs: ["Requirements", "Architecture documents"],
    outputs: ["Application source code", "Unit tests", "README and developer docs"],
  },
  code_reviewer: {
    icon: AGENT_ICONS.code_reviewer,
    tint: "#f0abfc",
    inputs: ["Source code from the developer (read-only)"],
    outputs: ["Findings with their cause, for the Orchestrator to route", "OWASP Top 10 checklist", "Risk rating"],
  },
  qa_engineer: {
    icon: AGENT_ICONS.qa_engineer,
    tint: "#86efac",
    inputs: ["Source code from the developer", "Acceptance criteria"],
    outputs: ["Test plan", "Automated tests", "Test execution report", "Findings with their cause"],
  },
  devops_engineer: {
    icon: AGENT_ICONS.devops_engineer,
    tint: "#7dd3fc",
    inputs: ["Review findings", "QA results"],
    outputs: ["Build configuration", "Dockerfile and compose file", "CI/CD workflow files", "Deployment guide"],
  },
};
