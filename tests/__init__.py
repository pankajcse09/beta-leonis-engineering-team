"""Beta Leonis test-suite bootstrap.

Configures an isolated runtime (temporary databases, workspace root and
a fake Claude Code executable) *before* any Beta Leonis module is imported,
so tests never touch real data or launch the real Claude Code CLI.
"""

import os
import stat
import sys
import tempfile

from pathlib import Path


TEST_ROOT = Path(tempfile.mkdtemp(prefix="beta-leonis-tests-"))
FIXTURES = Path(__file__).resolve().parent / "fixtures"

FAKE_CLAUDE = TEST_ROOT / "bin" / "claude"
FAKE_CLAUDE.parent.mkdir(parents=True)
FAKE_CLAUDE.write_text(
    f"#!{sys.executable}\n"
    "import runpy, sys\n"
    f"sys.argv[0] = {str(FIXTURES / 'fake_claude.py')!r}\n"
    f"runpy.run_path({str(FIXTURES / 'fake_claude.py')!r}, run_name='__main__')\n"
)
FAKE_CLAUDE.chmod(FAKE_CLAUDE.stat().st_mode | stat.S_IXUSR)

os.environ.update(
    {
        "DATABASE_PATH": str(TEST_ROOT / "data" / "beta-leonis.db"),
        "WORKFLOW_CHECKPOINT_PATH": str(TEST_ROOT / "data" / "workflows.db"),
        "TASK_QUEUE_DATABASE_PATH": str(TEST_ROOT / "data" / "tasks.db"),
        "WORKSPACE_ROOT": str(TEST_ROOT / "workspaces"),
        "CLAUDE_EXECUTABLE": str(FAKE_CLAUDE),
        # Must never reach the Claude Code child process.
        "ANTHROPIC_API_KEY": "sk-test-must-not-leak",
        # The original tests exercise the manual workflow; the gated
        # automatic workflow tests switch it on explicitly.
        "DEFAULT_WORKFLOW_MODE": "manual",
        "AUTO_COMPLETE_IDLE_SECONDS": "1",
        "AUTO_CHAIN_POLL_SECONDS": "0.5",
    }
)
