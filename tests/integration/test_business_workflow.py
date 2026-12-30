"""Business-first workflow: intake → refinement → Business Plan Approval →
Product Manager requirements → review → Requirements Approval → automatic
chain. Uses the fake Claude Code CLI only (print mode, tools disabled)."""

import json
import sqlite3
import time
import unittest

from pathlib import Path

from fastapi.testclient import TestClient

from tests import TEST_ROOT
from tests.integration.test_api_workflow import ORIGIN, ApiHelpers, wait_for

from beta_leonis.api.main import app


API = "/api/v1/business"


class BusinessWorkflowTests(ApiHelpers, unittest.TestCase):
    def tearDown(self):
        for session in self.client.get("/api/v1/terminal/sessions").json()["items"]:
            if session["active"]:
                self.client.post(f"/api/v1/terminal/sessions/{session['session_id']}/stop", headers=ORIGIN)
        for plan in self.client.get("/api/v1/orchestration/plans").json()["items"]:
            if plan["workflow_mode"] in {"gated_auto", "business_gated"} and not plan.get("auto_paused_reason"):
                self.client.post(f"/api/v1/orchestration/plans/{plan['plan_id']}/auto-chain/pause",
                                 json={"reason": "test cleanup"}, headers=ORIGIN)

    # -------------------------------------------------------------
    # helpers
    # -------------------------------------------------------------

    def post(self, path, body=None, expected=None):
        response = self.client.post(API + path, json=body or {}, headers=ORIGIN)
        if expected is not None:
            self.assertEqual(response.status_code, expected, response.text)
        return response

    def detail(self, business_plan_id):
        return self.client.get(f"{API}/plans/{business_plan_id}").json()

    def wait_business(self, business_plan_id):
        return wait_for(lambda: (lambda d: d if d["business_plan"]["job_status"] != "running" else None)(
            self.detail(business_plan_id)), timeout=20)

    def requirements(self, requirements_id, version=None):
        suffix = f"?version={version}" if version else ""
        return self.client.get(f"{API}/requirements/{requirements_id}{suffix}").json()

    def wait_requirements(self, requirements_id):
        return wait_for(lambda: (lambda d: d if d["requirements"]["job_status"] != "running" else None)(
            self.requirements(requirements_id)), timeout=20)

    def create(self, text="I want an employee management application where HR manages employees and departments."):
        created = self.post("/plans", {"request": text}, expected=201).json()
        return created["business_plan"]["business_plan_id"]

    def planned(self, text=None):
        business_plan_id = self.create(text) if text else self.create()
        detail = self.wait_business(business_plan_id)
        self.assertEqual(detail["workflow"]["stage"], "awaiting_business_plan_approval", detail["workflow"])
        return business_plan_id, detail

    def approved_business(self, text=None):
        business_plan_id, detail = self.planned(text)
        version = detail["business_plan"]["current_version"]
        approved = self.post(f"/plans/{business_plan_id}/approve", {"version": version, "comment": "Looks right"},
                             expected=200).json()
        requirements_id = approved["requirements"]["requirements_id"]
        return business_plan_id, approved["business_plan"]["plan_id"], requirements_id

    def ready_requirements(self, text=None):
        business_plan_id, plan_id, requirements_id = self.approved_business(text)
        detail = self.wait_requirements(requirements_id)
        self.assertEqual(detail["workflow"]["stage"], "awaiting_requirements_approval", detail["workflow"])
        return business_plan_id, plan_id, requirements_id, detail

    def tasks(self, plan_id):
        items = self.client.get(f"/api/v1/orchestration/runs/{plan_id}/tasks").json()["items"]
        return {item["assigned_agent_id"]: item for item in items}

    def queue_item(self, task_id):
        queue = self.client.get("/api/v1/execution/queue").json()
        return next(item for item in queue["items"] if item["task"]["task_id"] == task_id)

    # -------------------------------------------------------------
    # Stage 1: intake, clarification, refinement
    # -------------------------------------------------------------

    def test_intake_asks_clarifying_questions_before_planning(self):
        business_plan_id = self.create("I need an app for HR to manage staff. FAKE-ASK")
        detail = self.wait_business(business_plan_id)
        self.assertEqual(detail["workflow"]["stage"], "business_intake")
        self.assertIsNone(detail["business_plan"]["current_version"])
        assistant = [m for m in detail["messages"] if m["role"] == "assistant"]
        self.assertEqual(assistant[-1]["kind"], "questions")
        self.assertEqual(assistant[-1]["details"]["questions"][0]["question"], "Who approves leave?")
        # No engineering plan or tasks exist yet.
        self.assertIsNone(detail["business_plan"]["plan_id"])

        self.post(f"/plans/{business_plan_id}/messages", {"message": "HR managers approve leave."}, expected=202)
        detail = self.wait_business(business_plan_id)
        self.assertEqual(detail["business_plan"]["current_version"], 1)
        self.assertEqual(detail["workflow"]["stage"], "awaiting_business_plan_approval")
        plan = detail["versions"][0]["plan"]
        self.assertIn("Employee records", plan["priorities"]["must_have"])
        # Business level only: the plan model has no technical fields.
        self.assertNotIn("framework", json.dumps(plan).lower())

    def test_force_plan_generates_plan_with_assumptions(self):
        business_plan_id = self.create("HR staff app. FAKE-ASK")
        self.wait_business(business_plan_id)
        self.post(f"/plans/{business_plan_id}/messages", {"force_plan": True}, expected=202)
        detail = self.wait_business(business_plan_id)
        self.assertEqual(detail["business_plan"]["current_version"], 1)

    def test_refinement_creates_versions_and_tracks_changes(self):
        business_plan_id, detail = self.planned()
        self.post(f"/plans/{business_plan_id}/messages",
                  {"message": "add: Attendance management"}, expected=202)
        detail = self.wait_business(business_plan_id)
        self.assertEqual(detail["business_plan"]["current_version"], 2)
        latest, first = detail["versions"][0], detail["versions"][1]
        self.assertEqual(first["version"], 1)
        self.assertNotIn("Attendance management", first["plan"]["priorities"]["must_have"])  # v1 preserved
        self.assertIn({"section": "In scope", "type": "added", "item": "Attendance management"}, latest["changes"])
        self.assertEqual(latest["change_summary"], ["Applied your feedback"])

        # Structured edits: change a priority and remove a requirement.
        self.post(f"/plans/{business_plan_id}/messages",
                  {"edits": ["priority: Reporting -> must", "remove: Department management"]}, expected=202)
        detail = self.wait_business(business_plan_id)
        changes = detail["versions"][0]["changes"]
        self.assertIn({"section": "Priorities", "type": "reprioritized", "item": "Reporting",
                       "before": "Should have", "after": "Must have"}, changes)
        self.assertTrue(any(c["type"] == "removed" and c.get("item") == "Department management" for c in changes))
        self.assertEqual(len(detail["versions"]), 3)

    def test_invalid_reply_is_repaired_or_reported_and_retryable(self):
        business_plan_id = self.create("HR application please. FAKE-BAD-JSON")
        detail = self.wait_business(business_plan_id)
        self.assertEqual(detail["business_plan"]["current_version"], 1)  # repaired on the second try

        self.post(f"/plans/{business_plan_id}/messages", {"message": "FAKE-ALWAYS-BAD"}, expected=202)
        detail = self.wait_business(business_plan_id)
        self.assertEqual(detail["business_plan"]["job_status"], "failed")
        self.assertIn("JSON", detail["workflow"]["error"])
        self.assertEqual(detail["messages"][-1]["kind"], "error")
        self.assertEqual(detail["business_plan"]["current_version"], 1)
        # Retry runs the same turn again (still bad → still failed, nothing lost).
        self.post(f"/plans/{business_plan_id}/retry", expected=202)
        self.assertEqual(self.wait_business(business_plan_id)["business_plan"]["job_status"], "failed")

    def test_message_while_working_is_refused(self):
        business_plan_id = self.create("HR application, FAKE-SLOW please")
        response = self.post(f"/plans/{business_plan_id}/messages", {"message": "more"})
        self.assertEqual(response.status_code, 409, response.text)
        self.wait_business(business_plan_id)

    # -------------------------------------------------------------
    # Gate 1: business plan approval
    # -------------------------------------------------------------

    def test_rejected_business_plan_does_not_dispatch_product_manager(self):
        business_plan_id, detail = self.planned()
        self.post(f"/plans/{business_plan_id}/request-changes",
                  {"comment": "add: Leave requests"}, expected=202)
        detail = self.wait_business(business_plan_id)
        self.assertEqual(detail["approvals"][0]["decision"], "changes_requested")
        self.assertEqual(detail["business_plan"]["current_version"], 2)
        self.assertEqual(detail["business_plan"]["status"], "refining")
        self.assertIsNone(detail["business_plan"]["plan_id"])
        self.assertIsNone(detail["requirements"])
        plans = self.client.get("/api/v1/orchestration/plans").json()["items"]
        self.assertNotIn(business_plan_id, [p["plan_id"] for p in plans])

    def test_business_plan_approval_creates_plan_and_dispatches_product_manager(self):
        business_plan_id, detail = self.planned()
        self.post(f"/plans/{business_plan_id}/approve", {"version": 7}, expected=409)  # not the latest

        approved = self.post(f"/plans/{business_plan_id}/approve", {"version": 1, "comment": "Go"}, expected=200).json()
        self.assertEqual(approved["business_plan"]["status"], "approved")
        self.assertEqual(approved["business_plan"]["approved_version"], 1)
        self.assertEqual(approved["approvals"][0]["decision"], "approved")
        self.assertEqual(approved["approvals"][0]["plan"]["title"], "Employee Management")
        plan_id = approved["business_plan"]["plan_id"]

        # Duplicate approval and further business messages are refused.
        self.post(f"/plans/{business_plan_id}/approve", {"version": 1}, expected=409)
        self.post(f"/plans/{business_plan_id}/messages", {"message": "add: more"}, expected=409)

        plan = self.client.get(f"/api/v1/orchestration/plans/{plan_id}").json()["plan"]
        self.assertEqual(plan["status"], "approved")
        self.assertEqual(plan["workflow_mode"], "business_gated")
        tasks = self.tasks(plan_id)
        self.assertEqual(tasks["product_manager"]["status"], "running")
        self.assertEqual(tasks["solution_architect"]["status"], "blocked")
        executions = self.client.get(f"/api/v1/tasks/{tasks['product_manager']['task_id']}/executions").json()["executions"]
        self.assertEqual(len(executions), 1)  # exactly one Product Manager dispatch
        self.assertEqual(executions[0]["mode"], "headless")

        requirements = self.wait_requirements(approved["requirements"]["requirements_id"])
        self.assertEqual(requirements["version"]["version"], 1)
        self.assertEqual(requirements["version"]["business_plan_version"], 1)
        workspace = TEST_ROOT / "workspaces" / f"project-{plan_id}" / ".beta-leonis"
        self.assertTrue((workspace / "business-plan" / "v1" / "BUSINESS_PLAN.md").is_file())
        self.assertTrue((workspace / "requirements" / "v1" / "SRS.md").is_file())

    # -------------------------------------------------------------
    # Stage 2: requirements generation, validation, revision
    # -------------------------------------------------------------

    def test_srs_generation_validation_and_traceability(self):
        _bp, plan_id, requirements_id, detail = self.ready_requirements()
        version = detail["version"]
        self.assertEqual(version["validation"]["errors"], [])
        self.assertEqual(version["validation"]["coverage"], "complete")
        self.assertEqual(version["stats"]["functional_requirements"], 2)
        self.assertEqual(version["stats"]["user_stories"], 2)
        self.assertEqual(version["stats"]["open_questions"], 1)
        self.assertGreaterEqual(version["stats"]["unconfirmed_assumptions"], 2)  # AS-1 + NFR assumption
        trace = detail["traceability"]
        self.assertEqual(trace["objectives_covered"], 1)
        self.assertEqual({row["requirement_id"] for row in trace["rows"]}, {"FR-001", "FR-002"})
        self.assertTrue(all(row["story_ids"] for row in trace["rows"]))
        stored = (TEST_ROOT / "workspaces" / f"project-{plan_id}" / ".beta-leonis" / "requirements" / "v1" / "SRS.md").read_text()
        self.assertIn("## 14. Traceability", stored)

    def test_requirements_revision_keeps_versions(self):
        _bp, _plan, requirements_id, detail = self.ready_requirements()
        self.post(f"/requirements/{requirements_id}/feedback",
                  {"feedback": "add requirement: Department-level reporting"}, expected=202)
        detail = self.wait_requirements(requirements_id)
        self.assertEqual(detail["version"]["version"], 2)
        self.assertEqual(detail["version"]["feedback"], "add requirement: Department-level reporting")
        self.assertIn({"section": "Functional requirements", "type": "added",
                       "item": "FR-003 Department-level reporting"}, detail["version"]["changes"])
        old = self.requirements(requirements_id, version=1)
        self.assertEqual(old["version"]["stats"]["functional_requirements"], 2)
        self.assertEqual([v["version"] for v in detail["versions"]], [2, 1])

    def test_material_scope_change_requires_business_reapproval(self):
        business_plan_id, plan_id, requirements_id, _detail = self.ready_requirements()
        self.post(f"/requirements/{requirements_id}/feedback",
                  {"feedback": "SCOPE: add payroll processing"}, expected=202)
        detail = self.wait_requirements(requirements_id)
        self.assertEqual(detail["requirements"]["current_version"], 1)  # no silent change
        self.assertIn("out of scope", detail["requirements"]["pending_scope_change"]["explanation"])

        self.post(f"/requirements/{requirements_id}/scope-change/accept", expected=202)
        business = self.wait_business(business_plan_id)
        self.assertEqual(business["business_plan"]["status"], "refining")
        self.assertEqual(business["business_plan"]["current_version"], 2)
        self.assertEqual(business["workflow"]["stage"], "awaiting_business_plan_approval")
        # Requirements cannot be approved while the business plan is reopened.
        self.post(f"/requirements/{requirements_id}/approve", {"version": 1}, expected=409)

        self.post(f"/plans/{business_plan_id}/approve", {"version": 2}, expected=200)
        detail = self.wait_requirements(requirements_id)
        self.assertEqual(detail["version"]["version"], 2)
        self.assertEqual(detail["version"]["business_plan_version"], 2)
        # Still exactly one plan and one Product Manager execution.
        pm = self.tasks(plan_id)["product_manager"]
        self.assertEqual(len(self.client.get(f"/api/v1/tasks/{pm['task_id']}/executions").json()["executions"]), 1)
        self.post(f"/requirements/{requirements_id}/approve", {"version": 2}, expected=200)

    def test_change_to_the_approved_srs_needs_a_new_approval(self):
        _business_plan_id, plan_id, requirements_id, detail = self.ready_requirements()
        workspace = TEST_ROOT / "workspaces" / f"project-{plan_id}"
        (workspace / ".fake-auto").write_text("complete-change")
        version = detail["requirements"]["current_version"]
        self.post(f"/requirements/{requirements_id}/approve", {"version": version}, expected=200)

        def waiting():
            items = self.client.get("/api/v1/orchestrator").json()["items"]
            step = next(item for item in items if item["plan_id"] == plan_id)["step"]
            return step if step["kind"] == "requirements_change" else None

        step = wait_for(waiting, timeout=60)
        self.assertEqual([item["path"] for item in step["change"]["files"]], [".beta-leonis/approved/SRS.md"])
        self.assertEqual(self.tasks(plan_id)["developer"]["status"], "blocked")
        (workspace / ".fake-auto").write_text("complete")
        decided = self.client.post(
            f"/api/v1/orchestrator/plans/{plan_id}/decisions",
            json={"action": "reject_change", "task_id": step["task_id"], "version": step["change"]["version"],
                  "comment": "Guests need an account"},
            headers=ORIGIN,
        )
        self.assertEqual(decided.status_code, 200, decided.text)
        self.assertNotIn("Guests can check out", (workspace / ".beta-leonis/approved/SRS.md").read_text())
        wait_for(lambda: self.tasks(plan_id)["qa_engineer"]["status"] == "completed", timeout=60)

    def test_invalid_requirements_cannot_be_approved(self):
        business_plan_id, detail = self.planned()
        self.post(f"/plans/{business_plan_id}/messages", {"message": "add: FAKE-INVALID-REQS"}, expected=202)
        self.wait_business(business_plan_id)
        approved = self.post(f"/plans/{business_plan_id}/approve", {"version": 2}, expected=200).json()
        requirements_id = approved["requirements"]["requirements_id"]
        detail = self.wait_requirements(requirements_id)
        self.assertTrue(detail["version"]["validation"]["errors"])
        response = self.post(f"/requirements/{requirements_id}/approve", {"version": 1})
        self.assertEqual(response.status_code, 409)
        self.assertIn("validation errors", response.json()["detail"])

    # -------------------------------------------------------------
    # Gate 2: requirements approval and hand-off
    # -------------------------------------------------------------

    def test_no_architect_before_requirements_approval_then_automatic_handoff(self):
        _bp, plan_id, requirements_id, detail = self.ready_requirements()
        tasks = self.tasks(plan_id)
        pm_id, arch_id = tasks["product_manager"]["task_id"], tasks["solution_architect"]["task_id"]

        # Premature Solution Architect dispatch is impossible.
        arch_item = self.queue_item(arch_id)
        self.assertFalse(arch_item["eligibility"]["eligible"])
        self.assertIn("Requirements Review Center", arch_item["eligibility"]["requirements_gate"])
        self.assertEqual(self.client.post(f"/api/v1/tasks/{arch_id}/execution/prepare", json={}, headers=ORIGIN).status_code, 409)
        time.sleep(1.2)  # two automatic-chain polls
        self.assertEqual(self.tasks(plan_id)["solution_architect"]["status"], "blocked")

        # The Product Manager task cannot be driven manually.
        self.assertEqual(self.queue_item(pm_id)["eligibility"]["managed_by"], "requirements_review")
        for action, body in (("submit", {"result_summary": "done by hand"}), ("cancel", {"reason": "nope"})):
            response = self.client.post(f"/api/v1/tasks/{pm_id}/execution/{action}", json=body, headers=ORIGIN)
            self.assertEqual(response.status_code, 409, response.text)
        # The old Approval Center endpoint refuses business plans.
        response = self.client.post(f"/api/v1/orchestration/plans/{plan_id}/requirements/approve", json={}, headers=ORIGIN)
        self.assertEqual(response.status_code, 409)

        (TEST_ROOT / "workspaces" / f"project-{plan_id}" / ".fake-auto").write_text("complete")
        approved = self.post(f"/requirements/{requirements_id}/approve", {"version": 1, "comment": "Approved"},
                             expected=200).json()
        self.assertEqual(approved["requirements"]["status"], "approved")
        self.assertEqual(approved["approvals"][0]["artifacts"]["requirements_version"], 1)
        self.post(f"/requirements/{requirements_id}/approve", {"version": 1}, expected=409)  # duplicate

        tasks = self.tasks(plan_id)
        self.assertEqual(tasks["product_manager"]["status"], "completed")
        approved_dir = TEST_ROOT / "workspaces" / f"project-{plan_id}" / ".beta-leonis" / "approved"
        for name in ("BUSINESS_PLAN.md", "SRS.md", "requirements.json", "business_plan.json"):
            self.assertTrue((approved_dir / name).is_file(), name)

        # The automatic chain dispatches the Solution Architect with the approved inputs.
        wait_for(lambda: self.tasks(plan_id)["solution_architect"]["status"] in {"running", "completed"}, timeout=15)
        task_md = (TEST_ROOT / "workspaces" / f"project-{plan_id}" / ".beta-leonis" / "tasks" / arch_id / "TASK.md").read_text()
        self.assertIn("Approved inputs (authoritative)", task_md)
        self.assertIn(".beta-leonis/approved/SRS.md", task_md)
        executions = self.client.get(f"/api/v1/tasks/{arch_id}/executions").json()["executions"]
        self.assertEqual(executions[0]["mode"], "auto")
        wait_for(lambda: self.tasks(plan_id)["solution_architect"]["status"] == "completed", timeout=20)
        stage = self.client.get(f"{API}/plans/{_bp}/workflow").json()["stage"]
        self.assertEqual(stage, "autonomous_engineering_active")
        # DevOps is never started automatically.
        self.assertNotEqual(self.tasks(plan_id)["devops_engineer"]["status"], "running")


