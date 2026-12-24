import json
import time
import unittest

from pathlib import Path

from tests import TEST_ROOT

from fastapi.testclient import TestClient

from jarvis_factory.api.main import app


ORIGIN = {"origin": "http://localhost:5173"}
EVIL = {"origin": "http://evil.example"}


def read_until(ws, needle: bytes, limit: int = 400) -> bytes:
    output = b""
    for _ in range(limit):
        message = ws.receive()
        if message.get("bytes"):
            output += message["bytes"]
        if needle in output:
            return output
        if message.get("type") == "websocket.close":
            break
    raise AssertionError(f"{needle!r} not found in terminal output: {output[-500:]!r}")


def wait_for(predicate, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError("Condition not met in time")


class ApiHelpers:
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)

    # -------------------------------------------------------------
    # helpers
    # -------------------------------------------------------------

    def prepare(self, **extra):
        response = self.client.post(
            "/api/v1/orchestration/plans/prepare",
            json={"objective": "Build an inventory service", **extra},
            headers=ORIGIN,
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def run_terminal(self, session_id, commands, needle):
        with self.client.websocket_connect(
            f"/api/v1/terminal/sessions/{session_id}/stream", headers=ORIGIN
        ) as ws:
            first = ws.receive_text()
            self.assertEqual(json.loads(first)["type"], "status")
            ws.send_text(json.dumps({"type": "resize", "cols": 100, "rows": 30}))
            out = read_until(ws, b"fake>")
            for command in commands:
                ws.send_text(json.dumps({"type": "input", "data": command + "\r"}))
            out += read_until(ws, needle)
            return out

    def wait_session_end(self, session_id):
        return wait_for(
            lambda: (
                lambda s: s if not s["active"] else None
            )(self.client.get(f"/api/v1/terminal/sessions/{session_id}").json())
        )

    def create_imported_plan(self):
        prepared = self.prepare(project_name="Inventory", database="SQLite")
        planning_id = prepared["planning_id"]
        session = self.client.post(
            f"/api/v1/orchestration/planning/{planning_id}/session", headers=ORIGIN
        ).json()
        self.run_terminal(session["session_id"], ["write-plan", "exit"], b"BYE")
        self.wait_session_end(session["session_id"])
        response = self.client.post(
            "/api/v1/orchestration/plans/import",
            json={"planning_id": planning_id},
            headers=ORIGIN,
        )
        self.assertEqual(response.status_code, 202, response.text)
        return planning_id



class ApiWorkflowTests(ApiHelpers, unittest.TestCase):
    # -------------------------------------------------------------
    # tests
    # -------------------------------------------------------------

    def test_claude_status_redacted(self):
        response = self.client.get("/api/v1/claude/status")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["available"])
        self.assertTrue(body["auth"]["first_party_account"])
        self.assertEqual(body["auth"]["subscription_type"], "pro")
        self.assertNotIn("private@example.invalid", response.text)
        self.assertNotIn("sk-test-must-not-leak", response.text)

    def test_planning_flow_end_to_end(self):
        prepared = self.prepare(
            project_name="Inventory",
            programming_language="Python",
            testing_requirements="pytest",
        )
        planning_id = prepared["planning_id"]

        self.assertEqual(prepared["status"], "awaiting_claude")
        instructions = Path(prepared["instruction_file"]).read_text()
        self.assertIn("Programming language: Python", instructions)
        self.assertTrue(prepared["workspace"].startswith(str(TEST_ROOT.resolve())))

        status = self.client.get(f"/api/v1/orchestration/planning/{planning_id}").json()
        self.assertEqual(status["status"], "awaiting_claude")
        self.assertFalse(status["plan_file"]["exists"])

        preview = self.client.get(f"/api/v1/orchestration/planning/{planning_id}/preview").json()
        self.assertFalse(preview["valid"])

        # Import before plan.json exists is rejected without changing state.
        response = self.client.post(
            "/api/v1/orchestration/plans/import", json={"planning_id": planning_id}, headers=ORIGIN
        )
        self.assertEqual(response.status_code, 404)

        listed = self.client.get("/api/v1/orchestration/plans").json()["items"]
        draft = next(item for item in listed if item["plan_id"] == planning_id)
        self.assertEqual(draft["status"], "draft")
        self.assertEqual(draft["project_name"], "Inventory")

        session = self.client.post(
            f"/api/v1/orchestration/planning/{planning_id}/session", headers=ORIGIN
        )
        self.assertEqual(session.status_code, 201, session.text)
        session = session.json()
        self.assertIn("--permission-mode", session["command"])

        duplicate = self.client.post(
            f"/api/v1/orchestration/planning/{planning_id}/session", headers=ORIGIN
        )
        self.assertEqual(duplicate.status_code, 409)

        status = self.client.get(f"/api/v1/orchestration/planning/{planning_id}").json()
        self.assertEqual(status["status"], "planning_in_progress")

        # Import while Claude Code is still running is refused.
        busy = self.client.post(
            "/api/v1/orchestration/plans/import", json={"planning_id": planning_id}, headers=ORIGIN
        )
        self.assertEqual(busy.status_code, 409)

        output = self.run_terminal(session["session_id"], ["write-plan"], b"PLAN WRITTEN")
        self.assertIn(b"APIKEY=absent", output)
        self.assertIn(b"TTY=True", output)

        stopped = self.client.post(
            f"/api/v1/terminal/sessions/{session['session_id']}/stop", headers=ORIGIN
        ).json()
        self.assertEqual(stopped["status"], "stopped")

        status = wait_for(
            lambda: (lambda s: s if s["status"] == "plan_ready" else None)(
                self.client.get(f"/api/v1/orchestration/planning/{planning_id}").json()
            )
        )
        self.assertTrue(status["plan_file"]["exists"])

        preview = self.client.get(f"/api/v1/orchestration/planning/{planning_id}/preview").json()
        self.assertTrue(preview["valid"], preview["errors"])
        self.assertEqual(len(preview["tasks"]), 6)

        imported = self.client.post(
            "/api/v1/orchestration/plans/import", json={"planning_id": planning_id}, headers=ORIGIN
        )
        self.assertEqual(imported.status_code, 202, imported.text)
        body = imported.json()
        self.assertTrue(body["pending_approval"])
        self.assertEqual(body["status"], "awaiting_approval")

        again = self.client.post(
            "/api/v1/orchestration/plans/import", json={"planning_id": planning_id}, headers=ORIGIN
        )
        self.assertEqual(again.status_code, 409)

        detail = self.client.get(f"/api/v1/orchestration/plans/{planning_id}").json()
        self.assertEqual(detail["planning_session"]["status"], "imported")
        self.assertEqual(detail["summary"]["total"], 6)
        self.assertEqual(detail["summary"]["pending_approval"], 6)
        self.assertEqual(detail["summary"]["risk_counts"]["high"], 2)
        self.assertTrue(all(t["task_id"].startswith(planning_id[:8] + "-") for t in detail["tasks"]))

        # The same Claude-generated IDs in a second plan do not collide.
        second = self.create_imported_plan()
        self.assertNotEqual(second, planning_id)

        events = self.client.get(f"/api/v1/orchestration/runs/{planning_id}/events").json()["items"]
        types = [event["event_type"] for event in events]
        for expected in ("planning_prepared", "planning_session_started", "claude_connected",
                         "plan_generated", "plan_imported", "planning_completed"):
            self.assertIn(expected, types)
        self.assertNotIn("FAKE CLAUDE READY", json.dumps(events))

    def test_invalid_plan_reports_errors_and_preserves_file(self):
        prepared = self.prepare()
        planning_id = prepared["planning_id"]
        plan_file = Path(prepared["expected_output_file"])
        bad = {"tasks": [
            {"task_id": "a", "title": "Task A", "description": "Some description.", "assigned_agent_id": "developer", "depends_on": ["b"], "risk_level": "low"},
            {"task_id": "b", "title": "Task B", "description": "Some description.", "assigned_agent_id": "wizard", "depends_on": ["a"], "risk_level": "low"},
        ]}
        plan_file.write_text(json.dumps(bad))

        response = self.client.post(
            "/api/v1/orchestration/plans/import", json={"planning_id": planning_id}, headers=ORIGIN
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn("Unknown Beta Leonis agent", json.dumps(response.json()["detail"]))
        self.assertTrue(plan_file.exists())

        status = self.client.get(f"/api/v1/orchestration/planning/{planning_id}").json()
        self.assertEqual(status["status"], "failed")
        self.assertIn("wizard", status["last_error"])
        self.assertEqual(status["plan_status"], "draft")

        # After correction the import succeeds.
        bad["tasks"][1]["assigned_agent_id"] = "qa_engineer"
        bad["tasks"][0]["depends_on"] = []
        plan_file.write_text(json.dumps(bad))
        response = self.client.post(
            "/api/v1/orchestration/plans/import", json={"planning_id": planning_id}, headers=ORIGIN
        )
        self.assertEqual(response.status_code, 202, response.text)

    def test_security_controls(self):
        evil = self.client.post(
            "/api/v1/orchestration/plans/prepare", json={"objective": "Hack the planet"}, headers=EVIL
        )
        self.assertEqual(evil.status_code, 403)

        self.assertEqual(
            self.client.get("/health", headers={"host": "evil.example"}).status_code, 400
        )

        self.assertEqual(
            self.client.get("/api/v1/orchestration/planning/not-a-uuid").status_code, 422
        )
        self.assertEqual(
            self.client.post("/api/v1/orchestration/planning/../../etc/session").status_code, 404
        )
        self.assertEqual(self.client.get("/api/v1/terminal/sessions/abc").status_code, 404)
        self.assertEqual(
            self.client.post("/api/v1/tasks/bad%20id/execution/prepare", json={}).status_code, 422
        )

        legacy = self.client.post("/api/v1/tasks/anything/execute")
        self.assertEqual(legacy.status_code, 403)

        prepared = self.prepare()
        session = self.client.post(
            f"/api/v1/orchestration/planning/{prepared['planning_id']}/session", headers=ORIGIN
        ).json()

        from starlette.websockets import WebSocketDisconnect

        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect(
                f"/api/v1/terminal/sessions/{session['session_id']}/stream", headers=EVIL
            ) as ws:
                ws.receive_text()

        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect(
                f"/api/v1/terminal/sessions/{session['session_id']}/stream"
            ) as ws:
                ws.receive_text()

        self.client.post(f"/api/v1/terminal/sessions/{session['session_id']}/stop", headers=ORIGIN)

    def test_approval_rejection_and_execution(self):
        plan_id = self.create_imported_plan()

        # No execution before approval.
        tasks = self.client.get(f"/api/v1/orchestration/runs/{plan_id}/tasks").json()["items"]
        first = next(t for t in tasks if not t["depends_on"])
        response = self.client.post(f"/api/v1/tasks/{first['task_id']}/execution/prepare", json={}, headers=ORIGIN)
        self.assertEqual(response.status_code, 409)

        # Cross-site approval is blocked.
        evil = self.client.post(f"/api/v1/orchestration/runs/{plan_id}/approve", json={}, headers=EVIL)
        self.assertEqual(evil.status_code, 403)

        approved = self.client.post(
            f"/api/v1/orchestration/runs/{plan_id}/approve",
            json={"comment": "Looks good"},
            headers=ORIGIN,
        )
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(approved.json()["status"], "approved")

        duplicate = self.client.post(f"/api/v1/orchestration/runs/{plan_id}/approve", json={}, headers=ORIGIN)
        self.assertEqual(duplicate.status_code, 409)
        reject_after = self.client.post(f"/api/v1/orchestration/runs/{plan_id}/reject", json={}, headers=ORIGIN)
        self.assertEqual(reject_after.status_code, 409)

        # Approval alone does not start any execution.
        tasks = self.client.get(f"/api/v1/orchestration/runs/{plan_id}/tasks").json()["items"]
        self.assertFalse(any(t["status"] == "running" for t in tasks))
        self.assertEqual(self.client.get("/api/v1/terminal/sessions").json()["count"] >= 0, True)

        queue = self.client.get("/api/v1/execution/queue").json()
        mine = {item["task"]["task_id"]: item for item in queue["items"] if item["plan"]["plan_id"] == plan_id}
        req_id = plan_id[:8] + "-req"
        arch_id = plan_id[:8] + "-arch"
        self.assertTrue(mine[req_id]["eligibility"]["eligible"])
        self.assertFalse(mine[arch_id]["eligibility"]["eligible"])
        self.assertEqual(mine[arch_id]["eligibility"]["blocked_by"][0]["task_id"], req_id)

        # Prepare + start the first task.
        prepared = self.client.post(f"/api/v1/tasks/{req_id}/execution/prepare", json={}, headers=ORIGIN)
        self.assertEqual(prepared.status_code, 201, prepared.text)
        execution = prepared.json()
        self.assertEqual(execution["status"], "prepared")
        task_md = Path(execution["instruction_file"]).read_text()
        self.assertIn("Product Manager", task_md)
        self.assertIn("acceptance criteria", task_md.lower())
        self.assertTrue((Path(execution["workspace"]) / ".git").exists())

        # Idempotent prepare.
        again = self.client.post(f"/api/v1/tasks/{req_id}/execution/prepare", json={}, headers=ORIGIN)
        self.assertEqual(again.json()["execution_id"], execution["execution_id"])

        started = self.client.post(f"/api/v1/tasks/{req_id}/execution/start", headers=ORIGIN)
        self.assertEqual(started.status_code, 201, started.text)
        terminal = started.json()

        early_submit = self.client.post(
            f"/api/v1/tasks/{req_id}/execution/submit",
            json={"result_summary": "Requirements were written."},
            headers=ORIGIN,
        )
        self.assertEqual(early_submit.status_code, 409)  # Claude still running

        self.run_terminal(terminal["session_id"], ["write-result", "exit"], b"BYE")
        self.wait_session_end(terminal["session_id"])

        details = wait_for(
            lambda: (lambda d: d if d["executions"][0]["status"] == "awaiting_review" else None)(
                self.client.get(f"/api/v1/tasks/{req_id}/executions").json()
            )
        )
        # Process exit does NOT complete the task.
        self.assertEqual(details["task"]["status"], "running")
        self.assertTrue(details["result_preview"]["exists"])
        self.assertIn("Did the work", details["result_preview"]["content"])

        short = self.client.post(
            f"/api/v1/tasks/{req_id}/execution/submit", json={"result_summary": "ok"}, headers=ORIGIN
        )
        self.assertEqual(short.status_code, 422)

        submitted = self.client.post(
            f"/api/v1/tasks/{req_id}/execution/submit",
            json={"result_summary": "Requirements reviewed and accepted."},
            headers=ORIGIN,
        )
        self.assertEqual(submitted.status_code, 200, submitted.text)
        self.assertEqual(submitted.json()["task"]["status"], "completed")
        self.assertEqual(submitted.json()["unlocked_tasks"], [arch_id])

        duplicate_submit = self.client.post(
            f"/api/v1/tasks/{req_id}/execution/submit",
            json={"result_summary": "Requirements reviewed and accepted."},
            headers=ORIGIN,
        )
        self.assertEqual(duplicate_submit.status_code, 409)

        # Failure + retry on the next task, after stopping the session.
        self.client.post(f"/api/v1/tasks/{arch_id}/execution/prepare", json={}, headers=ORIGIN)
        terminal = self.client.post(f"/api/v1/tasks/{arch_id}/execution/start", headers=ORIGIN).json()

        busy = self.client.post(f"/api/v1/tasks/{arch_id}/execution/fail", json={"reason": "bad"}, headers=ORIGIN)
        self.assertEqual(busy.status_code, 409)

        self.client.post(f"/api/v1/terminal/sessions/{terminal['session_id']}/stop", headers=ORIGIN)
        self.wait_session_end(terminal["session_id"])

        failed = self.client.post(
            f"/api/v1/tasks/{arch_id}/execution/fail", json={"reason": "Design incomplete"}, headers=ORIGIN
        )
        self.assertEqual(failed.status_code, 200, failed.text)
        self.assertEqual(failed.json()["task"]["status"], "failed")

        retried = self.client.post(f"/api/v1/tasks/{arch_id}/retry", headers=ORIGIN)
        self.assertEqual(retried.status_code, 200, retried.text)
        self.assertEqual(retried.json()["task"]["status"], "queued")

        # Cancel returns a running task to the queue.
        self.client.post(f"/api/v1/tasks/{arch_id}/execution/prepare", json={}, headers=ORIGIN)
        terminal = self.client.post(f"/api/v1/tasks/{arch_id}/execution/start", headers=ORIGIN).json()
        cancelled = self.client.post(
            f"/api/v1/tasks/{arch_id}/execution/cancel", json={"reason": "Changed my mind"}, headers=ORIGIN
        )
        self.assertEqual(cancelled.status_code, 200, cancelled.text)
        self.assertEqual(cancelled.json()["task"]["status"], "queued")
        self.assertEqual(cancelled.json()["task"]["attempt_count"], 2)  # failed + cancelled

        history = self.client.get(f"/api/v1/tasks/{arch_id}/executions").json()["executions"]
        self.assertEqual([h["status"] for h in history], ["cancelled", "failed"])

        # High-risk task needs explicit acknowledgement; dependencies first.
        impl_id = plan_id[:8] + "-impl"
        blocked = self.client.post(f"/api/v1/tasks/{impl_id}/execution/prepare", json={}, headers=ORIGIN)
        self.assertEqual(blocked.status_code, 409)
        self.assertIn("Waiting for dependencies", blocked.json()["detail"])

        events = self.client.get(f"/api/v1/orchestration/runs/{plan_id}/events").json()["items"]
        types = {event["event_type"] for event in events}
        for expected in ("plan_approved", "task_execution_started", "claude_task_session_ended",
                         "task_result_submitted", "task_completed", "task_failed",
                         "task_retry_queued", "task_cancelled", "dependency_satisfied"):
            self.assertIn(expected, types)

    def test_sensitive_task_requires_acknowledgement(self):
        plan_id = self.create_imported_plan()
        self.client.post(f"/api/v1/orchestration/runs/{plan_id}/approve", json={}, headers=ORIGIN)

        # Make the high-risk implementation task eligible by completing its chain.
        for suffix in ("req", "arch"):
            task_id = f"{plan_id[:8]}-{suffix}"
            self.client.post(f"/api/v1/tasks/{task_id}/execution/prepare", json={}, headers=ORIGIN)
            terminal = self.client.post(f"/api/v1/tasks/{task_id}/execution/start", headers=ORIGIN).json()
            self.client.post(f"/api/v1/terminal/sessions/{terminal['session_id']}/stop", headers=ORIGIN)
            self.wait_session_end(terminal["session_id"])
            done = self.client.post(
                f"/api/v1/tasks/{task_id}/execution/submit",
                json={"result_summary": "Reviewed and accepted by operator."},
                headers=ORIGIN,
            )
            self.assertEqual(done.status_code, 200, done.text)

        impl_id = f"{plan_id[:8]}-impl"
        refused = self.client.post(f"/api/v1/tasks/{impl_id}/execution/prepare", json={}, headers=ORIGIN)
        self.assertEqual(refused.status_code, 428)

        accepted = self.client.post(
            f"/api/v1/tasks/{impl_id}/execution/prepare",
            json={"acknowledge_sensitive": True},
            headers=ORIGIN,
        )
        self.assertEqual(accepted.status_code, 201, accepted.text)
        self.assertIn("Software Developer", Path(accepted.json()["instruction_file"]).read_text())

    def test_rejection_cancels_tasks(self):
        plan_id = self.create_imported_plan()
        rejected = self.client.post(
            f"/api/v1/orchestration/runs/{plan_id}/reject",
            json={"comment": "Scope too large"},
            headers=ORIGIN,
        )
        self.assertEqual(rejected.status_code, 200, rejected.text)
        self.assertEqual(rejected.json()["status"], "rejected")

        tasks = self.client.get(f"/api/v1/orchestration/runs/{plan_id}/tasks").json()["items"]
        self.assertTrue(all(t["status"] == "cancelled" for t in tasks))

        plans = self.client.get("/api/v1/orchestration/plans").json()["items"]
        entry = next(item for item in plans if item["plan_id"] == plan_id)
        self.assertEqual(entry["status"], "rejected")
        self.assertEqual(entry["decision_comment"], "Scope too large")

    def test_existing_endpoints_still_work(self):
        for path in ("/health", "/api/v1/agents/monitor", "/api/v1/agents", "/api/v1/tasks", "/api/v1/events"):
            self.assertEqual(self.client.get(path).status_code, 200, path)

        monitor = self.client.get("/api/v1/agents/monitor").json()
        self.assertEqual(monitor["registered_agents"], 6)
        self.assertTrue(all(a["execution"]["manual_execution_available"] for a in monitor["agents"]))
        self.assertFalse(monitor["automatic_execution_enabled"])


if __name__ == "__main__":
    unittest.main()
