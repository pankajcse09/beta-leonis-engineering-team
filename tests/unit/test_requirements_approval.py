import tempfile
import unittest

from pathlib import Path

from beta_leonis.orchestration.guardrails import GuardrailError
from beta_leonis.orchestration.requirements_approval import (
    describe_changes,
    parse_change_request,
    read_requirements,
    restore_requirements,
)

PLAN_BUILDER = {"workflow_mode": "gated_auto"}
BUSINESS = {"workflow_mode": "business_gated"}
TASKS = [{"task_id": "p-req", "assigned_agent_id": "product_manager"}]


class RequirementsApprovalTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.root = self.base / "workspace"
        self.write("docs/requirements/requirements.md", "one\ntwo\n")
        self.write("docs/requirements/more/stories.md", "story\n")
        self.write(".beta-leonis/approved/SRS.md", "srs\n")
        self.write(".beta-leonis/tasks/p-req/RESULT.md", "result\n")
        self.write("src/app.py", "code\n")

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def read(self, plan=PLAN_BUILDER):
        return read_requirements(self.root, plan, TASKS)

    def test_covers_the_documents_of_each_kind_of_plan(self):
        self.assertEqual(
            sorted(self.read()),
            [
                ".beta-leonis/approved/SRS.md",
                ".beta-leonis/tasks/p-req/RESULT.md",
                "docs/requirements/more/stories.md",
                "docs/requirements/requirements.md",
            ],
        )
        self.assertEqual(sorted(self.read(BUSINESS)), [".beta-leonis/approved/SRS.md"])

    def test_describes_every_kind_of_change(self):
        before = self.read()
        self.write("src/app.py", "changed code\n")
        self.assertEqual(describe_changes(before, self.read()), [])
        self.write("docs/requirements/requirements.md", "one\n2\n")
        self.write("docs/requirements/new.md", "new\n")
        (self.root / "docs/requirements/more/stories.md").unlink()
        changes = {item["path"].rsplit("/", 1)[-1]: item for item in describe_changes(before, self.read())}
        self.assertEqual(
            {name: item["status"] for name, item in changes.items()},
            {"requirements.md": "changed", "new.md": "added", "stories.md": "deleted"},
        )
        self.assertIn("-two\n+2", changes["requirements.md"]["diff"])

    def test_restores_exactly_and_never_writes_through_a_link(self):
        before = self.read()
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "requirements.md").write_text("mine")
        (self.root / "docs/requirements").rename(self.root / "moved")
        (self.root / "docs/requirements").symlink_to(outside)
        (self.root / ".beta-leonis/approved/SRS.md").unlink()
        (self.root / ".beta-leonis/approved/SRS.md").mkdir()
        self.write(".beta-leonis/approved/SRS.md/odd.txt", "x")
        self.assertIn("docs/requirements", self.read())

        restore_requirements(self.root, PLAN_BUILDER, TASKS, before)
        self.assertEqual(self.read(), before)
        self.assertEqual((outside / "requirements.md").read_text(), "mine")
        self.assertEqual((self.root / "src/app.py").read_text(), "code\n")

    def test_refuses_what_it_cannot_cover(self):
        self.write("docs/requirements/big.md", "x" * (1024 * 1024 + 1))
        with self.assertRaises(GuardrailError):
            self.read()

    def test_change_request(self):
        self.assertIsNone(parse_change_request("Add BETA-LEONIS-CHANGE-REQUEST: x to the file"))
        self.assertEqual(
            parse_change_request("done\nBETA-LEONIS-CHANGE-REQUEST: a\nbeta-leonis-change-request: b\n"), "a\nb"
        )


if __name__ == "__main__":
    unittest.main()
