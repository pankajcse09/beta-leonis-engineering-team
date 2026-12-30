import tempfile
import unittest

from pathlib import Path

from beta_leonis.orchestration.guardrails import BaselineStore, check_scope, scan_project, take_snapshot

FAKE_KEY = "AK" + "IA" + "ABCDEFGHIJKLMNOP"


class GuardrailTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "workspace"
        self.root.mkdir()
        self.store = BaselineStore(Path(folder.name) / "guardrails")
        self.write("app.py", "print('hello')\n")
        self.write(".beta-leonis/approved/SRS.md", "# Approved\n")

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def rules_after(self, agent, change):
        before = take_snapshot(self.root)
        change()
        after = take_snapshot(self.root)
        findings = [*check_scope(agent, "t", self.root, before, after), *scan_project(self.root, after)]
        self.text = " ".join(finding.message for finding in findings)
        return [finding.rule for finding in findings]

    def test_normal_work_passes(self):
        self.assertEqual(self.rules_after("developer", lambda: self.write("app.py", "print('new')\n")), [])
        report = ".beta-leonis/tasks/t/RESULT.md"
        self.assertEqual(self.rules_after("code_reviewer", lambda: self.write(report, "done")), [])
        self.assertEqual(self.rules_after("qa_engineer", lambda: self.write("node_modules/x/Dockerfile", "x")), [])

    def test_reviewer_must_not_change_files(self):
        self.assertEqual(self.rules_after("code_reviewer", lambda: self.write("app.py", "x")), ["read_only_agent"])
        self.assertEqual(
            self.rules_after("code_reviewer", lambda: (self.root / "app.py").unlink()), ["read_only_agent"]
        )

    def test_approved_documents_are_fixed(self):
        change = lambda: self.write(".beta-leonis/approved/SRS.md", "# Edited\n")  # noqa: E731
        self.assertEqual(self.rules_after("developer", change), ["approved_inputs"])

    def scan(self, accepted=frozenset()):
        return scan_project(self.root, take_snapshot(self.root), accepted)

    def test_secrets_are_found_but_never_repeated(self):
        self.write("conf.py", FAKE_KEY)
        self.write("api/.env", "A=1")
        self.write(".env.example", "A=")
        (finding,) = self.scan()
        self.assertEqual(
            finding.message, "Possible secrets in: api/.env (a secret file), conf.py (an AWS access key)."
        )
        self.assertNotIn(FAKE_KEY, str(finding.public()))

    def test_accepted_findings_stay_accepted_but_new_ones_do_not(self):
        self.write("conf.py", FAKE_KEY)
        accepted = set(self.scan()[0].keys)
        self.write("conf.py", f"# moved\n{FAKE_KEY}")
        self.assertEqual(self.scan(accepted), [])
        self.write("conf.py", FAKE_KEY.replace("ABC", "XYZ"))
        self.assertEqual([f.rule for f in self.scan(accepted)], ["secrets"])

    def test_owasp_patterns(self):
        risky = {
            "a.py": 'cur.execute(f"SELECT * FROM t WHERE id={x}")',
            "b.py": 'cur.execute("SELECT * FROM t WHERE id=%s" % x)',
            "c.js": "db.query(`SELECT * FROM t WHERE id=${id}`)",
            "D.java": 'em.createQuery("from T where id=" + id)',
            "e.py": "subprocess.run(cmd, shell=True)",
            "f.py": "data = pickle.loads(body)",
            "g.py": "requests.get(url, verify=False)",
            "h.py": 'app.add_middleware(CORSMiddleware, allow_origins=["*"])',
            "i.py": 'jwt.decode(t, options={"verify_signature": False})',
            "j.py": "digest = hashlib.md5(password)",
        }
        for name, line in risky.items():
            self.write(name, line + "\n")
            found = " ".join(f.message for f in self.scan() if f.rule == "owasp")
            self.assertIn(f"{name}:1", found, line)
            (self.root / name).unlink()

    def test_safe_code_passes(self):
        self.write("ok.py", "\n".join([
            'cur.execute("SELECT * FROM t WHERE id = ?", (x,))',
            'cur.execute("SELECT * FROM t WHERE id = %s", (x,))',
            "# subprocess.run(cmd, shell=True)",
            "yaml.load(text, Loader=yaml.SafeLoader)",
            "model.eval()",
            'allow_origins=["https://example.com"]',
        ]))
        self.write("notes.md", "never call eval(x) or use shell=True")
        self.assertEqual(self.scan(), [])

    def test_agents_do_not_write_into_other_reports(self):
        change = lambda: self.write(".beta-leonis/tasks/other/RESULT.md", "hi")  # noqa: E731
        self.assertEqual(self.rules_after("developer", change), ["hub_only"])

    def test_delivery_files_belong_to_devops(self):
        for index, name in enumerate(("Dockerfile", ".github/workflows/ci.yml", "infra/main.tf")):
            self.assertEqual(self.rules_after("developer", lambda n=name: self.write(n, "x")), ["delivery_files"])
            self.assertEqual(self.rules_after("devops_engineer", lambda n=name: self.write(n, "y")), [], index)

    def test_mass_deletion(self):
        for number in range(20):
            self.write(f"src/f{number}.py", "x")

        def delete(count, start=0):
            for number in range(start, start + count):
                (self.root / f"src/f{number}.py").unlink()

        self.assertEqual(self.rules_after("developer", lambda: delete(5)), [])
        self.assertEqual(self.rules_after("developer", lambda: delete(10, 5)), ["mass_deletion"])

    def test_links_are_not_followed(self):
        outside = self.root.parent / "outside"
        outside.mkdir()
        (outside / "key.txt").write_text(FAKE_KEY)
        link = self.root / "link"
        self.assertEqual(self.rules_after("developer", lambda: link.symlink_to(outside)), ["workspace_scope"])

    def check(self, execution, agent="developer"):
        return [finding.rule for finding in self.store.check(execution, agent, "t", self.root)]

    def test_a_check_that_cannot_run_stops_the_work(self):
        self.assertEqual(self.check("abc"), ["check_failed"])
        self.store.capture("abc", self.root)
        self.assertEqual(self.check("abc"), [])

    def test_refused_changes_must_be_undone(self):
        self.store.capture("first", self.root)
        self.write("Dockerfile", "FROM x")
        self.assertEqual(self.check("first"), ["delivery_files"])
        # Sent back: leaving the refused change in place is found again.
        self.store.capture("second", self.root, "first")
        self.assertEqual(self.check("second"), ["delivery_files"])
        (self.root / "Dockerfile").unlink()
        self.assertEqual(self.check("second"), [])


if __name__ == "__main__":
    unittest.main()
