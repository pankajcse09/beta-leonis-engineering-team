"""The Orchestrator end to end: human gates, guardrails and rework.
Uses the fake Claude Code CLI only."""

import unittest

from pathlib import Path

from tests import TEST_ROOT
from tests.integration.test_api_workflow import ORIGIN, wait_for
from tests.integration.test_gated_workflow import GatedWorkflowTests as Gated


class OrchestratorTests(Gated):
    # Reuse the helpers of the gated workflow tests, not the tests themselves.
    def step(self, plan_id):
        items = self.client.get("/api/v1/orchestrator").json()["items"]
        return next(item for item in items if item["plan_id"] == plan_id)["step"]

    def wait_step(self, plan_id, kind, task=None):
        def ready():
            step = self.step(plan_id)
            return step if step["kind"] == kind and (task is None or step["task_id"] == task) else None

        return wait_for(ready, timeout=60)

    def decide(self, plan_id, expected=200, **payload):
        response = self.client.post(
            f"/api/v1/orchestrator/plans/{plan_id}/decisions", json=payload, headers=ORIGIN
        )
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def finish_session(self, task_id):
        sessions = self.client.get("/api/v1/terminal/sessions").json()["items"]
        session = next(s for s in sessions if s["ref_id"] == task_id and s["active"])
        self.run_terminal(session["session_id"], ["exit"], b"BYE")
        self.wait_session_end(session["session_id"])

    def to_requirements_approved(self, mode):
        """Product Manager started and accepted through the Orchestrator."""
        plan_id = self.approved_plan()
        req = f"{plan_id[:8]}-req"
        self.assertEqual(self.step(plan_id)["actions"], ["start"])
        self.decide(plan_id, action="start", task_id=req)
        sessions = self.client.get("/api/v1/terminal/sessions").json()["items"]
        session = next(s for s in sessions if s["ref_id"] == req and s["active"])
        self.run_terminal(session["session_id"], ["write-result-complete", "exit"], b"BYE")
        self.wait_step(plan_id, "review_result", req)
        self.decide(plan_id, action="accept", task_id=req)
        self.assertEqual(self.step(plan_id)["kind"], "approve_requirements")
        # The Orchestrator offers no way around the requirements gate.
        self.decide(plan_id, 409, action="start", task_id=f"{plan_id[:8]}-arch")
        self.set_fake_mode(plan_id, mode)
        self.doc(plan_id).parent.mkdir(parents=True)
        self.doc(plan_id).write_text("Customers can order.\n")
        self.client.post(f"/api/v1/orchestration/plans/{plan_id}/requirements/approve", json={}, headers=ORIGIN)
        return plan_id

    def test_coordinates_all_six_agents(self):
        plan_id = self.to_requirements_approved("complete")
        ops = f"{plan_id[:8]}-ops"
        self.assertEqual(self.wait_step(plan_id, "start_agent")["task_id"], ops)
        self.decide(plan_id, action="start", task_id=ops)
        self.finish_session(ops)
        self.wait_step(plan_id, "review_result", ops)
        self.decide(plan_id, action="accept", task_id=ops)
        self.assertEqual(self.step(plan_id)["owner"], "done")
        self.assertTrue(all(task["status"] == "completed" for task in self.tasks(plan_id).values()))

    def test_risky_review_is_sent_back_to_the_developer(self):
        plan_id = self.to_requirements_approved("complete-high-risk")
        impl, review, qa = (f"{plan_id[:8]}-{s}" for s in ("impl", "review", "qa"))

        step = self.wait_step(plan_id, "review_result", review)
        self.assertEqual((step["risk"], step["risk_note"]), ("HIGH", "SQL injection in the search endpoint"))
        self.assertEqual(step["send_back_targets"][0]["task_id"], impl)

        # Accepting needs an explicit confirmation; sending back needs a reason.
        self.decide(plan_id, 428, action="accept", task_id=review)
        self.decide(plan_id, 422, action="send_back", task_id=review, comment="no")
        self.decide(plan_id, 422, action="send_back", task_id=review, comment="Fix the query", target_task_id=qa)
        self.assertEqual(self.tasks(plan_id)[review]["status"], "running")

        self.set_fake_mode(plan_id, "complete")
        self.decide(plan_id, action="send_back", task_id=review, comment="Use bound parameters in search")
        self.wait_step(plan_id, "start_agent")

        statuses = self.tasks(plan_id)
        self.assertEqual([statuses[t]["attempt_count"] for t in (impl, review, qa)], [2, 2, 1])
        self.assertIn("Use bound parameters in search", self.instructions(impl))

    def test_guardrail_overrides_a_reviewer_that_reports_low_risk(self):
        plan_id = self.to_requirements_approved("complete-edits")
        impl, review = (f"{plan_id[:8]}-{s}" for s in ("impl", "review"))

        # Architect and Developer may change files. The Reviewer may not.
        step = self.wait_step(plan_id, "review_result", review)
        self.assertEqual(self.tasks(plan_id)[impl]["status"], "completed")
        self.assertEqual(step["risk"], "LOW")
        self.assertEqual([item["rule"] for item in step["findings"]], ["read_only_agent"])
        self.assertIn("app.py", step["message"])
        self.decide(plan_id, 428, action="accept", task_id=review)

        self.set_fake_mode(plan_id, "complete")
        self.decide(plan_id, action="accept", task_id=review, acknowledge=True, comment="Harmless comment")
        self.assertEqual(self.wait_step(plan_id, "start_agent")["task_id"], f"{plan_id[:8]}-ops")
        events = self.client.get(f"/api/v1/orchestration/runs/{plan_id}/events").json()["items"]
        accepted = [e for e in events if e["event_type"] == "task_result_submitted" and e["task_id"] == review]
        self.assertEqual(accepted[0]["actor"], "owner")
        self.assertIn("with known risk: Harmless comment", accepted[0]["details"]["result_summary"])

    def doc(self, plan_id):
        return TEST_ROOT / "workspaces" / f"project-{plan_id}" / "docs" / "requirements" / "requirements.md"

    def attempts(self, plan_id):
        return [self.tasks(plan_id)[f"{plan_id[:8]}-{s}"]["attempt_count"] for s in ("arch", "impl", "review", "qa")]

    def instructions(self, task_id):
        execution = self.client.get(f"/api/v1/tasks/{task_id}/executions").json()["executions"][0]
        return Path(execution["instruction_file"]).read_text()

    def test_findings_are_routed_to_the_root_cause_without_the_human(self):
        plan_id = self.to_requirements_approved("complete-code-finding")
        self.wait_step(plan_id, "start_agent")
        self.assertEqual(self.attempts(plan_id), [1, 2, 2, 1])
        self.assertIn("[CODE HIGH] total is wrong in app.py", self.instructions(f"{plan_id[:8]}-impl"))

        plan_id = self.to_requirements_approved("complete-design-finding")
        self.wait_step(plan_id, "start_agent")
        self.assertEqual(self.attempts(plan_id), [2, 2, 2, 1])
        self.assertIn("orders need their own table", self.instructions(f"{plan_id[:8]}-arch"))
        self.assertNotIn("orders need their own table", self.instructions(f"{plan_id[:8]}-impl"))

    def test_security_gate_sends_code_back_once_then_asks(self):
        plan_id = self.to_requirements_approved("complete-owasp")  # never fixes db.py
        impl = f"{plan_id[:8]}-impl"
        step = self.wait_step(plan_id, "review_result", impl)
        self.assertEqual(self.attempts(plan_id), [1, 2, 0, 0])
        self.assertIn("same problem after rework", step["message"])
        self.assertIn("SQL built from text in db.py:1", step["message"])
        # Accepted once, it does not stop the later agents again.
        self.decide(plan_id, action="accept", task_id=impl, acknowledge=True)
        self.wait_step(plan_id, "start_agent")
        self.assertEqual(self.attempts(plan_id), [1, 2, 1, 1])

    def test_secret_stops_the_chain_and_rework_is_limited(self):
        plan_id = self.to_requirements_approved("complete-secret")
        arch = f"{plan_id[:8]}-arch"

        for round_number in range(4):
            step = self.wait_step(plan_id, "review_result", arch)
            self.assertEqual(self.tasks(plan_id)[arch]["attempt_count"], round_number + 1)
            if round_number == 0:
                self.assertEqual([item["rule"] for item in step["findings"]], ["secrets"])
                self.assertNotIn("AK" + "IA", str(step))
                self.set_fake_mode(plan_id, "complete")
            else:
                # The agent left the key in place, so the gate finds it again.
                self.assertEqual([item["rule"] for item in step["findings"]], ["secrets"])
            if round_number < 3:
                self.decide(plan_id, action="send_back", task_id=arch, comment="Remove the key")
        self.assertIn("limit", self.decide(plan_id, 409, action="send_back", task_id=arch, comment="Again")["detail"])

    def test_changed_requirements_cancel_the_approval(self):
        plan_id = self.to_requirements_approved("complete-change")  # the Architect edits the requirements
        arch, impl = (f"{plan_id[:8]}-{s}" for s in ("arch", "impl"))
        step = self.wait_step(plan_id, "requirements_change", arch)

        change = step["change"]
        self.assertEqual((change["approved_version"], change["version"], change["request"]), (1, 2, None))
        (item,) = change["files"]
        self.assertEqual((item["path"], item["status"]), ("docs/requirements/requirements.md", "changed"))
        self.assertIn("+Guests can check out", item["diff"])

        # Nothing goes on under the old approval, not even by hand.
        gate = self.queue_item(impl)["eligibility"]["requirements_gate"]
        self.assertIn("approved requirements changed", gate)
        self.decide(plan_id, 409, action="accept", task_id=arch)
        self.assertEqual(
            self.client.post(f"/api/v1/tasks/{arch}/execution/start", headers=ORIGIN).status_code, 409
        )
        self.assertEqual(
            self.client.post(f"/api/v1/orchestration/plans/{plan_id}/requirements/approve", json={}, headers=ORIGIN)
            .status_code,
            409,
        )

        # The approval is for the version on screen, not for a later one.
        self.decide(plan_id, 409, action="approve_change", task_id=arch, version=1)
        with self.doc(plan_id).open("a") as handle:
            handle.write("Orders are free.\n")
        self.assertIn(
            "changed again", self.decide(plan_id, 409, action="approve_change", task_id=arch, version=2)["detail"]
        )
        change = self.step(plan_id)["change"]
        self.assertEqual(change["version"], 3)
        self.assertIn("+Orders are free.", change["files"][0]["diff"])

        self.set_fake_mode(plan_id, "complete")
        self.decide(plan_id, action="approve_change", task_id=arch, version=3)
        self.wait_step(plan_id, "start_agent")
        self.assertEqual(self.attempts(plan_id), [2, 1, 1, 1])
        self.assertIn("approved version 3", self.instructions(arch))

    def test_rejected_change_restores_the_approved_requirements(self):
        plan_id = self.to_requirements_approved("complete-change")
        arch = f"{plan_id[:8]}-arch"
        step = self.wait_step(plan_id, "requirements_change", arch)
        extra = self.doc(plan_id).with_name("extra.md")
        extra.write_text("Added later")

        version = step["change"]["version"]
        self.decide(plan_id, 422, action="reject_change", task_id=arch, version=version, comment="no")
        self.set_fake_mode(plan_id, "complete")
        self.decide(plan_id, action="reject_change", task_id=arch, version=version, comment="Accounts are mandatory")
        self.assertEqual(self.doc(plan_id).read_text(), "Customers can order.\n")
        self.assertFalse(extra.exists())
        self.wait_step(plan_id, "start_agent")
        self.assertEqual(self.attempts(plan_id), [2, 1, 1, 1])
        self.assertIn("Accounts are mandatory", self.instructions(arch))

    def test_requested_change_is_recorded_when_approved(self):
        plan_id = self.to_requirements_approved("complete-change-request")
        arch, impl = (f"{plan_id[:8]}-{s}" for s in ("arch", "impl"))
        change = self.wait_step(plan_id, "requirements_change", arch)["change"]
        self.assertEqual((change["request"], change["files"]), ("Export orders as CSV", []))
        self.set_fake_mode(plan_id, "complete")
        self.decide(plan_id, action="approve_change", task_id=arch, version=change["version"])
        self.wait_step(plan_id, "start_agent")
        self.assertIn(".beta-leonis/approved/CHANGES.md", self.instructions(impl))
        changes = TEST_ROOT / "workspaces" / f"project-{plan_id}" / ".beta-leonis" / "approved" / "CHANGES.md"
        self.assertIn("> Export orders as CSV", changes.read_text())

    def test_late_change_restarts_finished_work_and_is_found_before_the_next_start(self):
        plan_id = self.to_requirements_approved("complete")
        ops = f"{plan_id[:8]}-ops"
        self.wait_step(plan_id, "start_agent", ops)
        self.doc(plan_id).write_text("Something else.\n")  # by hand, after everything was checked
        self.assertIn("requirements were changed", self.decide(plan_id, 409, action="start", task_id=ops)["detail"])

        step = self.step(plan_id)
        self.assertEqual((step["kind"], step["task_id"]), ("requirements_change", None))
        self.decide(plan_id, action="approve_change", version=step["change"]["version"])
        self.wait_step(plan_id, "start_agent", ops)
        # Architect to QA all ran again: their earlier work was for the old version.
        self.assertEqual(self.attempts(plan_id), [2, 2, 2, 2])

    def test_pause_and_stale_decisions(self):
        plan_id = self.to_requirements_approved("none")  # the fake agent keeps working
        arch = f"{plan_id[:8]}-arch"
        self.wait_step(plan_id, "working", arch)
        self.decide(plan_id, 409, action="accept", task_id=arch)
        self.decide(plan_id, 409, action="resume")
        self.decide(plan_id, action="pause")
        self.finish_session(arch)
        self.wait_step(plan_id, "review_result", arch)
        self.decide(plan_id, 409, action="accept", task_id="something-else")
        self.decide("missing", 404, action="pause")


# Do not run the inherited tests a second time.
for _name in [name for name in dir(Gated) if name.startswith("test_")]:
    setattr(OrchestratorTests, _name, None)
del Gated


if __name__ == "__main__":
    unittest.main()
