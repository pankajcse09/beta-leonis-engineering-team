"""One-time move of storage that still uses the project's former name.

Before the rename to Beta Leonis the databases were ``data/jarvis*.db`` and
each project workspace kept its task files in ``.jarvis/``. This runs at
startup, before any database is opened, and:

* renames a legacy database (with its ``-wal``/``-shm``/``-journal`` files)
  to the new default name, but only when the setting still uses the new
  default and no database exists under the new name yet;
* renames ``<workspace>/.jarvis`` to ``<workspace>/.beta-leonis`` when the
  new folder does not exist yet.

Nothing is deleted or overwritten. Paths stored in the task queue are
rewritten by its schema migration v4.
"""

import logging

from pathlib import Path


logger = logging.getLogger("beta_leonis.legacy_layout")

LEGACY_DATABASES = {
    "database_path": ("data/jarvis.db", "data/beta-leonis.db"),
    "workflow_checkpoint_path": ("data/jarvis-workflows.db", "data/beta-leonis-workflows.db"),
    "task_queue_database_path": ("data/jarvis-tasks.db", "data/beta-leonis-tasks.db"),
}
SQLITE_SIDE_FILES = ("", "-wal", "-shm", "-journal")
LEGACY_WORKSPACE_DIR = ".jarvis"
WORKSPACE_DIR = ".beta-leonis"


def migrate_legacy_layout(settings, workspace_root: Path | None) -> list[str]:
    """Move legacy storage to the new names. Returns what was moved."""

    moved: list[str] = []

    for field, (legacy, new) in LEGACY_DATABASES.items():
        if getattr(settings, field, None) != new:
            continue  # a custom path is configured; leave it alone

        old_path, new_path = Path(legacy), Path(new)
        if new_path.exists() or not old_path.is_file() or old_path.is_symlink():
            continue

        for suffix in SQLITE_SIDE_FILES:
            source = Path(legacy + suffix)
            if source.is_file() and not source.is_symlink():
                source.rename(new + suffix)
        moved.append(f"{legacy} -> {new}")

    if workspace_root is not None and workspace_root.is_dir() and not workspace_root.is_symlink():
        for workspace in sorted(workspace_root.iterdir()):
            if workspace.is_symlink() or not workspace.is_dir():
                continue
            old_dir = workspace / LEGACY_WORKSPACE_DIR
            new_dir = workspace / WORKSPACE_DIR
            if old_dir.is_dir() and not old_dir.is_symlink() and not new_dir.exists():
                old_dir.rename(new_dir)
                moved.append(f"{workspace.name}/{LEGACY_WORKSPACE_DIR} -> {workspace.name}/{WORKSPACE_DIR}")

    for item in moved:
        logger.info("Renamed legacy storage: %s", item)

    return moved
