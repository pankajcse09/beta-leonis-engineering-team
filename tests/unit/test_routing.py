import unittest

from beta_leonis.orchestration import routing
from beta_leonis.orchestration.routing import ADVANCE, HUMAN, REWORK
from tests.unit.test_orchestrator import DONE_TO_IMPL, tasks

OWASP_OK = "".join(f"BETA-LEONIS-OWASP: {category} PASS\n" for category in routing.OWASP)


def report(*findings, risk="LOW", owasp=OWASP_OK):
    return "".join(f"BETA-LEONIS-FINDING: {item}\n" for item in findings) + owasp + f"BETA-LEONIS-RISK: {risk}\n"


class RoutingTests(unittest.TestCase):
    def route(self, text, held="review", gate=(), sent=frozenset(), **statuses):
        statuses = {**DONE_TO_IMPL, "review": "completed", "qa": "blocked", held: "running", **statuses}
        items = tasks(**statuses)
        task = next(item for item in items if item["task_id"] == held)
        return routing.route(task, items, text, list(gate), sent)

    def test_clean_report_advances(self):
        self.assertEqual(self.route(report()).action, ADVANCE)
        self.assertEqual(self.route(report("CODE LOW: rename a variable")).action, ADVANCE)

    def test_each_cause_goes_to_the_responsible_agent(self):
        for finding, target in (
            ("DESIGN HIGH: wrong data model", "arch"),
            ("CODE MEDIUM: wrong total", "impl"),
            ("SECURITY HIGH: no access check", "impl"),
        ):
            result = self.route(report(finding, risk=finding.split()[1].strip(":")))
            self.assertEqual((result.action, result.target_task_id), (REWORK, target), finding)
        # QA finds a gap in its own tests: QA does it again, not the Developer.
        result = self.route(report("TEST HIGH: no error case"), held="qa")
        self.assertEqual((result.action, result.target_task_id), (REWORK, "qa"))

    def test_test_gap_is_passed_to_qa_that_has_not_run_yet(self):
        result = self.route(report("TEST MEDIUM: no test for refunds"))
        self.assertEqual((result.action, result.notes), (ADVANCE, {"qa": ["[TEST MEDIUM] no test for refunds"]}))

    def test_several_causes_start_at_the_root_and_keep_their_own_notes(self):
        result = self.route(report("CODE HIGH: a", "DESIGN MEDIUM: b", "TEST MEDIUM: c", risk="HIGH"))
        self.assertEqual(result.target_task_id, "arch")
        self.assertEqual(
            result.notes, {"impl": ["[CODE HIGH] a"], "arch": ["[DESIGN MEDIUM] b"], "qa": ["[TEST MEDIUM] c"]}
        )

    def test_human_decides_when_it_is_critical_or_unclear(self):
        for text in (
            report("SECURITY CRITICAL: open admin API", risk="HIGH"),
            report(risk="CRITICAL"),
            report("CODE MEDIUM: a", risk="HIGH"),
            report(risk="HIGH"),                                      # no finding explains it
            report("something is off"),                               # cannot be routed
            report("STYLE HIGH: no such cause"),
            report(owasp=OWASP_OK.replace("BETA-LEONIS-OWASP: A05 PASS\n", "")),
            report(owasp=OWASP_OK.replace("A05 PASS", "A05 FAIL")),   # failed, nothing to fix named
            "no report at all",
        ):
            result = self.route(text)
            self.assertEqual(result.action, HUMAN, text)
            self.assertIn("review", result.reason)

    def test_security_gate(self):
        owasp = {"rule": "owasp", "message": "OWASP A05 Injection: SQL in db.py:1.", "keys": ["k1"]}
        secret = {"rule": "secrets", "message": "Possible secrets in: a.py.", "keys": ["k2"]}
        # A code pattern goes back to the developer, even if the report is clean.
        result = self.route(report(), gate=[owasp])
        self.assertEqual((result.action, result.target_task_id, result.keys), (REWORK, "impl", ["k1"]))
        self.assertEqual(self.route("", held="impl", gate=[owasp]).target_task_id, "impl")
        # The same pattern after rework, and any leaked secret, go to the human.
        self.assertEqual(self.route(report(), gate=[owasp], sent={"k1"}).action, HUMAN)
        self.assertEqual(self.route(report(), gate=[secret, owasp]).action, HUMAN)

    def test_only_reviewer_and_qa_reports_are_routed(self):
        self.assertEqual(self.route(report("DESIGN HIGH: x"), held="impl").action, ADVANCE)

    def test_plan_without_the_responsible_agent_goes_to_the_human(self):
        items = [item for item in tasks(**DONE_TO_IMPL, review="running") if item["task_id"] != "arch"]
        held = next(item for item in items if item["task_id"] == "review")
        self.assertEqual(routing.route(held, items, report("DESIGN HIGH: x", risk="HIGH"), []).action, HUMAN)


if __name__ == "__main__":
    unittest.main()
