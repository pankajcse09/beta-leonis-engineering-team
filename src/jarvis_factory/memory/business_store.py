"""Persistence for the business-first workflow.

Tables (created by TaskQueueStore migration v3, same SQLite file as the
task queue so plans, tasks and approvals stay together):

* business_plans            — one planning conversation / business plan
* business_plan_messages    — the conversation and decisions (audit trail)
* business_plan_versions    — every generated plan version (never rewritten)
* business_plan_approvals   — approval / change-request decisions
* requirements_specs        — the Product Manager's specification per plan
* requirements_versions     — every generated requirements version
* requirements_approvals    — approval / change-request decisions

State transitions are enforced here with conditional UPDATEs inside
``BEGIN IMMEDIATE`` transactions, so duplicate clicks or concurrent
requests can never approve twice or dispatch twice.
"""

from __future__ import annotations

import json

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import uuid4

import aiosqlite


BUSINESS_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS business_plans (
        business_plan_id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        initial_request TEXT NOT NULL,
        status TEXT NOT NULL,              -- intake | refining | approved
        current_version INTEGER,
        approved_version INTEGER,
        approved_at TEXT,
        plan_id TEXT,                      -- Beta Leonis plan created on approval
        workspace TEXT NOT NULL,
        job_status TEXT NOT NULL DEFAULT 'idle',   -- idle | running | failed
        job_kind TEXT,
        job_input TEXT,
        job_started_at TEXT,
        last_error TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS business_plan_messages (
        message_id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_plan_id TEXT NOT NULL,
        role TEXT NOT NULL,                -- user | assistant | system
        kind TEXT NOT NULL,                -- message | feedback | questions | plan_version | decision | error
        content TEXT NOT NULL,
        details TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        FOREIGN KEY(business_plan_id) REFERENCES business_plans(business_plan_id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS business_plan_versions (
        business_plan_id TEXT NOT NULL,
        version INTEGER NOT NULL,
        plan TEXT NOT NULL,
        change_summary TEXT NOT NULL DEFAULT '[]',
        changes TEXT NOT NULL DEFAULT '[]',
        source_message_id INTEGER,
        created_at TEXT NOT NULL,
        PRIMARY KEY (business_plan_id, version),
        FOREIGN KEY(business_plan_id) REFERENCES business_plans(business_plan_id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS business_plan_approvals (
        approval_id TEXT PRIMARY KEY,
        business_plan_id TEXT NOT NULL,
        version INTEGER NOT NULL,
        decision TEXT NOT NULL,            -- approved | changes_requested
        comment TEXT,
        actor TEXT NOT NULL,
        plan TEXT,                         -- full approved plan (approved only)
        created_at TEXT NOT NULL,
        FOREIGN KEY(business_plan_id) REFERENCES business_plans(business_plan_id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS requirements_specs (
        requirements_id TEXT PRIMARY KEY,
        business_plan_id TEXT NOT NULL UNIQUE,
        plan_id TEXT NOT NULL,
        pm_task_id TEXT NOT NULL,
        architect_task_id TEXT,
        status TEXT NOT NULL,              -- generating | ready | approved
        current_version INTEGER,
        approved_version INTEGER,
        approved_at TEXT,
        pending_scope_change TEXT,
        job_status TEXT NOT NULL DEFAULT 'idle',
        job_kind TEXT,
        job_input TEXT,
        job_started_at TEXT,
        last_error TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY(business_plan_id) REFERENCES business_plans(business_plan_id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS requirements_versions (
        requirements_id TEXT NOT NULL,
        version INTEGER NOT NULL,
        business_plan_version INTEGER NOT NULL,
        document TEXT NOT NULL,
        stats TEXT NOT NULL,
        validation TEXT NOT NULL,
        change_summary TEXT NOT NULL DEFAULT '[]',
        changes TEXT NOT NULL DEFAULT '[]',
        feedback TEXT,
        reply TEXT,
        created_at TEXT NOT NULL,
        PRIMARY KEY (requirements_id, version),
        FOREIGN KEY(requirements_id) REFERENCES requirements_specs(requirements_id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS requirements_approvals (
        approval_id TEXT PRIMARY KEY,
        requirements_id TEXT NOT NULL,
        version INTEGER NOT NULL,
        business_plan_id TEXT NOT NULL,
        business_plan_version INTEGER,
        decision TEXT NOT NULL,            -- approved | changes_requested
        comment TEXT,
        artifacts TEXT NOT NULL DEFAULT '{}',
        actor TEXT NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY(requirements_id) REFERENCES requirements_specs(requirements_id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_bp_messages ON business_plan_messages(business_plan_id, message_id)",
    "CREATE INDEX IF NOT EXISTS idx_req_plan ON requirements_specs(plan_id)",
]


async def create_business_schema(db) -> None:
    for statement in BUSINESS_SCHEMA:
        await db.execute(statement)


class StateConflict(Exception):
    """A requested transition is not allowed in the current state."""


JSON_COLUMNS = {
    "details", "plan", "change_summary", "changes", "document", "stats",
    "validation", "artifacts", "job_input", "pending_scope_change",
}


def _decode(row) -> dict | None:
    if row is None:
        return None
    data = dict(row)
    for key in JSON_COLUMNS & data.keys():
        if isinstance(data[key], str):
            data[key] = json.loads(data[key])
    return data


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


JOB_TABLES = {
    "business_plans": "business_plan_id",
    "requirements_specs": "requirements_id",
}


class BusinessStore:
    def __init__(self, database_path: str):
        self.database_path = database_path

    @asynccontextmanager
    async def _db(self, write: bool = False):
        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys=ON")
            if write:
                await db.execute("BEGIN IMMEDIATE")
                try:
                    yield db
                    await db.commit()
                except BaseException:
                    await db.rollback()
                    raise
            else:
                yield db

    async def _one(self, db, sql: str, params=()):
        cursor = await db.execute(sql, params)
        return _decode(await cursor.fetchone())

    async def _all(self, db, sql: str, params=()):
        cursor = await db.execute(sql, params)
        return [_decode(row) for row in await cursor.fetchall()]

    # ------------------------------------------------------------------
    # Business plans
    # ------------------------------------------------------------------

    async def create_business_plan(self, *, business_plan_id: str, title: str, initial_request: str, workspace: str) -> dict:
        now = _now()
        async with self._db(write=True) as db:
            await db.execute(
                """
                INSERT INTO business_plans (business_plan_id, title, initial_request, status, workspace,
                                            created_at, updated_at)
                VALUES (?, ?, ?, 'intake', ?, ?, ?)
                """,
                (business_plan_id, title, initial_request, workspace, now, now),
            )
            await self._add_message(db, business_plan_id, "user", "message", initial_request, {}, now)
            return await self._one(db, "SELECT * FROM business_plans WHERE business_plan_id = ?", (business_plan_id,))

    async def get_business_plan(self, business_plan_id: str) -> dict | None:
        async with self._db() as db:
            return await self._one(db, "SELECT * FROM business_plans WHERE business_plan_id = ?", (business_plan_id,))

    async def get_business_plan_by_plan(self, plan_id: str) -> dict | None:
        async with self._db() as db:
            return await self._one(db, "SELECT * FROM business_plans WHERE plan_id = ?", (plan_id,))

    async def list_business_plans(self, limit: int = 200) -> list[dict]:
        async with self._db() as db:
            return await self._all(
                db, "SELECT * FROM business_plans ORDER BY created_at DESC LIMIT ?", (limit,)
            )

    async def _add_message(self, db, business_plan_id, role, kind, content, details, now=None) -> int:
        cursor = await db.execute(
            """
            INSERT INTO business_plan_messages (business_plan_id, role, kind, content, details, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (business_plan_id, role, kind, content, json.dumps(details or {}), now or _now()),
        )
        return cursor.lastrowid

    async def add_message(self, business_plan_id: str, role: str, kind: str, content: str, details: dict | None = None) -> int:
        async with self._db(write=True) as db:
            message_id = await self._add_message(db, business_plan_id, role, kind, content, details)
            await db.execute(
                "UPDATE business_plans SET updated_at = ? WHERE business_plan_id = ?",
                (_now(), business_plan_id),
            )
            return message_id

    async def list_messages(self, business_plan_id: str) -> list[dict]:
        async with self._db() as db:
            return await self._all(
                db,
                "SELECT * FROM business_plan_messages WHERE business_plan_id = ? ORDER BY message_id",
                (business_plan_id,),
            )

    async def start_user_turn(self, business_plan_id: str, *, kind: str, content: str, details: dict, job_kind: str,
                              job_input: dict) -> int:
        """Record a user message and mark a job running, atomically.

        Refused while another job runs or after the plan was approved.
        """

        now = _now()
        async with self._db(write=True) as db:
            plan = await self._one(db, "SELECT * FROM business_plans WHERE business_plan_id = ?", (business_plan_id,))
            if plan is None:
                raise LookupError("Business plan not found.")
            if plan["job_status"] == "running":
                raise StateConflict("Beta Leonis is still working on the previous message. Wait for the reply.")
            if plan["status"] == "approved":
                raise StateConflict("This business plan is approved. Changes now go through the Requirements Review.")
            message_id = await self._add_message(db, business_plan_id, "user", kind, content, details, now)
            await db.execute(
                """
                UPDATE business_plans
                SET job_status = 'running', job_kind = ?, job_input = ?, job_started_at = ?, last_error = NULL,
                    updated_at = ?
                WHERE business_plan_id = ?
                """,
                (job_kind, json.dumps(job_input), now, now, business_plan_id),
            )
            return message_id

    async def claim_job(self, table: str, key: str, *, job_kind: str, job_input: dict, allow_states: tuple[str, ...]) -> dict:
        """Mark an idle (or failed) record as running; raise if already running."""

        id_column = JOB_TABLES[table]
        now = _now()
        async with self._db(write=True) as db:
            row = await self._one(db, f"SELECT * FROM {table} WHERE {id_column} = ?", (key,))
            if row is None:
                raise LookupError("Not found.")
            if row["job_status"] == "running":
                raise StateConflict("Beta Leonis is already working on this. Wait for it to finish.")
            if row["status"] not in allow_states:
                raise StateConflict(f"Not allowed while the status is {row['status']}.")
            await db.execute(
                f"""
                UPDATE {table}
                SET job_status = 'running', job_kind = ?, job_input = ?, job_started_at = ?, last_error = NULL,
                    updated_at = ?
                WHERE {id_column} = ?
                """,
                (job_kind, json.dumps(job_input), now, now, key),
            )
            return await self._one(db, f"SELECT * FROM {table} WHERE {id_column} = ?", (key,))

    async def finish_job(self, table: str, key: str, *, error: str | None = None) -> None:
        id_column = JOB_TABLES[table]
        async with self._db(write=True) as db:
            await db.execute(
                f"""
                UPDATE {table}
                SET job_status = ?, last_error = ?, updated_at = ?
                WHERE {id_column} = ?
                """,
                ("failed" if error else "idle", error, _now(), key),
            )

    async def recover_interrupted_jobs(self) -> int:
        """Jobs cannot survive a restart; mark them failed so they can be retried."""

        count = 0
        async with self._db(write=True) as db:
            for table in JOB_TABLES:
                cursor = await db.execute(
                    f"""
                    UPDATE {table}
                    SET job_status = 'failed',
                        last_error = 'Interrupted by a Beta Leonis restart. Click Retry to run it again.',
                        updated_at = ?
                    WHERE job_status = 'running'
                    """,
                    (_now(),),
                )
                count += cursor.rowcount
        return count

    async def add_plan_version(self, business_plan_id: str, *, plan: dict, change_summary: list[str],
                               changes: list[dict], source_message_id: int | None) -> int:
        now = _now()
        async with self._db(write=True) as db:
            row = await self._one(db, "SELECT * FROM business_plans WHERE business_plan_id = ?", (business_plan_id,))
            version = (row["current_version"] or 0) + 1
            await db.execute(
                """
                INSERT INTO business_plan_versions (business_plan_id, version, plan, change_summary, changes,
                                                    source_message_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (business_plan_id, version, json.dumps(plan), json.dumps(change_summary), json.dumps(changes),
                 source_message_id, now),
            )
            await db.execute(
                """
                UPDATE business_plans
                SET current_version = ?, title = ?, status = CASE WHEN status = 'approved' THEN status ELSE 'refining' END,
                    updated_at = ?
                WHERE business_plan_id = ?
                """,
                (version, plan.get("title") or row["title"], now, business_plan_id),
            )
            return version

    async def get_plan_version(self, business_plan_id: str, version: int) -> dict | None:
        async with self._db() as db:
            return await self._one(
                db,
                "SELECT * FROM business_plan_versions WHERE business_plan_id = ? AND version = ?",
                (business_plan_id, version),
            )

    async def list_plan_versions(self, business_plan_id: str) -> list[dict]:
        async with self._db() as db:
            return await self._all(
                db,
                "SELECT * FROM business_plan_versions WHERE business_plan_id = ? ORDER BY version DESC",
                (business_plan_id,),
            )

    async def list_business_approvals(self, business_plan_id: str) -> list[dict]:
        async with self._db() as db:
            return await self._all(
                db,
                "SELECT * FROM business_plan_approvals WHERE business_plan_id = ? ORDER BY created_at DESC",
                (business_plan_id,),
            )

    async def approve_business_plan(self, business_plan_id: str, *, version: int, comment: str | None,
                                    actor: str = "owner") -> dict:
        now = _now()
        async with self._db(write=True) as db:
            row = await self._one(db, "SELECT * FROM business_plans WHERE business_plan_id = ?", (business_plan_id,))
            if row is None:
                raise LookupError("Business plan not found.")
            if row["status"] == "approved":
                raise StateConflict(f"Business plan version {row['approved_version']} is already approved.")
            if row["job_status"] == "running":
                raise StateConflict("Beta Leonis is still refining the plan. Wait for the new version before approving.")
            if row["status"] != "refining" or not row["current_version"]:
                raise StateConflict("There is no business plan version to approve yet.")
            if version != row["current_version"]:
                raise StateConflict(
                    f"Version {version} is not the latest (latest is {row['current_version']}). Review the latest version first."
                )
            plan_version = await self._one(
                db,
                "SELECT * FROM business_plan_versions WHERE business_plan_id = ? AND version = ?",
                (business_plan_id, version),
            )
            cursor = await db.execute(
                """
                UPDATE business_plans
                SET status = 'approved', approved_version = ?, approved_at = ?, updated_at = ?
                WHERE business_plan_id = ? AND status = 'refining' AND current_version = ? AND job_status != 'running'
                """,
                (version, now, now, business_plan_id, version),
            )
            if cursor.rowcount != 1:
                raise StateConflict("The business plan changed while approving. Reload and try again.")
            approval_id = uuid4().hex
            await db.execute(
                """
                INSERT INTO business_plan_approvals (approval_id, business_plan_id, version, decision, comment, actor,
                                                     plan, created_at)
                VALUES (?, ?, ?, 'approved', ?, ?, ?, ?)
                """,
                (approval_id, business_plan_id, version, comment, actor, json.dumps(plan_version["plan"]), now),
            )
            await self._add_message(
                db, business_plan_id, "system", "decision",
                f"Business plan version {version} approved.", {"decision": "approved", "version": version,
                                                               "comment": comment, "approval_id": approval_id}, now,
            )
            return {
                "approval_id": approval_id,
                "business_plan": await self._one(db, "SELECT * FROM business_plans WHERE business_plan_id = ?",
                                                 (business_plan_id,)),
                "plan": plan_version["plan"],
            }

    async def record_business_changes_requested(self, business_plan_id: str, version: int | None, comment: str,
                                                actor: str = "owner") -> None:
        now = _now()
        async with self._db(write=True) as db:
            await db.execute(
                """
                INSERT INTO business_plan_approvals (approval_id, business_plan_id, version, decision, comment, actor,
                                                     created_at)
                VALUES (?, ?, ?, 'changes_requested', ?, ?, ?)
                """,
                (uuid4().hex, business_plan_id, version or 0, comment, actor, now),
            )

    async def revert_business_approval(self, business_plan_id: str, approval_id: str, reason: str) -> None:
        """Undo a first approval whose plan creation failed (nothing was dispatched)."""

        now = _now()
        async with self._db(write=True) as db:
            await db.execute(
                """
                UPDATE business_plans
                SET status = 'refining', approved_version = NULL, approved_at = NULL, updated_at = ?
                WHERE business_plan_id = ? AND plan_id IS NULL
                """,
                (now, business_plan_id),
            )
            await db.execute(
                "UPDATE business_plan_approvals SET decision = 'approval_failed', comment = ? WHERE approval_id = ?",
                (reason[:500], approval_id),
            )
            await self._add_message(db, business_plan_id, "system", "error", reason[:500], {}, now)

    async def set_plan_requirements_status(self, plan_id: str, status: str, *, comment: str | None = None,
                                           decided: bool = False) -> None:
        """Mirror the requirements state onto the Beta Leonis plan (drives the task gate)."""

        now = _now()
        async with self._db(write=True) as db:
            if decided:
                await db.execute(
                    """
                    UPDATE plans SET requirements_status = ?, requirements_comment = ?, requirements_decided_at = ?,
                                     auto_paused_reason = NULL, updated_at = ?
                    WHERE plan_id = ?
                    """,
                    (status, comment, now, now, plan_id),
                )
            else:
                await db.execute(
                    "UPDATE plans SET requirements_status = ?, updated_at = ? WHERE plan_id = ? "
                    "AND (requirements_status IS NULL OR requirements_status != 'approved')",
                    (status, now, plan_id),
                )

    async def link_plan(self, business_plan_id: str, plan_id: str) -> None:
        async with self._db(write=True) as db:
            await db.execute(
                "UPDATE business_plans SET plan_id = ?, updated_at = ? WHERE business_plan_id = ?",
                (plan_id, _now(), business_plan_id),
            )

    async def reopen_business_plan(self, business_plan_id: str, reason: str) -> dict:
        """Return an approved plan to refinement (material scope change)."""

        now = _now()
        async with self._db(write=True) as db:
            row = await self._one(db, "SELECT * FROM business_plans WHERE business_plan_id = ?", (business_plan_id,))
            if row is None:
                raise LookupError("Business plan not found.")
            spec = await self._one(db, "SELECT * FROM requirements_specs WHERE business_plan_id = ?", (business_plan_id,))
            if spec and spec["status"] == "approved":
                raise StateConflict("The requirements are already approved; the business plan can no longer change.")
            if row["status"] != "approved":
                raise StateConflict("The business plan is not approved, so it is already open for refinement.")
            await db.execute(
                "UPDATE business_plans SET status = 'refining', updated_at = ? WHERE business_plan_id = ?",
                (now, business_plan_id),
            )
            await self._add_message(db, business_plan_id, "system", "decision",
                                    "Business plan reopened for refinement: " + reason[:500],
                                    {"decision": "reopened"}, now)
            return await self._one(db, "SELECT * FROM business_plans WHERE business_plan_id = ?", (business_plan_id,))

    # ------------------------------------------------------------------
    # Requirements
    # ------------------------------------------------------------------

    async def create_requirements(self, *, business_plan_id: str, plan_id: str, pm_task_id: str,
                                  architect_task_id: str | None) -> tuple[dict, bool]:
        """Create the specification record once per business plan.

        Returns (spec, created). The UNIQUE constraint prevents duplicates.
        """

        now = _now()
        async with self._db(write=True) as db:
            existing = await self._one(db, "SELECT * FROM requirements_specs WHERE business_plan_id = ?",
                                       (business_plan_id,))
            if existing:
                return existing, False
            requirements_id = uuid4().hex
            await db.execute(
                """
                INSERT INTO requirements_specs (requirements_id, business_plan_id, plan_id, pm_task_id,
                                                architect_task_id, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 'generating', ?, ?)
                """,
                (requirements_id, business_plan_id, plan_id, pm_task_id, architect_task_id, now, now),
            )
            return await self._one(db, "SELECT * FROM requirements_specs WHERE requirements_id = ?",
                                   (requirements_id,)), True

    async def get_requirements(self, requirements_id: str) -> dict | None:
        async with self._db() as db:
            return await self._one(db, "SELECT * FROM requirements_specs WHERE requirements_id = ?", (requirements_id,))

    async def get_requirements_for_business_plan(self, business_plan_id: str) -> dict | None:
        async with self._db() as db:
            return await self._one(db, "SELECT * FROM requirements_specs WHERE business_plan_id = ?",
                                   (business_plan_id,))

    async def get_requirements_for_plan(self, plan_id: str) -> dict | None:
        async with self._db() as db:
            return await self._one(db, "SELECT * FROM requirements_specs WHERE plan_id = ?", (plan_id,))

    async def list_requirements(self, limit: int = 200) -> list[dict]:
        async with self._db() as db:
            return await self._all(db, "SELECT * FROM requirements_specs ORDER BY created_at DESC LIMIT ?", (limit,))

    async def add_requirements_version(self, requirements_id: str, *, business_plan_version: int, document: dict,
                                       stats: dict, validation: dict, change_summary: list[str], changes: list[dict],
                                       feedback: str | None, reply: str) -> int:
        now = _now()
        async with self._db(write=True) as db:
            row = await self._one(db, "SELECT * FROM requirements_specs WHERE requirements_id = ?", (requirements_id,))
            version = (row["current_version"] or 0) + 1
            await db.execute(
                """
                INSERT INTO requirements_versions (requirements_id, version, business_plan_version, document, stats,
                                                   validation, change_summary, changes, feedback, reply, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (requirements_id, version, business_plan_version, json.dumps(document), json.dumps(stats),
                 json.dumps(validation), json.dumps(change_summary), json.dumps(changes), feedback, reply, now),
            )
            await db.execute(
                """
                UPDATE requirements_specs
                SET current_version = ?, status = 'ready', pending_scope_change = NULL, updated_at = ?
                WHERE requirements_id = ? AND status != 'approved'
                """,
                (version, now, requirements_id),
            )
            return version

    async def get_requirements_version(self, requirements_id: str, version: int) -> dict | None:
        async with self._db() as db:
            return await self._one(
                db,
                "SELECT * FROM requirements_versions WHERE requirements_id = ? AND version = ?",
                (requirements_id, version),
            )

    async def list_requirements_versions(self, requirements_id: str) -> list[dict]:
        async with self._db() as db:
            return await self._all(
                db,
                """
                SELECT requirements_id, version, business_plan_version, stats, validation, change_summary, changes,
                       feedback, reply, created_at
                FROM requirements_versions WHERE requirements_id = ? ORDER BY version DESC
                """,
                (requirements_id,),
            )

    async def list_requirements_approvals(self, requirements_id: str) -> list[dict]:
        async with self._db() as db:
            return await self._all(
                db,
                "SELECT * FROM requirements_approvals WHERE requirements_id = ? ORDER BY created_at DESC",
                (requirements_id,),
            )

    async def set_pending_scope_change(self, requirements_id: str, value: dict | None) -> None:
        async with self._db(write=True) as db:
            await db.execute(
                "UPDATE requirements_specs SET pending_scope_change = ?, updated_at = ? WHERE requirements_id = ?",
                (json.dumps(value) if value else None, _now(), requirements_id),
            )

    async def set_requirements_status(self, requirements_id: str, status: str) -> None:
        async with self._db(write=True) as db:
            await db.execute(
                "UPDATE requirements_specs SET status = ?, updated_at = ? WHERE requirements_id = ? AND status != 'approved'",
                (status, _now(), requirements_id),
            )

    async def approve_requirements(self, requirements_id: str, *, version: int, comment: str | None,
                                   artifacts: dict, business_plan_version: int, actor: str = "owner") -> dict:
        now = _now()
        async with self._db(write=True) as db:
            row = await self._one(db, "SELECT * FROM requirements_specs WHERE requirements_id = ?", (requirements_id,))
            if row is None:
                raise LookupError("Requirements not found.")
            if row["status"] == "approved":
                raise StateConflict(f"Requirements version {row['approved_version']} is already approved.")
            if row["job_status"] == "running":
                raise StateConflict("The Product Manager is still working. Wait for the new version before approving.")
            if row["status"] != "ready" or not row["current_version"]:
                raise StateConflict("There is no requirements version ready for approval.")
            if version != row["current_version"]:
                raise StateConflict(
                    f"Version {version} is not the latest (latest is {row['current_version']}). Review the latest version first."
                )
            business = await self._one(db, "SELECT * FROM business_plans WHERE business_plan_id = ?",
                                       (row["business_plan_id"],))
            if business["status"] != "approved":
                raise StateConflict("The business plan was reopened. Re-approve it before approving requirements.")
            cursor = await db.execute(
                """
                UPDATE requirements_specs
                SET status = 'approved', approved_version = ?, approved_at = ?, pending_scope_change = NULL,
                    updated_at = ?
                WHERE requirements_id = ? AND status = 'ready' AND current_version = ? AND job_status != 'running'
                """,
                (version, now, now, requirements_id, version),
            )
            if cursor.rowcount != 1:
                raise StateConflict("The requirements changed while approving. Reload and try again.")
            approval_id = uuid4().hex
            await db.execute(
                """
                INSERT INTO requirements_approvals (approval_id, requirements_id, version, business_plan_id,
                                                    business_plan_version, decision, comment, artifacts, actor,
                                                    created_at)
                VALUES (?, ?, ?, ?, ?, 'approved', ?, ?, ?, ?)
                """,
                (approval_id, requirements_id, version, row["business_plan_id"], business_plan_version, comment,
                 json.dumps(artifacts), actor, now),
            )
            return {
                "approval_id": approval_id,
                "requirements": await self._one(db, "SELECT * FROM requirements_specs WHERE requirements_id = ?",
                                                (requirements_id,)),
            }

    async def record_requirements_changes_requested(self, requirements_id: str, *, version: int | None,
                                                    business_plan_id: str, comment: str, actor: str = "owner") -> None:
        async with self._db(write=True) as db:
            await db.execute(
                """
                INSERT INTO requirements_approvals (approval_id, requirements_id, version, business_plan_id, decision,
                                                    comment, actor, created_at)
                VALUES (?, ?, ?, ?, 'changes_requested', ?, ?, ?)
                """,
                (uuid4().hex, requirements_id, version or 0, business_plan_id, comment, actor, _now()),
            )