class BusinessPersistenceTests(unittest.TestCase):
    def test_state_survives_restart_and_interrupted_jobs_are_retryable(self):
        with TestClient(app) as client:
            created = client.post(f"{API}/plans", json={"request": "Employee management for HR teams please."},
                                  headers=ORIGIN).json()
            business_plan_id = created["business_plan"]["business_plan_id"]
            wait_for(lambda: client.get(f"{API}/plans/{business_plan_id}").json()["business_plan"]["job_status"] == "idle",
                     timeout=20)

        # Simulate a job that was running when Beta Leonis stopped.
        with sqlite3.connect(TEST_ROOT / "data" / "tasks.db") as db:
            db.execute("UPDATE business_plans SET job_status = 'running' WHERE business_plan_id = ?", (business_plan_id,))

        with TestClient(app) as client:
            detail = client.get(f"{API}/plans/{business_plan_id}").json()
            self.assertEqual(detail["business_plan"]["current_version"], 1)
            self.assertEqual(len(detail["versions"]), 1)
            self.assertEqual(detail["business_plan"]["job_status"], "failed")
            self.assertIn("restart", detail["workflow"]["error"])
            self.assertEqual(client.post(f"{API}/plans/{business_plan_id}/retry", headers=ORIGIN).status_code, 202)
            wait_for(lambda: client.get(f"{API}/plans/{business_plan_id}").json()["business_plan"]["job_status"] == "idle",
                     timeout=20)
            self.assertEqual(client.get(f"{API}/plans/{business_plan_id}").json()["business_plan"]["current_version"], 2)


if __name__ == "__main__":
    unittest.main()
