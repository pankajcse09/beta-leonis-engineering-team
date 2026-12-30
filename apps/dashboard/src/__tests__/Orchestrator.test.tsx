import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { OrchestratorStep } from "../api";
import { ToastProvider } from "../components/common";
import { Orchestrator } from "../pages/Orchestrator";

const reviewStep: OrchestratorStep = {
  owner: "human",
  kind: "review_result",
  message: "t-review reported HIGH risk: SQL injection",
  task_id: "t-review",
  title: "Review code",
  agent_id: "code_reviewer",
  actions: ["accept", "send_back"],
  send_back_targets: [
    { task_id: "t-impl", title: "Implement service" },
    { task_id: "t-review", title: "Review code" },
  ],
  findings: [{ rule: "read_only_agent", message: "A read-only agent changed files: app.py." }],
  observations: [{ kind: "SECURITY", level: "CRITICAL", text: "open admin API", agent_id: "developer" }],
  risk: "HIGH",
  risk_note: "SQL injection",
  needs_acknowledgement: true,
  change: null,
};

function setup(step: OrchestratorStep, canPause = false) {
  const decisions: unknown[] = [];
  const item = {
    plan_id: "p1",
    project_name: "Inventory",
    objective: "Build it",
    step,
    can_pause: canPause,
    tasks: [
      { task_id: "t-impl", title: "Implement service", assigned_agent_id: "developer", status: "completed", attempt_count: 2 },
      { task_id: "t-review", title: "Review code", assigned_agent_id: "code_reviewer", status: "running", attempt_count: 1 },
    ],
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (_url: string, init?: RequestInit) => {
      if (init?.method === "POST") decisions.push(JSON.parse(String(init.body)));
      const body =
        init?.method === "POST"
          ? item
          : {
              waiting_for_you: 1,
              items: [item],
              guardrails: [{ rule: "secrets", title: "No secrets in files", description: "Stops on keys." }],
              max_rework_rounds: 3,
            };
      return new Response(JSON.stringify(body), { status: 200 });
    }),
  );
  const links = { onOpenApproval: vi.fn(), onOpenRequirements: vi.fn(), onOpenQueue: vi.fn() };
  render(
    <ToastProvider>
      <Orchestrator refreshKey={0} onDataChanged={() => undefined} {...links} />
    </ToastProvider>,
  );
  return { decisions, links, user: userEvent.setup() };
}

const button = (name: RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Orchestrator", () => {
  it("shows why a result was stopped and needs confirmation to accept it", async () => {
    const { decisions, user } = setup(reviewStep);
    expect(await screen.findByText(/changed files: app.py/)).toBeTruthy();
    expect(screen.getByText(/SECURITY CRITICAL, for the Software Developer/)).toBeTruthy();
    expect(screen.getByText(/risk rating: HIGH/)).toBeTruthy();
    expect(screen.getByText("No secrets in files")).toBeTruthy();
    expect(button(/Accept result/).disabled).toBe(true);
    await user.click(screen.getByRole("checkbox"));
    await user.click(button(/Accept result/));
    expect(decisions).toEqual([{ task_id: "t-review", action: "accept", comment: "", acknowledge: true }]);
  });

  it("sends work back to the developer with feedback", async () => {
    const { decisions, user } = setup(reviewStep);
    await screen.findByText("Inventory");
    expect(button(/Send back/).disabled).toBe(true);
    await user.type(screen.getByLabelText(/Comment/), "Use bound parameters");
    await user.click(button(/Send back/));
    expect(decisions).toEqual([
      { task_id: "t-review", action: "send_back", comment: "Use bound parameters", target_task_id: "t-impl" },
    ]);
  });

  it("shows exactly what a new approval covers and sends that version", async () => {
    const step: OrchestratorStep = {
      ...reviewStep,
      kind: "requirements_change",
      agent_id: "solution_architect",
      actions: ["approve_change", "reject_change"],
      findings: [],
      observations: [],
      risk: null,
      change: {
        version: 3,
        approved_version: 1,
        request: null,
        files: [{ path: "docs/requirements/requirements.md", status: "changed", diff: "@@ -1 +1 @@\n-old\n+new", truncated: false }],
      },
    };
    const { decisions, user } = setup(step);
    expect(await screen.findByText(/You approved version 1. This would be version 3, proposed by the Solution Architect/)).toBeTruthy();
    expect(screen.getByText("+new").className).toBe("added");
    expect(screen.queryByRole("button", { name: /Accept result/ })).toBeNull();
    expect(button(/Reject and restore/).disabled).toBe(true);
    await user.click(button(/Approve new version/));
    expect(decisions).toEqual([{ task_id: "t-review", action: "approve_change", comment: "", version: 3 }]);
  });

  it("offers only what the step allows", async () => {
    const step = { ...reviewStep, owner: "agent" as const, kind: "working", actions: [], findings: [], observations: [], risk: null };
    const { links, user } = setup(step, true);
    await screen.findByText("Inventory");
    expect(screen.queryByRole("button", { name: /Accept|Send back|Start|Resume/ })).toBeNull();
    expect(button(/Pause/)).toBeTruthy();
    await user.click(button(/Open Execution Queue/));
    expect(links.onOpenQueue).toHaveBeenCalled();
  });
});
