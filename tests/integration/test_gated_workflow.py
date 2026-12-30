"""Gated automatic workflow: plan approval → Product Manager →
requirements approval → automatic Architect/Developer/Reviewer/QA →
manual DevOps. Uses the fake Claude Code CLI only."""

import unittest

from pathlib import Path

from tests import TEST_ROOT
from tests.integration.test_api_workflow import ORIGIN, ApiHelpers, wait_for

from beta_leonis.api.main import app


class GatedWorkflowTests(ApiHelpers, unittest.TestCase):
    def setUp(self):
        self.service = app.state.planning_service
        self._mode = self.service.workflow_mode
        self.service.workflow_mode = "gated_auto"

    def tearDown(self):
        self.service.workflow_mode = self._mode
        # Never leave a session running into the next test.
        for session in self.client.get("/api/v1/terminal/sessions").json()["items"]:
            if session["active"]:
                self.client.post(f"/api/v1/terminal/sessions/{session['session_id']}/stop", headers=ORIGIN)
        # Pause any gated plans so the runner does not dispatch into later tests.
        for plan in self.client.get("/api/v1/orchestration/plans").json()["items"]:
            if plan["workflow_mode"] in {"gated_auto", "business_gated"} and not plan.get("auto_paused_reason"):
                self.client.post(
                    f"/api/v1/orchestration/plans/{plan['plan_id']}/auto-chain/pause",
                    json={"reason": "test cleanup"},
                    headers=ORIGIN,
                )

    # -------------------------------------------------------------
    # helpers
    # -------------------------------------------------------------

    def tasks(self, plan_id):
        items = self.client.get(f"/api/v1/orchestration/runs/{plan_id}/tasks").json()["items"]
        return {item["task_id"]: item for item in items}

    def queue_item(self, task_id):
        queue = self.client.get("/api/v1/execution/queue").json()
        return next(item for item in queue["items"] if item["task"]["task_id"] == task_id)

    def workflow(self, plan_id):
        queue = self.client.get("/api/v1/execution/queue").json()
        return next(item for item in queue["workflows"] if item["plan_id"] == plan_id)

    def approved_plan(self):
        plan_id = self.create_imported_plan()
        response = self.client.post(
            f"/api/v1/orchestration/runs/{plan_id}/approve", json={}, headers=ORIGIN
        )
        self.assertEqual(response.status_code, 200, response.text)
        return plan_id

    def run_pm_task(self, req_id, command="write-result-complete"):
        prepared = self.client.post(f"/api/v1/tasks/{req_id}/execution/prepare", json={}, headers=ORIGIN)
        self.assertEqual(prepared.status_code, 201, prepared.text)
        started = self.client.post(f"/api/v1/tasks/{req_id}/execution/start", headers=ORIGIN)
        self.assertEqual(started.status_code, 201, started.text)
        session_id = started.json()["session_id"]
        self.run_terminal(session_id, [command, "exit"], b"BYE")
        self.wait_session_end(session_id)
        return prepared.json()

    def submit(self, task_id, text="Reviewed by the operator."):
        response = self.client.post(
            f"/api/v1/tasks/{task_id}/execution/submit",
            json={"result_summary": text},
            headers=ORIGIN,
        )
        self.assertEqual(response.status_code, 200, response.text)

    def set_fake_mode(self, plan_id, mode):
        (TEST_ROOT / "workspaces" / f"project-{plan_id}" / ".fake-auto").write_text(mode)

    # -------------------------------------------------------------
    # tests
    # -------------------------------------------------------------

    def test_full_gated_flow(self):
        plan_id = self.approved_plan()
        p = plan_id[:8]
        req, arch, impl, review, qa, ops = (f"{p}-{s}" for s in ("req", "arch", "impl", "review", "qa", "ops"))

        detail = self.client.get(f"/api/v1/orchestration/plans/{plan_id}").json()["plan"]
        self.assertEqual(detail["workflow_mode"], "gated_auto")
        self.assertEqual(detail["requirements_state"], "in_progress")

        # Product Manager runs manually; a COMPLETE marker alone does not
        # complete a manual task.
        execution = self.run_pm_task(req)
        self.assertEqual(execution["mode"], "manual")
        self.assertEqual(self.tasks(plan_id)[req]["status"], "running")
        self.submit(req)

        # Requirements gate: the Architect is unblocked by dependencies but
        # held until the requirements are approved; nothing auto-starts.
        self.assertEqual(self.tasks(plan_id)[arch]["status"], "queued")
        item = self.queue_item(arch)
        self.assertFalse(item["eligibility"]["eligible"])
        self.assertIn("requirements approval", item["eligibility"]["requirements_gate"])
        self.assertEqual(self.workflow(plan_id)["chain_state"], "awaiting_requirements_approval")
        manual = self.client.post(f"/api/v1/tasks/{arch}/execution/prepare", json={}, headers=ORIGIN)
        self.assertEqual(manual.status_code, 409)

        review_data = self.client.get(f"/api/v1/orchestration/plans/{plan_id}/requirements").json()
        self.assertEqual(review_data["requirements_state"], "pending_review")
        self.assertIn("BETA-LEONIS-STATUS: COMPLETE", review_data["requirements_tasks"][0]["result_preview"]["content"])

        # Request changes: the PM task is re-opened with the feedback.
        short = self.client.post(
            f"/api/v1/orchestration/plans/{plan_id}/requirements/request-changes",
            json={"reason": "no"},
            headers=ORIGIN,
        )
        self.assertEqual(short.status_code, 422)
        changes = self.client.post(
            f"/api/v1/orchestration/plans/{plan_id}/requirements/request-changes",
            json={"reason": "Add acceptance criteria for error handling."},
            headers=ORIGIN,
        )
        self.assertEqual(changes.status_code, 200, changes.text)
        statuses = self.tasks(plan_id)
        self.assertEqual(statuses[req]["status"], "queued")
        self.assertEqual(statuses[arch]["status"], "blocked")

        execution = self.run_pm_task(req)
        self.assertIn("Add acceptance criteria for error handling.", Path(execution["instruction_file"]).read_text())
        self.submit(req, "Requirements updated with error handling criteria.")

        # Approve requirements: the chain runs on its own up to DevOps.
        self.set_fake_mode(plan_id, "complete")
        approve = self.client.post(
            f"/api/v1/orchestration/plans/{plan_id}/requirements/approve",
            json={"comment": "Requirements look good"},
            headers=ORIGIN,
        )
        self.assertEqual(approve.status_code, 200, approve.text)
        again = self.client.post(
            f"/api/v1/orchestration/plans/{plan_id}/requirements/approve", json={}, headers=ORIGIN
        )
        self.assertEqual(again.status_code, 409)

        wait_for(
            lambda: all(self.tasks(plan_id)[t]["status"] == "completed" for t in (arch, impl, review, qa)),
            timeout=60,
        )

        statuses = self.tasks(plan_id)
        self.assertEqual(statuses[ops]["status"], "queued")
        self.assertEqual(self.workflow(plan_id)["chain_state"], "manual_devops")

        # DevOps is never started automatically and still needs acknowledgement.
        self.assertFalse(self.client.get(f"/api/v1/tasks/{ops}/executions").json()["executions"])
        ops_item = self.queue_item(ops)
        self.assertTrue(ops_item["eligibility"]["eligible"])
        self.assertFalse(ops_item["eligibility"]["automatic"])
        no_ack = self.client.post(f"/api/v1/tasks/{ops}/execution/prepare", json={}, headers=ORIGIN)
        self.assertEqual(no_ack.status_code, 428)

        # Reviewer and QA were ready together; the Reviewer goes first.
        started = {
            task_id: self.client.get(f"/api/v1/tasks/{task_id}/executions").json()["executions"][0]["started_at"]
            for task_id in (arch, impl, review, qa)
        }
        self.assertLess(started[arch], started[impl])
        self.assertLess(started[impl], started[review])
        self.assertLess(started[review], started[qa])

        auto_executions = self.client.get(f"/api/v1/tasks/{impl}/executions").json()["executions"]
        self.assertEqual(auto_executions[0]["mode"], "auto")
        self.assertEqual(auto_executions[0]["status"], "completed")

        events = self.client.get(f"/api/v1/orchestration/runs/{plan_id}/events").json()["items"]
        types = [event["event_type"] for event in events]
        for expected in ("requirements_changes_requested", "requirements_approved", "auto_task_dispatched"):
            self.assertIn(expected, types)
        submitted = [e for e in events if e["event_type"] == "task_result_submitted" and e["task_id"] == impl]
        self.assertEqual(submitted[0]["actor"], "beta-leonis-auto")
        dispatched = [e for e in events if e["event_type"] == "auto_task_dispatched" and e["task_id"] == impl]
        self.assertEqual(dispatched[0]["details"]["acknowledged_by"], "requirements approval")

    def test_blocked_result_pauses_chain(self):
        plan_id = self.approved_plan()
        p = plan_id[:8]
        req, arch = f"{p}-req", f"{p}-arch"

        self.run_pm_task(req)
        self.submit(req)
        self.set_fake_mode(plan_id, "blocked")
        self.client.post(f"/api/v1/orchestration/plans/{plan_id}/requirements/approve", json={}, headers=ORIGIN)

        workflow = wait_for(
            lambda: (lambda w: w if w["chain_state"] == "paused" else None)(self.workflow(plan_id)),
            timeout=30,
        )
        self.assertIn("BLOCKED", workflow["auto_paused_reason"])
        self.assertIn("missing database credentials", workflow["auto_paused_reason"])
        # The task is left for the human, not completed or failed.
        self.assertEqual(self.tasks(plan_id)[arch]["status"], "running")

        resume = self.client.post(f"/api/v1/orchestration/plans/{plan_id}/auto-chain/resume", headers=ORIGIN)
        self.assertEqual(resume.status_code, 409)

        failed = self.client.post(
            f"/api/v1/tasks/{arch}/execution/fail",
            json={"reason": "Needs database credentials"},
            headers=ORIGIN,
        )
        self.assertEqual(failed.status_code, 200, failed.text)
        self.assertEqual(self.client.post(f"/api/v1/tasks/{arch}/retry", headers=ORIGIN).status_code, 200)

        self.set_fake_mode(plan_id, "complete")
        resume = self.client.post(f"/api/v1/orchestration/plans/{plan_id}/auto-chain/resume", headers=ORIGIN)
        self.assertEqual(resume.status_code, 200, resume.text)

        wait_for(lambda: self.tasks(plan_id)[arch]["status"] == "completed", timeout=30)

        # Pause stops further dispatch.
        pause = self.client.post(
            f"/api/v1/orchestration/plans/{plan_id}/auto-chain/pause", json={}, headers=ORIGIN
        )
        self.assertEqual(pause.status_code, 200)
        # Let any in-flight task finish, then confirm the chain stays paused.
        wait_for(
            lambda: not any(t["status"] == "running" for t in self.tasks(plan_id).values()),
            timeout=30,
        )
        self.assertEqual(self.workflow(plan_id)["chain_state"], "paused")

    def run_chain_until_paused(self, mode):
        plan_id = self.approved_plan()
        req = f"{plan_id[:8]}-req"
        self.run_pm_task(req)
        self.submit(req)
        self.set_fake_mode(plan_id, mode)
        self.client.post(f"/api/v1/orchestration/plans/{plan_id}/requirements/approve", json={}, headers=ORIGIN)
        workflow = wait_for(
            lambda: (lambda w: w if w["chain_state"] == "paused" else None)(self.workflow(plan_id)),
            timeout=60,
        )
        return plan_id, workflow["auto_paused_reason"]

    def test_high_risk_review_stops_chain_until_human_decides(self):
        plan_id, reason = self.run_chain_until_paused("complete-high-risk")
        review, qa, ops = (f"{plan_id[:8]}-{s}" for s in ("review", "qa", "ops"))

        self.assertEqual(reason, f"{review} reported HIGH risk: SQL injection in the search endpoint")
        statuses = self.tasks(plan_id)
        self.assertEqual(statuses[review]["status"], "running")
        self.assertEqual(statuses[ops]["status"], "blocked")
        self.assertFalse(self.client.get(f"/api/v1/tasks/{qa}/executions").json()["executions"])

        # Resume alone cannot skip the finding.
        resume_url = f"/api/v1/orchestration/plans/{plan_id}/auto-chain/resume"
        self.assertEqual(self.client.post(resume_url, headers=ORIGIN).status_code, 409)

        # The human accepts the risk, then resumes.
        self.submit(review, "Risk accepted by the operator.")
        self.assertEqual(self.client.post(resume_url, headers=ORIGIN).status_code, 200)
        wait_for(lambda: self.tasks(plan_id)[qa]["status"] == "completed", timeout=30)

        events = self.client.get(f"/api/v1/orchestration/runs/{plan_id}/events").json()["items"]
        accepted = [e for e in events if e["event_type"] == "task_result_submitted" and e["task_id"] == review]
        self.assertEqual([e["actor"] for e in accepted], ["owner"])

    def test_review_without_risk_line_stops_chain(self):
        plan_id, reason = self.run_chain_until_paused("complete-no-risk")
        review = f"{plan_id[:8]}-review"
        self.assertIn(f"{review} finished without a valid 'BETA-LEONIS-RISK' line", reason)
        self.assertEqual(self.tasks(plan_id)[review]["status"], "running")

    def test_only_reviewer_instructions_ask_for_risk(self):
        plan_id, _reason = self.run_chain_until_paused("complete-high-risk")
        for suffix, expected in (("impl", False), ("review", True)):
            executions = self.client.get(f"/api/v1/tasks/{plan_id[:8]}-{suffix}/executions").json()["executions"]
            text = Path(executions[0]["instruction_file"]).read_text()
            self.assertEqual("BETA-LEONIS-RISK: HIGH" in text, expected)

    def test_manual_plans_have_no_requirements_gate(self):
        self.service.workflow_mode = "manual"
        plan_id = self.approved_plan()
        response = self.client.get(f"/api/v1/orchestration/plans/{plan_id}/requirements")
        self.assertEqual(response.status_code, 409)
        resume = self.client.post(f"/api/v1/orchestration/plans/{plan_id}/auto-chain/resume", headers=ORIGIN)
        self.assertEqual(resume.status_code, 409)
        queue = self.client.get("/api/v1/execution/queue").json()
        self.assertFalse(any(item["plan_id"] == plan_id for item in queue["workflows"]))


if __name__ == "__main__":
    unittest.main()
