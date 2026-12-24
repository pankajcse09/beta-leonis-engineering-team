"""Migration of storage that used the project's former name (JARVIS)."""

import asyncio
import os
import sqlite3
import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace

from beta_leonis.config.legacy_layout import migrate_legacy_layout
from beta_leonis.memory.task_queue import TaskQueueStore


DEFAULTS = SimpleNamespace(
    database_path="data/beta-leonis.db",
    workflow_checkpoint_path="data/beta-leonis-workflows.db",
    task_queue_database_path="data/beta-leonis-tasks.db",
)


class LegacyLayoutTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="beta-leonis-legacy-"))
        self.previous = Path.cwd()
        os.chdir(self.root)
        (self.root / "data").mkdir()

    def tearDown(self):
        os.chdir(self.previous)

    def test_renames_databases_with_side_files(self):
        Path("data/jarvis-tasks.db").write_text("tasks")
        Path("data/jarvis-tasks.db-wal").write_text("wal")
        Path("data/jarvis.db").write_text("memory")

        moved = migrate_legacy_layout(DEFAULTS, None)

        self.assertEqual(Path("data/beta-leonis-tasks.db").read_text(), "tasks")
        self.assertEqual(Path("data/beta-leonis-tasks.db-wal").read_text(), "wal")
        self.assertEqual(Path("data/beta-leonis.db").read_text(), "memory")
        self.assertFalse(Path("data/jarvis-tasks.db").exists())
        self.assertEqual(len(moved), 2)

    def test_never_overwrites_existing_or_custom_paths(self):
        Path("data/jarvis.db").write_text("old")
        Path("data/beta-leonis.db").write_text("new")
        Path("data/jarvis-tasks.db").write_text("old tasks")
        custom = SimpleNamespace(**{**vars(DEFAULTS), "task_queue_database_path": "elsewhere.db"})

        self.assertEqual(migrate_legacy_layout(custom, None), [])
        self.assertEqual(Path("data/beta-leonis.db").read_text(), "new")
        self.assertEqual(Path("data/jarvis.db").read_text(), "old")
        self.assertTrue(Path("data/jarvis-tasks.db").exists())

    def test_renames_workspace_folders(self):
        workspaces = self.root / "workspaces"
        (workspaces / "project-a" / ".jarvis" / "tasks").mkdir(parents=True)
        (workspaces / "project-b" / ".jarvis").mkdir(parents=True)
        (workspaces / "project-b" / ".beta-leonis").mkdir()

        migrate_legacy_layout(DEFAULTS, workspaces)

        self.assertTrue((workspaces / "project-a" / ".beta-leonis" / "tasks").is_dir())
        self.assertFalse((workspaces / "project-a" / ".jarvis").exists())
        # Both exist: nothing is merged or overwritten.
        self.assertTrue((workspaces / "project-b" / ".jarvis").is_dir())

    def test_schema_v4_rewrites_execution_paths_only(self):
        database = self.root / "data" / "tasks.db"
        store = TaskQueueStore(str(database))
        asyncio.run(store.initialize())

        with sqlite3.connect(database) as conn:
            conn.execute("PRAGMA user_version = 3")
            conn.execute(
                "INSERT INTO task_executions (execution_id, task_id, plan_id, agent_id, attempt, status, workspace,"
                " instruction_file, result_file, created_at, updated_at) VALUES"
                " ('e1', 't1', 'p1', 'qa_engineer', 1, 'completed', '/w/project-p1',"
                " '/w/project-p1/.jarvis/tasks/t1/TASK.md', '/w/project-p1/.jarvis/tasks/t1/RESULT.md', 'x', 'x')"
            )

        asyncio.run(TaskQueueStore(str(database)).initialize())

        with sqlite3.connect(database) as conn:
            row = conn.execute("SELECT instruction_file, result_file FROM task_executions").fetchone()
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 4)
        self.assertEqual(row, ("/w/project-p1/.beta-leonis/tasks/t1/TASK.md", "/w/project-p1/.beta-leonis/tasks/t1/RESULT.md"))


if __name__ == "__main__":
    unittest.main()
