import unittest

from tests.integration.test_api_workflow import EVIL, ORIGIN, ApiHelpers


class DeletePlanTests(ApiHelpers, unittest.TestCase):
    def delete(self, plan_id, headers=ORIGIN):
        return self.client.delete(f"/api/v1/orchestration/plans/{plan_id}", headers=headers)

    def test_delete_imported_plan_removes_everything_but_workspace(self):
        plan_id = self.create_imported_plan()
        workspace = self.client.get(f"/api/v1/orchestration/planning/{plan_id}").json()["workspace"]

        self.assertEqual(self.delete(plan_id, headers=EVIL).status_code, 403)

        response = self.delete(plan_id)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertGreater(response.json()["deleted"]["tasks"], 0)

        self.assertEqual(self.client.get(f"/api/v1/orchestration/plans/{plan_id}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/orchestration/runs/{plan_id}").status_code, 404)
        plans = self.client.get("/api/v1/orchestration/plans").json()["items"]
        self.assertNotIn(plan_id, [item["plan_id"] for item in plans])
        tasks = self.client.get("/api/v1/tasks", params={"plan_id": plan_id}).json()
        self.assertEqual(tasks.get("items", tasks.get("tasks", [])), [])

        from pathlib import Path
        self.assertTrue(Path(workspace).exists(), "workspace files must be kept")

        self.assertEqual(self.delete(plan_id).status_code, 404)

    def test_browser_preflight_allows_delete_from_dashboard_only(self):
        preflight = {"access-control-request-method": "DELETE"}
        ok = self.client.options("/api/v1/orchestration/plans/abc", headers={**ORIGIN, **preflight})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertIn("DELETE", ok.headers["access-control-allow-methods"])
        bad = self.client.options("/api/v1/orchestration/plans/abc", headers={**EVIL, **preflight})
        self.assertNotEqual(bad.headers.get("access-control-allow-origin"), EVIL["origin"])

    def test_cannot_delete_while_planning_session_runs(self):
        planning_id = self.prepare(project_name="Busy")["planning_id"]
        session = self.client.post(
            f"/api/v1/orchestration/planning/{planning_id}/session", headers=ORIGIN
        ).json()
        try:
            response = self.delete(planning_id)
            self.assertEqual(response.status_code, 409, response.text)
        finally:
            self.client.post(f"/api/v1/terminal/sessions/{session['session_id']}/stop", headers=ORIGIN)
            self.wait_session_end(session["session_id"])
        self.assertEqual(self.delete(planning_id).status_code, 200)

    def test_cannot_delete_with_running_task(self):
        plan_id = self.create_imported_plan()
        approved = self.client.post(
            f"/api/v1/orchestration/runs/{plan_id}/approve", json={"comment": "ok"}, headers=ORIGIN
        )
        self.assertEqual(approved.status_code, 200, approved.text)
        queue = self.client.get("/api/v1/execution/queue").json()["items"]
        task = next(item["task"] for item in queue
                    if item["task"]["plan_id"] == plan_id and item["eligibility"]["eligible"])
        base = f"/api/v1/tasks/{task['task_id']}/execution"
        self.assertEqual(self.client.post(f"{base}/prepare", json={"acknowledge_sensitive": True}, headers=ORIGIN).status_code, 201)
        started = self.client.post(f"{base}/start", headers=ORIGIN)
        self.assertEqual(started.status_code, 201, started.text)
        session_id = started.json()["session_id"]

        self.assertEqual(self.delete(plan_id).status_code, 409)

        self.client.post(f"/api/v1/terminal/sessions/{session_id}/stop", headers=ORIGIN)
        self.wait_session_end(session_id)
        # Session gone but task still running: still refused until resolved.
        self.assertEqual(self.delete(plan_id).status_code, 409)
        cancelled = self.client.post(f"{base}/cancel", json={"reason": "cleanup"}, headers=ORIGIN)
        self.assertEqual(cancelled.status_code, 200, cancelled.text)
        self.assertEqual(self.delete(plan_id).status_code, 200)
