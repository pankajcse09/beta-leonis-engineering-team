import unittest

from beta_leonis.orchestration import workflow_policy as wf


def task(agent, status="queued", task_id="t"):
    return {"task_id": task_id, "assigned_agent_id": agent, "status": status, "plan_id": "p"}


class WorkflowPolicyTests(unittest.TestCase):
    gated = {"workflow_mode": "gated_auto", "requirements_status": None}

    def test_parse_result_status(self):
        self.assertEqual(wf.parse_result_status(None), (None, ""))
        self.assertEqual(wf.parse_result_status("# done\nno marker"), (None, ""))
        self.assertEqual(wf.parse_result_status("x\nBETA-LEONIS-STATUS: COMPLETE\n")[0], "COMPLETE")
        self.assertEqual(
            wf.parse_result_status("beta-leonis-status: blocked: needs DB access"),
            ("BLOCKED", "needs DB access"),
        )
        # The last status line wins.
        self.assertEqual(
            wf.parse_result_status("BETA-LEONIS-STATUS: BLOCKED: x\n...\nBETA-LEONIS-STATUS: COMPLETE")[0],
            "COMPLETE",
        )
        # The marker used before the rename is still accepted.
        self.assertEqual(wf.parse_result_status("done\nJARVIS-STATUS: COMPLETE\n")[0], "COMPLETE")
        # A marker mentioned mid-sentence does not count.
        self.assertIsNone(wf.parse_result_status("Write BETA-LEONIS-STATUS: COMPLETE at the end")[0])

    def test_parse_result_risk(self):
        self.assertEqual(wf.parse_result_risk(None), (None, ""))
        self.assertEqual(wf.parse_result_risk("The risk is HIGH"), (None, ""))
        self.assertEqual(wf.parse_result_risk("BETA-LEONIS-RISK: NONE\nBETA-LEONIS-STATUS: COMPLETE"), ("NONE", ""))
        self.assertEqual(
            wf.parse_result_risk("beta-leonis-risk: high: SQL injection\nBETA-LEONIS-STATUS: COMPLETE"),
            ("HIGH", "SQL injection"),
        )
        # The highest line wins, so a later mild line cannot hide it.
        self.assertEqual(
            wf.parse_result_risk("BETA-LEONIS-RISK: CRITICAL - open admin API\nBETA-LEONIS-RISK: LOW"),
            ("CRITICAL", "open admin API"),
        )
        # An invented level is not a rating.
        self.assertIsNone(wf.parse_result_risk("BETA-LEONIS-RISK: ACCEPTABLE")[0])

    def test_risk_stop_reason(self):
        review = task("code_reviewer", task_id="p-review")
        for level in ("NONE", "LOW", "MEDIUM"):
            self.assertIsNone(wf.risk_stop_reason(review, f"BETA-LEONIS-RISK: {level}"))
        for level in ("HIGH", "CRITICAL"):
            self.assertEqual(
                wf.risk_stop_reason(review, f"BETA-LEONIS-RISK: {level}: data loss"),
                f"p-review reported {level} risk: data loss",
            )
        # No rating stops the chain too.
        self.assertIn("without a valid 'BETA-LEONIS-RISK'", wf.risk_stop_reason(review, "All good."))
        # Only the reviewer has to rate risk.
        self.assertIsNone(wf.risk_stop_reason(task("developer"), "BETA-LEONIS-RISK: HIGH"))

    def test_requirements_state(self):
        self.assertEqual(wf.requirements_state({"workflow_mode": None}, {}), wf.REQ_NOT_APPLICABLE)
        self.assertEqual(wf.requirements_state(self.gated, {}), wf.REQ_NOT_REQUIRED)
        self.assertEqual(wf.requirements_state(self.gated, {"completed": 1, "running": 1}), wf.REQ_IN_PROGRESS)
        self.assertEqual(wf.requirements_state(self.gated, {"completed": 2, "cancelled": 1}), wf.REQ_PENDING_REVIEW)
        approved = {**self.gated, "requirements_status": "approved"}
        self.assertEqual(wf.requirements_state(approved, {"completed": 1}), wf.REQ_APPROVED)

    def test_gate_and_auto_agents(self):
        arch = task("solution_architect")
        pm = task("product_manager")
        ops = task("devops_engineer")
        self.assertIsNone(wf.gate_reason({"workflow_mode": None}, arch, wf.REQ_NOT_APPLICABLE))
        self.assertIsNone(wf.gate_reason(self.gated, pm, wf.REQ_IN_PROGRESS))
        self.assertIn("requirements approval", wf.gate_reason(self.gated, arch, wf.REQ_PENDING_REVIEW))
        self.assertIsNotNone(wf.gate_reason(self.gated, ops, wf.REQ_IN_PROGRESS))
        self.assertIsNone(wf.gate_reason(self.gated, arch, wf.REQ_APPROVED))

        self.assertTrue(wf.is_auto_task(self.gated, arch))
        self.assertTrue(wf.is_auto_task(self.gated, task("qa_engineer")))
        self.assertFalse(wf.is_auto_task(self.gated, pm))
        self.assertFalse(wf.is_auto_task(self.gated, ops))
        self.assertFalse(wf.is_auto_task({"workflow_mode": None}, arch))

    def test_chain_summary(self):
        plan = {**self.gated, "requirements_status": "approved", "auto_paused_reason": None}
        tasks = [
            task("product_manager", "completed", "a"),
            task("solution_architect", "completed", "b"),
            task("developer", "queued", "c"),
            task("devops_engineer", "blocked", "d"),
        ]
        summary = wf.chain_summary(plan, tasks, wf.REQ_APPROVED)
        self.assertEqual(summary["chain_state"], "running")
        self.assertEqual((summary["auto_completed"], summary["auto_total"]), (1, 2))

        tasks[2]["status"] = "completed"
        self.assertEqual(wf.chain_summary(plan, tasks, wf.REQ_APPROVED)["chain_state"], "manual_devops")

        paused = {**plan, "auto_paused_reason": "stopped"}
        tasks[2]["status"] = "queued"
        self.assertEqual(wf.chain_summary(paused, tasks, wf.REQ_APPROVED)["chain_state"], "paused")
        self.assertEqual(
            wf.chain_summary(plan, tasks, wf.REQ_PENDING_REVIEW)["chain_state"],
            "awaiting_requirements_approval",
        )


if __name__ == "__main__":
    unittest.main()
