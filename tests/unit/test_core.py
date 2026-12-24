import asyncio
import json
import os
import sqlite3
import tempfile
import unittest

from pathlib import Path

from tests import FAKE_CLAUDE

from jarvis_factory.agents.cli_policies import AGENT_POLICIES, PLANNING_POLICY
from jarvis_factory.agents.workspace_manager import WorkspaceManager
from jarvis_factory.integrations.claude_cli import (
    ClaudeCli,
    TerminalSessionManager,
    build_child_env,
    resolve_executable,
)
from jarvis_factory.memory.task_queue import PlanAlreadyImported, TaskQueueStore
from jarvis_factory.orchestration.models import PlannedTask, TaskPlan
from jarvis_factory.orchestration.planner import TaskPlanner


def plan_document(tasks):
    return json.dumps({"tasks": tasks})


def task(task_id, agent="developer", depends_on=(), risk="medium"):
    return {
        "task_id": task_id,
        "title": f"Task {task_id}",
        "description": f"Description for task {task_id}.",
        "assigned_agent_id": agent,
        "depends_on": list(depends_on),
        "risk_level": risk,
    }


class WorkspaceManagerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "workspaces"
        self.manager = WorkspaceManager(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_rejects_invalid_and_traversal_names(self):
        for name in ("../escape", "a/b", "", ".hidden", "x" * 81, "with space"):
            with self.assertRaises(ValueError, msg=name):
                self.manager.create(name)

    def test_rejects_symlink_escape(self):
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        (self.manager.workspace_root / "planning-evil").symlink_to(outside)

        with self.assertRaises(RuntimeError):
            self.manager.create("planning-evil")

        with self.assertRaises(PermissionError):
            self.manager.resolve_existing("planning-evil")

    def test_subdirectory_validation(self):
        workspace = self.manager.create("project-x")
        nested = self.manager.subdirectory(workspace, ".jarvis", "tasks", "t-1")
        self.assertTrue(nested.is_relative_to(workspace))

        for bad in ("..", "a/b", "."):
            with self.assertRaises(ValueError):
                self.manager.subdirectory(workspace, bad)

        link = workspace / "linked"
        link.symlink_to(Path(self.tmp.name))
        with self.assertRaises(PermissionError):
            self.manager.subdirectory(workspace, "linked")

    def test_safe_file_refuses_symlink(self):
        workspace = self.manager.create("planning-y")
        (workspace / "plan.json").symlink_to("/etc/hosts")
        with self.assertRaises(PermissionError):
            self.manager.safe_file(workspace, "plan.json")

    def test_resolve_missing(self):
        with self.assertRaises(LookupError):
            self.manager.resolve_existing("planning-missing")


class PlanValidationTests(unittest.TestCase):
    def setUp(self):
        self.planner = TaskPlanner()
        self.objective = "Build a test application"

    def analyze(self, tasks):
        return self.planner.analyze_plan_json(self.objective, plan_document(tasks))

    def test_valid_plan(self):
        result = self.analyze([task("a", "product_manager"), task("b", depends_on=["a"])])
        self.assertTrue(result["valid"], result["errors"])

    def test_unknown_agent(self):
        result = self.analyze([task("a", "astronaut")])
        self.assertFalse(result["valid"])
        self.assertIn("Unknown Beta Leonis agent", result["errors"][0])

    def test_unknown_dependency(self):
        result = self.analyze([task("a", depends_on=["zzz"])])
        self.assertFalse(result["valid"])
        self.assertIn("Unknown dependency", result["errors"][0])

    def test_cycle(self):
        result = self.analyze([task("a", depends_on=["b"]), task("b", depends_on=["a"])])
        self.assertFalse(result["valid"])
        self.assertIn("Circular dependency", result["errors"][0])

    def test_bad_risk_and_id(self):
        result = self.analyze([task("bad id!", risk="extreme")])
        self.assertFalse(result["valid"])
        self.assertEqual(len(result["errors"]), 2)

    def test_duplicate_ids(self):
        result = self.analyze([task("a"), task("a")])
        self.assertFalse(result["valid"])
        self.assertIn("Duplicate task IDs", result["errors"][0])

    def test_not_json(self):
        result = self.planner.analyze_plan_json(self.objective, "no json here")
        self.assertFalse(result["valid"])


class TaskQueueMigrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "tasks.db"

    async def asyncTearDown(self):
        self.tmp.cleanup()

    async def test_migration_preserves_existing_rows(self):
        # Recreate the original (pre-migration) schema and a real row.
        with sqlite3.connect(self.db) as conn:
            conn.executescript("""
                CREATE TABLE plans (plan_id TEXT PRIMARY KEY, objective TEXT NOT NULL,
                    status TEXT NOT NULL, execution_status TEXT NOT NULL,
                    decision_comment TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE tasks (task_id TEXT PRIMARY KEY, plan_id TEXT NOT NULL,
                    title TEXT NOT NULL, description TEXT NOT NULL, assigned_agent_id TEXT NOT NULL,
                    depends_on TEXT NOT NULL, risk_level TEXT NOT NULL, status TEXT NOT NULL,
                    requires_approval INTEGER NOT NULL DEFAULT 1, attempt_count INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 3, last_error TEXT, created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL, started_at TEXT, completed_at TEXT,
                    FOREIGN KEY(plan_id) REFERENCES plans(plan_id) ON DELETE CASCADE);
                INSERT INTO plans VALUES ('legacyplan', 'Legacy objective', 'awaiting_approval',
                    'not_started', NULL, '2026-01-01T00:00:00', '2026-01-01T00:00:00');
                INSERT INTO tasks (task_id, plan_id, title, description, assigned_agent_id, depends_on,
                    risk_level, status, created_at, updated_at) VALUES ('legacy-1', 'legacyplan', 'T', 'D',
                    'developer', '[]', 'low', 'awaiting_approval', '2026-01-01T00:00:00', '2026-01-01T00:00:00');
            """)

        store = TaskQueueStore(str(self.db))
        await store.initialize()
        await store.initialize()  # idempotent

        with sqlite3.connect(self.db) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 3)
            plan_columns = {row[1] for row in conn.execute("PRAGMA table_info(plans)")}
            self.assertTrue(
                {"workflow_mode", "requirements_status", "auto_paused_reason"} <= plan_columns
            )
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            self.assertTrue({
                "business_plans", "business_plan_versions", "business_plan_approvals", "business_plan_messages",
                "requirements_specs", "requirements_versions", "requirements_approvals",
            } <= tables)

        stored = await store.get_plan("legacyplan")
        self.assertEqual(stored["status"], "awaiting_approval")
        self.assertIsNone(stored["project_name"])
        # Existing plans keep the manual workflow.
        self.assertIsNone(stored["workflow_mode"])
        self.assertEqual(len(await store.get_tasks(plan_id="legacyplan")), 1)

        plans = await store.list_plans()
        self.assertEqual(plans[0]["task_count"], 1)
        self.assertEqual(plans[0]["workflow_mode"], "manual")
        self.assertEqual(plans[0]["requirements_state"], "not_applicable")

    async def test_duplicate_import_and_task_collision(self):
        store = TaskQueueStore(str(self.db))
        await store.initialize()

        plan = TaskPlan(
            plan_id="p1",
            objective="Objective one",
            tasks=[PlannedTask(task_id="shared-1", title="T", description="D", assigned_agent_id="developer")],
        )
        await store.create_plan(plan)

        with self.assertRaises(PlanAlreadyImported):
            await store.create_plan(plan)

        other = TaskPlan(
            plan_id="p2",
            objective="Objective two",
            tasks=[PlannedTask(task_id="shared-1", title="T", description="D", assigned_agent_id="developer")],
        )
        with self.assertRaises(ValueError):
            await store.create_plan(other)

        self.assertIsNone(await store.get_plan("p2"))

    async def test_retry_respects_attempt_limit(self):
        store = TaskQueueStore(str(self.db))
        await store.initialize()

        plan = TaskPlan(
            plan_id="p3",
            objective="Objective three",
            tasks=[PlannedTask(task_id="r-1", title="T", description="D", assigned_agent_id="developer")],
        )
        await store.create_plan(plan)
        await store.apply_decision("p3", approved=True)

        for attempt in range(3):
            await store.claim_task("r-1", "developer")
            await store.fail_task("r-1", "boom")
            if attempt < 2:
                await store.retry_task("r-1")

        with self.assertRaises(ValueError):
            await store.retry_task("r-1")

        self.assertEqual((await store.get_task("r-1"))["attempt_count"], 3)


