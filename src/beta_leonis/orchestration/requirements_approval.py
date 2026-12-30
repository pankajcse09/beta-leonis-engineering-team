"""Approval of the requirements, bound to their exact content.

What the human approved is copied into the task database as a numbered
version, outside the reach of the agents' file tools. The approval is only
valid while the project still holds exactly that version. When an agent (or
anyone else) changes one of the files, or an agent asks for a change, the
approval no longer counts: every engineering task is held until the human
approves the new version or restores the old one.
"""

from __future__ import annotations

import base64
import difflib
import os
import re
import shutil

from datetime import date
from pathlib import Path

from beta_leonis.orchestration import workflow_policy as wf
from beta_leonis.orchestration.guardrails import GuardrailError

APPROVED_ROOT = ".beta-leonis/approved"
# Where the Product Manager of a Plan Builder project writes (agents/cli_policies.py).
DOCS_ROOT = "docs/requirements"
CHANGES_FILE = f"{APPROVED_ROOT}/CHANGES.md"

MAX_FILES = 200
MAX_BYTES = 1024 * 1024
MAX_DIFF_LINES = 300

CHANGE_REQUEST = re.compile(r"^[ \t]*BETA-LEONIS-CHANGE-REQUEST:[ \t]*(\S.*)$", re.IGNORECASE | re.MULTILINE)


def parse_change_request(text: str | None) -> str | None:
    """What an agent wants changed in the approved requirements, if anything."""

    lines = [match.group(1).strip() for match in CHANGE_REQUEST.finditer(text or "")]
    return "\n".join(lines)[:2000] or None


def _entry(path: Path) -> str:
    """File content as text that fits a JSON column. Links are recorded, not followed."""

    if path.is_symlink():
        return f"link:{os.readlink(path)}"
    with path.open("rb") as handle:
        data = handle.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise GuardrailError(f"{path.name} is too large to be an approved document.")
    return "data:" + base64.b64encode(data).decode("ascii")


def _linked_part(workspace: Path, relative: str) -> str | None:
    """The first folder of ``relative`` that is a link, if any."""

    parts = Path(relative).parts
    for count in range(1, len(parts) + 1):
        part = Path(*parts[:count])
        if (workspace / part).is_symlink():
            return part.as_posix()
    return None


def read_requirements(workspace: Path, plan: dict, tasks: list[dict]) -> dict[str, str]:
    """Every file the approval covers: path -> content."""

    roots, single = [APPROVED_ROOT], []
    if not wf.is_business(plan):
        roots.append(DOCS_ROOT)
        single = [
            f".beta-leonis/tasks/{task['task_id']}/RESULT.md"
            for task in tasks
            if task["assigned_agent_id"] == wf.REQUIREMENTS_AGENT
        ]

    files: dict[str, str] = {}

    def fail(error: OSError):
        raise error

    try:
        for relative in (*roots, *single):
            linked = _linked_part(workspace, relative)
            if linked:
                files[linked] = _entry(workspace / linked)
                continue
            path = workspace / relative
            if path.is_file():
                files[relative] = _entry(path)
            elif path.is_dir():
                for root, dirs, names in os.walk(path, onerror=fail):
                    base = Path(root)
                    links = [name for name in dirs if (base / name).is_symlink()]
                    for name in [*sorted(names), *links]:
                        files[(base / name).relative_to(workspace).as_posix()] = _entry(base / name)
                        if len(files) > MAX_FILES:
                            raise GuardrailError(f"The requirements have more than {MAX_FILES} files.")
    except OSError as exc:
        raise GuardrailError(f"Could not read the approved requirements: {exc.strerror}") from exc

    return files


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def restore_requirements(workspace: Path, plan: dict, tasks: list[dict], approved: dict[str, str]) -> None:
    """Put the approved files back exactly. Nothing outside them is touched."""

    try:
        current = read_requirements(workspace, plan, tasks)
        for relative in current.keys() - approved.keys():
            _remove(workspace / relative)
        for relative, entry in approved.items():
            if current.get(relative) == entry:
                continue
            # Never write through a link an agent left in the way.
            linked = _linked_part(workspace, relative)
            if linked:
                (workspace / linked).unlink()
            path = workspace / relative
            _remove(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            kind, _, value = entry.partition(":")
            if kind == "link":
                path.symlink_to(value)
            else:
                path.write_bytes(base64.b64decode(value))
    except OSError as exc:
        raise GuardrailError(f"Could not restore the approved requirements: {exc.strerror}") from exc

    if read_requirements(workspace, plan, tasks) != approved:
        raise GuardrailError("Could not restore the approved requirements exactly.")


def _lines(entry: str | None) -> list[str] | None:
    if entry is None:
        return []
    kind, _, value = entry.partition(":")
    if kind == "link":
        return [f"(link to {value})"]
    try:
        return base64.b64decode(value).decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return None


def describe_changes(approved: dict[str, str], proposed: dict[str, str]) -> list[dict]:
    """What the human has to look at: one entry per file that differs."""

    changes = []
    for path in sorted(approved.keys() | proposed.keys()):
        before, after = approved.get(path), proposed.get(path)
        if before == after:
            continue
        old, new = _lines(before), _lines(after)
        if old is None or new is None:
            diff, cut = ["(not a text file)"], False
        else:
            diff = list(difflib.unified_diff(old, new, lineterm="", n=2))[2:]
            cut = len(diff) > MAX_DIFF_LINES
        changes.append(
            {
                "path": path,
                "status": "added" if before is None else "deleted" if after is None else "changed",
                "diff": "\n".join(diff[:MAX_DIFF_LINES]),
                "truncated": cut,
            }
        )
    return changes


def add_approved_request(workspace: Path, version: int, request: str) -> None:
    """Record an approved request next to the approved documents, where every agent reads it."""

    if _linked_part(workspace, CHANGES_FILE):
        raise GuardrailError("The folder of the approved documents contains a link.")
    path = workspace / CHANGES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    earlier = path.read_text(encoding="utf-8") if path.is_file() else (
        "# Approved changes\n\nThese changes were approved after the first approval. "
        "Where they differ from the other documents, the latest change applies.\n"
    )
    lines = "\n".join(f"> {line}" for line in request.splitlines())
    path.write_text(f"{earlier}\n## Version {version} ({date.today().isoformat()})\n\n{lines}\n", encoding="utf-8")


async def record_approval(task_queue, plan: dict, workspace: Path, comment: str | None = None) -> int:
    """Bind the human's approval to what the project holds right now."""

    tasks = await task_queue.get_tasks(plan_id=plan["plan_id"], limit=500)
    return await task_queue.save_approved_requirements(
        plan["plan_id"], read_requirements(workspace, plan, tasks), comment
    )
