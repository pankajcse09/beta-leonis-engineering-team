import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ToastProvider } from "../components/common";
import { RequirementsReview } from "../pages/RequirementsReview";
import { BP_ID, REQ_ID, requirementsDetail, stubFetch } from "./fixtures";

const BASE = "/api/v1/business";

function setup(routes: Parameters<typeof stubFetch>[0]) {
  const stub = stubFetch({
    [`GET ${BASE}/requirements`]: () => ({ json: { items: [] } }),
    ...routes,
  });
  vi.stubGlobal("fetch", vi.fn(stub.fetchMock));
  const onOpenBusinessPlan = vi.fn();
  render(
    <ToastProvider>
      <RequirementsReview selectedId={REQ_ID} onSelect={() => undefined} onOpenBusinessPlan={onOpenBusinessPlan} />
    </ToastProvider>,
  );
  return { ...stub, onOpenBusinessPlan };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Requirements Review Center", () => {
  it("shows the summary, requirement tables, stories and traceability", async () => {
    setup({ [`GET ${BASE}/requirements/${REQ_ID}`]: () => ({ json: requirementsDetail() }) });
    const user = userEvent.setup();

    const summary = await screen.findByRole("region", { name: "Requirements summary" });
    expect(within(summary).getByText("Unresolved questions")).toBeTruthy();
    expect(within(summary).getByText(/complete/)).toBeTruthy();
    expect(screen.getByText("1. Introduction")).toBeTruthy();

    await user.click(screen.getByRole("tab", { name: "Functional" }));
    expect(screen.getByText("Create employee")).toBeTruthy();
    await user.click(screen.getByRole("tab", { name: "Non-functional" }));
    expect(screen.getByText("To be confirmed")).toBeTruthy(); // no invented targets
    await user.click(screen.getByRole("tab", { name: "User stories" }));
    expect(screen.getByText("create an employee")).toBeTruthy();
    await user.click(screen.getByRole("tab", { name: "Traceability" }));
    expect(screen.getByText(/Business objectives covered/)).toBeTruthy();
    expect(screen.getByLabelText("covered")).toBeTruthy();
    await user.click(screen.getByRole("tab", { name: "Assumptions & questions" }));
    expect(screen.getByText("Is leave management needed?")).toBeTruthy();
  });

  it("approves the requirements version after showing counts and coverage", async () => {
    const { calls } = setup({
      [`GET ${BASE}/requirements/${REQ_ID}`]: () => ({ json: requirementsDetail() }),
      [`POST ${BASE}/requirements/${REQ_ID}/approve`]: () => ({ json: requirementsDetail({ status: "approved" }) }),
    });
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: /Approve Requirements/ }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/Approve requirements version 2\?/)).toBeTruthy();
    expect(within(dialog).getByText("Acceptance criteria")).toBeTruthy();
    expect(within(dialog).getByText(/1 of 1 business objectives/)).toBeTruthy();
    expect(within(dialog).getByText(/Open questions and unconfirmed assumptions stay marked/)).toBeTruthy();

    await user.click(within(dialog).getByRole("button", { name: /Approve Requirements/ }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(calls.find((call) => call.method === "POST")).toEqual({
      method: "POST",
      path: `${BASE}/requirements/${REQ_ID}/approve`,
      body: { version: 2, comment: null },
    });
    expect(await screen.findByText(/Requirements version 2 approved/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Approve Requirements/ })).toBeNull();
  });

  it("disables approval while validation errors exist", async () => {
    setup({
      [`GET ${BASE}/requirements/${REQ_ID}`]: () => ({
        json: requirementsDetail({ errors: ["US-001 references unknown requirement FR-999"] }),
      }),
    });

    expect(await screen.findByText("US-001 references unknown requirement FR-999")).toBeTruthy();
    expect((screen.getByRole("button", { name: /Approve Requirements/ }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("sends feedback to the Product Manager and requests changes", async () => {
    const { calls } = setup({
      [`GET ${BASE}/requirements/${REQ_ID}`]: () => ({ json: requirementsDetail() }),
      [`POST ${BASE}/requirements/${REQ_ID}/feedback`]: () => ({ status: 202, json: requirementsDetail() }),
      [`POST ${BASE}/requirements/${REQ_ID}/request-changes`]: () => ({ status: 202, json: requirementsDetail() }),
    });
    const user = userEvent.setup();

    await user.type(await screen.findByRole("textbox", { name: "Feedback for the Product Manager" }), "Only HR deletes employees");
    await user.click(screen.getByRole("button", { name: /Send to Product Manager/ }));
    await waitFor(() => expect(calls.some((call) => call.path.endsWith("/feedback"))).toBe(true));
    expect(calls.find((call) => call.path.endsWith("/feedback"))?.body).toEqual({ feedback: "Only HR deletes employees" });

    await user.click(screen.getByRole("button", { name: /^Request Changes$/ }));
    const dialog = screen.getByRole("dialog");
    await user.type(within(dialog).getByRole("textbox"), "Add department reporting");
    await user.click(within(dialog).getByRole("button", { name: /Send change request/ }));
    await waitFor(() => expect(calls.some((call) => call.path.endsWith("/request-changes"))).toBe(true));
    expect(calls.find((call) => call.path.endsWith("/request-changes"))?.body).toEqual({ comment: "Add department reporting" });
  });

  it("routes a material scope change back to business plan refinement", async () => {
    const { calls, onOpenBusinessPlan } = setup({
      [`GET ${BASE}/requirements/${REQ_ID}`]: () => ({ json: requirementsDetail({ scopeChange: true }) }),
      [`POST ${BASE}/requirements/${REQ_ID}/scope-change/accept`]: () => ({ status: 202, json: requirementsDetail() }),
    });
    const user = userEvent.setup();

    expect(await screen.findByText(/changes the approved business scope/)).toBeTruthy();
    expect((screen.getByRole("button", { name: /Approve Requirements/ }) as HTMLButtonElement).disabled).toBe(true);

    await user.click(screen.getByRole("button", { name: "Revise business plan" }));
    await waitFor(() => expect(onOpenBusinessPlan).toHaveBeenCalledWith(BP_ID));
    expect(calls.some((call) => call.method === "POST" && call.path.endsWith("/scope-change/accept"))).toBe(true);
  });
});