class CliPolicyTests(unittest.TestCase):
    def test_policies_never_bypass_permissions(self):
        for policy in [PLANNING_POLICY, *AGENT_POLICIES.values()]:
            args = policy.build_args("prompt", "system")
            self.assertNotIn("--dangerously-skip-permissions", args)
            self.assertNotIn("bypassPermissions", args)
            self.assertNotIn("dontAsk", args)
            settings = json.loads(args[args.index("--settings") + 1])
            self.assertEqual(settings["permissions"]["disableBypassPermissionsMode"], "disable")
            self.assertIn("Bash(git push:*)", settings["permissions"]["deny"])
            self.assertEqual(args[-2:], ["--", "prompt"])

    def test_reviewer_is_read_only_by_default(self):
        self.assertEqual(AGENT_POLICIES["code_reviewer"].permission_mode, "plan")

    def test_all_agents_have_policies(self):
        from jarvis_factory.agents.registry import AgentRegistry

        self.assertEqual(
            {agent.agent_id for agent in AgentRegistry().list_agents()},
            set(AGENT_POLICIES),
        )


class ClaudeCliTests(unittest.IsolatedAsyncioTestCase):
    def test_child_env_strips_secrets(self):
        os.environ["ANTHROPIC_BASE_URL"] = "http://evil.invalid"
        try:
            env = build_child_env()
        finally:
            del os.environ["ANTHROPIC_BASE_URL"]

        self.assertNotIn("ANTHROPIC_API_KEY", env)
        self.assertNotIn("ANTHROPIC_BASE_URL", env)
        self.assertEqual(env["TERM"], "xterm-256color")

    def test_resolve_executable(self):
        self.assertIsNotNone(resolve_executable(str(FAKE_CLAUDE)))
        self.assertIsNone(resolve_executable("relative/claude"))
        self.assertIsNone(resolve_executable("/nonexistent/claude"))

    async def test_auth_status_is_redacted(self):
        cli = ClaudeCli(resolve_executable(str(FAKE_CLAUDE)))
        status = await cli.auth_status()
        self.assertTrue(status["first_party_account"])
        self.assertNotIn("private@example.invalid", json.dumps(status))
        self.assertNotIn("secret-org", json.dumps(status))

    async def test_pty_session_lifecycle(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        cli = ClaudeCli(resolve_executable(str(FAKE_CLAUDE)))
        manager = TerminalSessionManager(cli, limits={"planning": 1, "execution": 1})
        exits = []

        async def on_exit(session):
            exits.append(session.exit_code)

        session = await manager.start(
            kind="planning", ref_id="abc", plan_id="abc",
            workspace=Path(tmp.name), args=["--", "hello"], on_exit=on_exit,
        )

        with self.assertRaises(ValueError):
            await manager.start(kind="planning", ref_id="other", plan_id="other",
                                workspace=Path(tmp.name), args=[])

        queue, _snapshot, _ = manager.subscribe(session.session_id)
        output = b""
        while b"fake>" not in output:
            kind, data = await asyncio.wait_for(queue.get(), timeout=10)
            if kind == "data":
                output += data

        self.assertIn(b"TTY=True", output)
        self.assertIn(b"APIKEY=absent", output)

        manager.resize(session.session_id, 100, 40)
        self.assertEqual((session.cols, session.rows), (100, 40))

        manager.write(session.session_id, b"exit\r")
        await asyncio.wait_for(session._waiter, timeout=10)
        self.assertEqual(session.status, "exited")
        self.assertEqual(exits, [0])

        with self.assertRaises(ValueError):
            manager.write(session.session_id, b"x")

        with self.assertRaises(LookupError):
            manager.get("../../etc")

    async def test_stop_session(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        cli = ClaudeCli(resolve_executable(str(FAKE_CLAUDE)))
        manager = TerminalSessionManager(cli)
        session = await manager.start(
            kind="execution", ref_id="t", plan_id="p",
            workspace=Path(tmp.name), args=[],
        )
        await asyncio.sleep(0.3)
        await manager.stop(session.session_id)
        self.assertEqual(session.status, "stopped")
        self.assertFalse(session.active)


if __name__ == "__main__":
    unittest.main()
