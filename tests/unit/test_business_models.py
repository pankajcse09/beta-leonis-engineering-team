"""Deterministic business-workflow helpers: validation, traceability,
version diffs, Markdown artifacts, policy and headless output parsing."""

import unittest

from jarvis_factory.integrations.claude_headless import HeadlessError, extract_json_object
from jarvis_factory.orchestration import business_models as bm
from jarvis_factory.orchestration import workflow_policy as wf


def document(**overrides):
    doc = {
        "business_objectives": [{"id": "BO-1", "objective": "Manage employees"},
                                {"id": "BO-2", "objective": "Report on headcount"}],
        "capabilities": [{"id": "CAP-1", "name": "Records", "objective_ids": ["BO-1"]},
                         {"id": "CAP-2", "name": "Reporting", "objective_ids": ["BO-2"]}],
        "functional_requirements": [
            {"id": "FR-001", "title": "Add employee", "priority": "must", "status": "confirmed",
             "acceptance_criteria": ["Saved"], "capability_id": "CAP-1", "dependencies": []},
            {"id": "FR-002", "title": "Headcount report", "priority": "should", "status": "assumption",
             "acceptance_criteria": ["Shown"], "capability_id": "CAP-2", "dependencies": []},
        ],
        "non_functional_requirements": [
            {"id": "NFR-001", "title": "Fast", "status": "confirmed", "measure": None, "acceptance_criteria": []},
        ],
        "user_stories": [
            {"id": "US-001", "role": "HR", "capability": "add", "benefit": "b", "requirement_ids": ["FR-001"],
             "acceptance_criteria": [{"id": "AC-001", "text": "t"}]},
        ],
        "assumptions": [{"id": "AS-1", "text": "200 staff"}],
        "open_questions": [{"id": "OQ-1", "question": "Availability?"}],
    }
    doc.update(overrides)
    return bm.RequirementsDocument.model_validate(doc).model_dump(mode="json")


class RequirementsValidationTests(unittest.TestCase):
    def test_valid_document_with_warnings(self):
        result = bm.validate_requirements(document())
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["coverage"], "complete")
        self.assertTrue(any("NFR-001" in w for w in result["warnings"]))  # confirmed without a measure
        self.assertTrue(any("FR-002" in w for w in result["warnings"]))   # requirement without story

    def test_structural_errors(self):
        doc = document()
        doc["user_stories"][0]["requirement_ids"] = ["FR-999"]
        doc["functional_requirements"][1]["id"] = "FR-001"
        doc["functional_requirements"][0]["acceptance_criteria"] = []
        errors = bm.validate_requirements(doc)["errors"]
        self.assertTrue(any("Duplicate ID FR-001" in e for e in errors))
        self.assertTrue(any("unknown requirement FR-999" in e for e in errors))
        self.assertTrue(any("no acceptance criteria" in e for e in errors))
        self.assertTrue(bm.validate_requirements(document(functional_requirements=[], user_stories=[]))["errors"])

    def test_traceability_and_coverage(self):
        doc = document()
        doc["functional_requirements"][1]["acceptance_criteria"] = []
        trace = bm.traceability(doc)
        self.assertEqual(trace["objectives_total"], 2)
        self.assertEqual(trace["uncovered_objectives"], ["BO-2"])
        row = next(r for r in trace["rows"] if r["requirement_id"] == "FR-001")
        self.assertEqual((row["capability_id"], row["story_ids"], row["criteria_count"]), ("CAP-1", ["US-001"], 2))
        self.assertEqual(bm.validate_requirements(doc)["coverage"], "partial")

    def test_stats_count_unconfirmed_assumptions(self):
        stats = bm.requirements_stats(document())
        self.assertEqual(stats["functional_requirements"], 2)
        self.assertEqual(stats["acceptance_criteria"], 3)
        self.assertEqual(stats["unconfirmed_assumptions"], 2)  # AS-1 and FR-002

    def test_normalisation_never_promotes_uncertain_items(self):
        fr = bm.FunctionalRequirement(id="FR-1", title="x", priority="Must have", status="maybe")
        self.assertEqual((fr.priority, fr.status), ("must", "assumption"))

    def test_requirements_diff(self):
        before = document()
        after = document()
        after["functional_requirements"].append(dict(after["functional_requirements"][0], id="FR-003", title="New"))
        after["functional_requirements"][0]["title"] = "Add employee record"
        changes = bm.diff_requirements(before, after)
        self.assertIn({"section": "Functional requirements", "type": "added", "item": "FR-003 New"}, changes)
        self.assertIn({"section": "Functional requirements", "type": "changed", "item": "FR-001 Add employee record"},
                      changes)


