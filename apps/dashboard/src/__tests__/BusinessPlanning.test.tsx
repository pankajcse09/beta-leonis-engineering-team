import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ToastProvider } from "../components/common";
import { BusinessPlanning } from "../pages/BusinessPlanning";
import { BP_ID, businessDetail, REQ_ID, stubFetch } from "./fixtures";

const BASE = "/api/v1/business";

function setup(routes: Parameters<typeof stubFetch>[0], props: Partial<Parameters<typeof BusinessPlanning>[0]> = {}) {
  const stub = stubFetch({
    [`GET ${BASE}/plans`]: () => ({ json: { items: [] } }),
    ...routes,
  });
  vi.stubGlobal("fetch", vi.fn(stub.fetchMock));
  const onOpenRequirements = vi.fn();
  render(
    <ToastProvider>
      <BusinessPlanning selectedId={BP_ID} onSelect={() => undefined} onOpenRequirements={onOpenRequirements} {...props} />
    </ToastProvider>,
  );
  return { ...stub, onOpenRequirements };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Business Planning review", () => {
  it("shows the conversation, clarifying questions, plan sections and what changed", async () => {
    setup({ [`GET ${BASE}/plans/${BP_ID}`]: () => ({ json: businessDetail() }) });

    expect(await screen.findByText("Who approves leave?")).toBeTruthy();
    expect(screen.getByText("Business context")).toBeTruthy();
    expect(screen.getByText("Give HR one place to manage employees and attendance.")).toBeTruthy();
    expect(screen.getByText(/What changed in version 2/)).toBeTruthy();
    expect(screen.getByText("Reporting: could → should")).toBeTruthy();
    // Workflow status comes from the backend.
    expect(screen.getByRole("list", { name: /Workflow stage: Awaiting business plan approval/ })).toBeTruthy();
  });

  it("approves the latest version after showing the approval summary", async () => {
    const approved = businessDetail({ status: "approved" });
    const { calls, onOpenRequirements } = setup({
      [`GET ${BASE}/plans/${BP_ID}`]: () => ({ json: businessDetail() }),
      [`POST ${BASE}/plans/${BP_ID}/approve`]: () => ({ json: approved }),
    });
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: /Approve Business Plan/ }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/Approve business plan version 2\?/)).toBeTruthy();
    expect(within(dialog).getByText(/Give HR one place/)).toBeTruthy();
    expect(within(dialog).getByText(/1 open question\(s\) and 1 unconfirmed assumption\(s\) remain/)).toBeTruthy();
    expect(within(dialog).getByText(/No architecture or coding starts until you approve the requirements/)).toBeTruthy();

    await user.type(within(dialog).getByRole("textbox"), "Looks right");
    await user.click(within(dialog).getByRole("button", { name: /Approve Business Plan/ }));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    const post = calls.find((call) => call.method === "POST");
    expect(post).toEqual({ method: "POST", path: `${BASE}/plans/${BP_ID}/approve`, body: { version: 2, comment: "Looks right" } });

    // The approved state comes from the backend response.
    expect(await screen.findByText(/Business plan version 2 approved/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Approve Business Plan/ })).toBeNull();
    await user.click(screen.getByRole("button", { name: /Open Requirements Review/ }));
    expect(onOpenRequirements).toHaveBeenCalledWith(REQ_ID);
  });

  it("shows a backend refusal in the approval dialog and keeps the plan unapproved", async () => {
    setup({
      [`GET ${BASE}/plans/${BP_ID}`]: () => ({ json: businessDetail() }),
      [`POST ${BASE}/plans/${BP_ID}/approve`]: () => ({
        status: 409,
        json: { detail: "Version 2 is not the latest business plan version." },
      }),
    });
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: /Approve Business Plan/ }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: /Approve Business Plan/ }));

    expect(await within(dialog).findByText("Version 2 is not the latest business plan version.")).toBeTruthy();
    expect(screen.queryByText(/approved 2026/)).toBeNull();
  });

  it("requests further changes with a required comment", async () => {
    let state = businessDetail();
    const { calls } = setup({
      [`GET ${BASE}/plans/${BP_ID}`]: () => ({ json: state }),
      [`POST ${BASE}/plans/${BP_ID}/request-changes`]: () => {
        state = businessDetail({ jobStatus: "running" });
        return { status: 202, json: state };
      },
    });
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: /Request Further Changes/ }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: /Send change request/ }));
    expect(within(dialog).getByText(/at least 5 characters/)).toBeTruthy();
    expect(calls.some((call) => call.method === "POST")).toBe(false);

    await user.type(within(dialog).getByRole("textbox"), "Add leave management");
    await user.click(within(dialog).getByRole("button", { name: /Send change request/ }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(calls.find((call) => call.method === "POST")?.body).toEqual({ comment: "Add leave management" });
    expect(await screen.findByText(/Beta Leonis is thinking/)).toBeTruthy();
  });

  it("stages structured edits and sends them for regeneration", async () => {
    const { calls } = setup({
      [`GET ${BASE}/plans/${BP_ID}`]: () => ({ json: businessDetail() }),
      [`POST ${BASE}/plans/${BP_ID}/messages`]: () => ({ status: 202, json: businessDetail({ jobStatus: "running" }) }),
    });
    const user = userEvent.setup();

    await screen.findByText("Business context");
    await user.click(screen.getAllByRole("button", { name: "Remove Payroll" })[0]);
    await user.selectOptions(screen.getByRole("combobox", { name: "Move Reporting" }), "must");
    expect(screen.getByText("remove: Payroll")).toBeTruthy();
    expect(screen.getByText("priority: Reporting -> must")).toBeTruthy();

    await user.click(screen.getByRole("button", { name: /Regenerate refined plan/ }));
    const post = calls.find((call) => call.method === "POST");
    expect(post?.path).toBe(`${BASE}/plans/${BP_ID}/messages`);
    expect(post?.body).toEqual({ edits: ["remove: Payroll", "priority: Reporting -> must"] });
  });

  it("offers no approval while viewing an earlier version", async () => {
    setup({ [`GET ${BASE}/plans/${BP_ID}`]: () => ({ json: businessDetail() }) });
    const user = userEvent.setup();

    await user.selectOptions(await screen.findByRole("combobox", { name: "Plan version" }), "1");
    expect(screen.getByText(/Viewing version 1/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Approve Business Plan/ })).toBeNull();
  });

  it("blocks sending and approval while Beta Leonis is working", async () => {
    setup({ [`GET ${BASE}/plans/${BP_ID}`]: () => ({ json: businessDetail({ jobStatus: "running" }) }) });

    expect(await screen.findByText(/Beta Leonis is thinking/)).toBeTruthy();
    expect((screen.getByRole("textbox", { name: "Message to Beta Leonis" }) as HTMLTextAreaElement).disabled).toBe(true);
    expect(screen.queryByRole("button", { name: /Approve Business Plan/ })).toBeNull();
  });
});