class BusinessPlanTests(unittest.TestCase):
    def plan(self, **priorities):
        return bm.BusinessPlanContent.model_validate({
            "title": "HR",
            "scope": {"in_scope": ["Records"], "out_of_scope": ["Payroll"]},
            "priorities": {"must_have": ["Records"], "should_have": ["Reports"], **priorities},
        }).model_dump(mode="json")

    def test_diff_reports_additions_removals_and_priority_moves(self):
        before = self.plan()
        after = self.plan(must_have=["Records", "Reports"], should_have=[])
        after["scope"]["out_of_scope"] = []
        changes = bm.diff_business_plans(before, after)
        self.assertIn({"section": "Priorities", "type": "reprioritized", "item": "Reports",
                       "before": "Should have", "after": "Must have"}, changes)
        self.assertIn({"section": "Out of scope", "type": "removed", "item": "Payroll"}, changes)
        self.assertEqual(bm.diff_business_plans(None, after), [])

    def test_lists_are_cleaned(self):
        plan = self.plan(must_have=["Records", "records ", "", "  Reports  "])
        self.assertEqual(plan["priorities"]["must_have"], ["Records", "Reports"])

    def test_markdown_artifacts(self):
        markdown = bm.render_business_plan_markdown(self.plan(), 3, "2026-12-24")
        self.assertIn("Version 3 · Approved 2026-12-24", markdown)
        srs = bm.render_srs_markdown(document(), title="HR", version=2, business_plan_version=3)
        self.assertIn("Requirements version 2 · based on business plan version 3", srs)
        self.assertIn("FR-001 — Add employee", srs)


class PolicyAndParsingTests(unittest.TestCase):
    def test_business_mode_requirements_state(self):
        plan = {"workflow_mode": "business_gated", "requirements_status": None}
        self.assertTrue(wf.is_gated(plan))
        self.assertEqual(wf.requirements_state(plan, {"completed": 1}), wf.REQ_IN_PROGRESS)
        plan["requirements_status"] = "pending_review"
        self.assertEqual(wf.requirements_state(plan, {"running": 1}), wf.REQ_PENDING_REVIEW)
        task = {"assigned_agent_id": "solution_architect"}
        self.assertIn("Requirements Review Center", wf.gate_reason(plan, task, wf.REQ_PENDING_REVIEW))
        plan["requirements_status"] = "approved"
        self.assertIsNone(wf.gate_reason(plan, task, wf.requirements_state(plan, {})))
        self.assertTrue(wf.is_managed_requirements_task(plan, {"assigned_agent_id": "product_manager"}))
        self.assertFalse(wf.is_managed_requirements_task({"workflow_mode": "gated_auto"},
                                                         {"assigned_agent_id": "product_manager"}))

    def test_extract_json_object(self):
        self.assertEqual(extract_json_object('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(extract_json_object('Here you go: {"a": {"b": 2}} done'), {"a": {"b": 2}})
        for bad in ("", "no json here", "{broken"):
            with self.assertRaises(HeadlessError):
                extract_json_object(bad)


if __name__ == "__main__":
    unittest.main()
