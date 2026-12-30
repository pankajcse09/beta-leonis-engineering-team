import json
from datetime import datetime, timezone
from pathlib import Path

import aiosqlite

from beta_leonis.orchestration.models import (
    TaskPlan,
    TaskStatus,
)
from beta_leonis.orchestration.workflow_policy import (
    REQ_APPROVED,
    REQ_PENDING_REVIEW,
    REQUIREMENTS_AGENT,
    WORKFLOW_GATED_AUTO,
    GATED_MODES,
    WORKFLOW_MANUAL,
    pm_counts_from_tasks,
    requirements_state,
)


class PlanAlreadyImported(ValueError):
    """Raised when a plan import would overwrite an existing plan."""


class TaskQueueStore:
    """Persistent storage for Beta Leonis engineering tasks."""

    def __init__(self, database_path: str):
        self.database_path = Path(database_path).expanduser()

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat()

    async def initialize(self):
        self.database_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        async with aiosqlite.connect(self.database_path) as db:
            await db.execute("PRAGMA journal_mode=WAL")
            await db.execute("PRAGMA foreign_keys=ON")

            await db.executescript("""
                CREATE TABLE IF NOT EXISTS plans (
                    plan_id TEXT PRIMARY KEY,
                    objective TEXT NOT NULL,
                    status TEXT NOT NULL,
                    execution_status TEXT NOT NULL,
                    decision_comment TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    plan_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    assigned_agent_id TEXT NOT NULL,
                    depends_on TEXT NOT NULL,
                    risk_level TEXT NOT NULL,
                    status TEXT NOT NULL,
                    requires_approval INTEGER NOT NULL DEFAULT 1,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 3,
                    last_error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    started_at TEXT,
                    completed_at TEXT,

                    FOREIGN KEY(plan_id)
                        REFERENCES plans(plan_id)
                        ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS task_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    plan_id TEXT NOT NULL,
                    task_id TEXT,
                    event_type TEXT NOT NULL,
                    from_status TEXT,
                    to_status TEXT,
                    actor TEXT NOT NULL,
                    details TEXT NOT NULL,
                    created_at TEXT NOT NULL,

                    FOREIGN KEY(plan_id)
                        REFERENCES plans(plan_id)
                        ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_task_status
                ON tasks(status, created_at);

                CREATE INDEX IF NOT EXISTS idx_task_agent
                ON tasks(assigned_agent_id, status);

                CREATE INDEX IF NOT EXISTS idx_task_plan
                ON tasks(plan_id);

                CREATE INDEX IF NOT EXISTS idx_task_events_plan
                ON task_events(plan_id, event_id);
            """)

            await db.commit()

            await self._migrate(db)

    # ------------------------------------------------------------
    # Schema migrations
    # ------------------------------------------------------------

    SCHEMA_VERSION = 5

    async def _migrate(self, db):
        """Apply additive, idempotent schema migrations.

        Migrations only add tables and nullable columns; existing
        rows are never removed. The only rewrite is v4, which updates
        stored task file paths after the ``.jarvis`` -> ``.beta-leonis``
        workspace folder rename.
        """

        cursor = await db.execute("PRAGMA user_version")
        version = (await cursor.fetchone())[0]

        if version >= self.SCHEMA_VERSION:
            return

        if version < 1:
            await self._migrate_v1(db)

        if version < 2:
            await self._migrate_v2(db)

        if version < 3:
            await self._migrate_v3(db)

        if version < 4:
            await self._migrate_v4(db)

        await self._migrate_v5(db)

    async def _migrate_v5(self, db):
        """v5: versions of the approved requirements (new table only)."""

        await db.execute("BEGIN IMMEDIATE")
        try:
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS requirements_baselines (
                    plan_id TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    status TEXT NOT NULL,          -- approved | proposed | rejected
                    files TEXT NOT NULL,           -- JSON: path -> content
                    request TEXT,                  -- change an agent asked for in words
                    task_id TEXT,                  -- task whose agent proposed it
                    comment TEXT,
                    created_at TEXT NOT NULL,
                    decided_at TEXT,
                    PRIMARY KEY (plan_id, version),
                    FOREIGN KEY(plan_id) REFERENCES plans(plan_id) ON DELETE CASCADE
                )
                """
            )
            await db.execute("PRAGMA user_version = 5")
            await db.commit()
        except Exception:
            await db.rollback()
            raise

    async def _migrate_v4(self, db):
        """v4: project renamed to Beta Leonis; task files moved from
        ``<workspace>/.jarvis/`` to ``<workspace>/.beta-leonis/``.

        Only the live file paths of executions are updated. Audit records
        (events, approvals) keep the paths that were true at the time.
        """

        await db.execute("BEGIN IMMEDIATE")
        try:
            for column in ("instruction_file", "result_file"):
                await db.execute(
                    f"UPDATE task_executions SET {column} = "
                    f"replace({column}, '/.jarvis/tasks/', '/.beta-leonis/tasks/') "
                    f"WHERE {column} LIKE '%/.jarvis/tasks/%'"
                )
            await db.execute("PRAGMA user_version = 4")
            await db.commit()
        except Exception:
            await db.rollback()
            raise

    async def _migrate_v3(self, db):
        """v3: business-first planning and requirements (new tables only)."""

        from beta_leonis.memory.business_store import create_business_schema

        await db.execute("BEGIN IMMEDIATE")
        try:
            await create_business_schema(db)
            await db.execute("PRAGMA user_version = 3")
            await db.commit()
        except Exception:
            await db.rollback()
            raise

    async def _migrate_v2(self, db):
        """v2: gated automatic workflow (nullable columns only)."""

        cursor = await db.execute("PRAGMA table_info(plans)")
        plan_columns = {row[1] for row in await cursor.fetchall()}
        cursor = await db.execute("PRAGMA table_info(task_executions)")
        execution_columns = {row[1] for row in await cursor.fetchall()}

        await db.execute("BEGIN IMMEDIATE")

        try:
            for column in (
                "workflow_mode",
                "requirements_status",
                "requirements_comment",
                "requirements_decided_at",
                "auto_paused_reason",
            ):
                if column not in plan_columns:
                    await db.execute(f"ALTER TABLE plans ADD COLUMN {column} TEXT")

            if "mode" not in execution_columns:
                await db.execute("ALTER TABLE task_executions ADD COLUMN mode TEXT")

            await db.execute("PRAGMA user_version = 2")
            await db.commit()

        except Exception:
            await db.rollback()
            raise

    async def _migrate_v1(self, db):
        cursor = await db.execute("PRAGMA table_info(plans)")
        plan_columns = {row[1] for row in await cursor.fetchall()}

        await db.execute("BEGIN IMMEDIATE")

        try:
            if "project_name" not in plan_columns:
                await db.execute(
                    "ALTER TABLE plans ADD COLUMN project_name TEXT"
                )

            await db.execute("""
                CREATE TABLE IF NOT EXISTS planning_sessions (
                    planning_id TEXT PRIMARY KEY,
                    project_name TEXT,
                    objective TEXT NOT NULL,
                    project_details TEXT NOT NULL,
                    workspace TEXT NOT NULL,
                    instruction_file TEXT NOT NULL,
                    expected_output_file TEXT NOT NULL,
                    status TEXT NOT NULL,
                    last_error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,

                    FOREIGN KEY(planning_id)
                        REFERENCES plans(plan_id)
                        ON DELETE CASCADE
                )
            """)

            await db.execute("""
                CREATE TABLE IF NOT EXISTS task_executions (
                    execution_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    plan_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    attempt INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    workspace TEXT NOT NULL,
                    instruction_file TEXT NOT NULL,
                    result_file TEXT NOT NULL,
                    terminal_session_id TEXT,
                    exit_code INTEGER,
                    result_summary TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT,

                    FOREIGN KEY(task_id)
                        REFERENCES tasks(task_id)
                        ON DELETE CASCADE
                )
            """)

            await db.execute("""
                CREATE INDEX IF NOT EXISTS idx_task_executions_task
                ON task_executions(task_id, created_at)
            """)

            await db.execute("PRAGMA user_version = 1")

            await db.commit()

        except Exception:
            await db.rollback()
            raise

    # ------------------------------------------------------------
    # Public audit events
    # ------------------------------------------------------------

    async def add_event(
        self,
        plan_id: str,
        event_type: str,
        task_id: str | None = None,
        from_status: str | None = None,
        to_status: str | None = None,
        actor: str = "beta-leonis",
        details: dict | None = None,
    ):
        """Record an audit event for an existing plan.

        Callers must never include credentials or terminal output.
        """

        async with aiosqlite.connect(self.database_path) as db:
            await db.execute("PRAGMA foreign_keys=ON")
            await self._add_event(
                db,
                plan_id,
                event_type,
                task_id=task_id,
                from_status=from_status,
                to_status=to_status,
                actor=actor,
                details=details,
            )
            await db.commit()

    async def _add_event(
        self,
        db,
        plan_id,
        event_type,
        task_id=None,
        from_status=None,
        to_status=None,
        actor="beta-leonis",
        details=None,
    ):
        await db.execute(
            """
            INSERT INTO task_events (
                plan_id,
                task_id,
                event_type,
                from_status,
                to_status,
                actor,
                details,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                plan_id,
                task_id,
                event_type,
                from_status,
                to_status,
                actor,
                json.dumps(details or {}),
                self._now(),
            ),
        )

    async def create_plan(
        self,
        plan: TaskPlan,
        project_name: str | None = None,
        workflow_mode: str | None = None,
    ):
        """Persist an approved-for-review task proposal.

        A previously registered draft plan (planning session) is
        upgraded in place. A plan that has already been imported is
        never overwritten.
        """

        now = self._now()

        async with aiosqlite.connect(self.database_path) as db:
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute("BEGIN IMMEDIATE")

            try:
                db.row_factory = aiosqlite.Row

                cursor = await db.execute(
                    "SELECT status FROM plans WHERE plan_id = ?",
                    (plan.plan_id,),
                )
                existing = await cursor.fetchone()

                if (
                    existing is not None
                    and existing["status"] != TaskStatus.DRAFT.value
                ):
                    raise PlanAlreadyImported(
                        "This plan has already been imported."
                    )

                task_ids = [task.task_id for task in plan.tasks]
                placeholders = ",".join("?" for _ in task_ids)
                cursor = await db.execute(
                    f"SELECT task_id FROM tasks WHERE task_id IN ({placeholders})",
                    task_ids,
                )
                collisions = [row["task_id"] for row in await cursor.fetchall()]

                if collisions:
                    raise ValueError(
                        "Task IDs already exist in another plan: "
                        + ", ".join(sorted(collisions)[:10])
                    )

                if existing is None:
                    await db.execute(
                        """
                        INSERT INTO plans (
                            plan_id,
                            objective,
                            status,
                            execution_status,
                            project_name,
                            workflow_mode,
                            created_at,
                            updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            plan.plan_id,
                            plan.objective,
                            TaskStatus.AWAITING_APPROVAL.value,
                            "not_started",
                            project_name,
                            workflow_mode,
                            now,
                            now,
                        ),
                    )
                else:
                    await db.execute(
                        """
                        UPDATE plans
                        SET objective = ?,
                            status = ?,
                            execution_status = 'not_started',
                            project_name = COALESCE(?, project_name),
                            workflow_mode = ?,
                            updated_at = ?
                        WHERE plan_id = ?
                        """,
                        (
                            plan.objective,
                            TaskStatus.AWAITING_APPROVAL.value,
                            project_name,
                            workflow_mode,
                            now,
                            plan.plan_id,
                        ),
                    )

                await self._add_event(
                    db,
                    plan.plan_id,
                    "plan_imported" if existing is not None else "plan_created",
                    from_status=(
                        TaskStatus.DRAFT.value if existing is not None else None
                    ),
                    to_status=TaskStatus.AWAITING_APPROVAL.value,
                    details={
                        "task_count": len(plan.tasks),
                        "workflow_mode": workflow_mode or "manual",
                    },
                )

                for task in plan.tasks:
                    await db.execute(
                        """
                        INSERT INTO tasks (
                            task_id,
                            plan_id,
                            title,
                            description,
                            assigned_agent_id,
                            depends_on,
                            risk_level,
                            status,
                            requires_approval,
                            created_at,
                            updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            task.task_id,
                            plan.plan_id,
                            task.title,
                            task.description,
                            task.assigned_agent_id,
                            json.dumps(task.depends_on),
                            task.risk_level.value,
                            TaskStatus.AWAITING_APPROVAL.value,
                            1,
                            now,
                            now,
                        ),
                    )

                    await self._add_event(
                        db,
                        plan.plan_id,
                        "task_created",
                        task_id=task.task_id,
                        to_status=TaskStatus.AWAITING_APPROVAL.value,
                        details={
                            "assigned_agent": task.assigned_agent_id
                        },
                    )

                await db.commit()

            except Exception:
                await db.rollback()
                raise

    async def apply_decision(
        self,
        plan_id: str,
        approved: bool,
        comment: str = "",
        actor: str = "owner",
    ):
        """Move tasks into queued/blocked or cancelled states."""

        now = self._now()

        async with aiosqlite.connect(self.database_path) as db:
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute("BEGIN IMMEDIATE")

            try:
                db.row_factory = aiosqlite.Row

                cursor = await db.execute(
                    "SELECT * FROM plans WHERE plan_id = ?",
                    (plan_id,),
                )
                plan = await cursor.fetchone()

                if plan is None:
                    raise LookupError("Task plan not found")

                if plan["status"] != TaskStatus.AWAITING_APPROVAL.value:
                    raise ValueError(
                        "Task plan has already received a decision"
                    )

                cursor = await db.execute(
                    "SELECT * FROM tasks WHERE plan_id = ?",
                    (plan_id,),
                )
                tasks = await cursor.fetchall()

                if approved:
                    plan_status = TaskStatus.APPROVED.value
                else:
                    plan_status = TaskStatus.REJECTED.value

                for task in tasks:

                    old_status = task["status"]

                    if not approved:
                        new_status = TaskStatus.CANCELLED.value

                    elif json.loads(task["depends_on"]):
                        new_status = TaskStatus.BLOCKED.value

                    else:
                        new_status = TaskStatus.QUEUED.value

                    await db.execute(
                        """
                        UPDATE tasks
                        SET status = ?, updated_at = ?
                        WHERE task_id = ?
                        """,
                        (
                            new_status,
                            now,
                            task["task_id"],
                        ),
                    )

                    await self._add_event(
                        db,
                        plan_id,
                        "approval_decision",
                        task_id=task["task_id"],
                        from_status=old_status,
                        to_status=new_status,
                        actor=actor,
                        details={"comment": comment},
                    )

                await db.execute(
                    """
                    UPDATE plans
                    SET status = ?,
                        decision_comment = ?,
                        updated_at = ?
                    WHERE plan_id = ?
                    """,
                    (
                        plan_status,
                        comment,
                        now,
                        plan_id,
                    ),
                )

                await self._add_event(
                    db,
                    plan_id,
                    "plan_approved" if approved else "plan_rejected",
                    from_status=TaskStatus.AWAITING_APPROVAL.value,
                    to_status=plan_status,
                    actor=actor,
                    details={"comment": comment},
                )

                await db.commit()

            except Exception:
                await db.rollback()
                raise

        return await self.get_tasks(plan_id=plan_id)

    @staticmethod
    def _decode_task(row):
        result = dict(row)
        result["depends_on"] = json.loads(result["depends_on"])
        result["requires_approval"] = bool(
            result["requires_approval"]
        )
        return result


    async def claim_task(self, task_id: str, agent_id: str):
        """Atomically claim an approved, dependency-ready task."""

        now = self._now()

        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute("BEGIN IMMEDIATE")

            try:
                cursor = await db.execute(
                    """
                    SELECT t.*, p.status AS plan_status
                    FROM tasks t
                    JOIN plans p ON p.plan_id = t.plan_id
                    WHERE t.task_id = ?
                    """,
                    (task_id,),
                )
                task = await cursor.fetchone()

                if task is None:
                    raise LookupError("Task not found")

                if task["plan_status"] != TaskStatus.APPROVED.value:
                    raise PermissionError("Project plan is not approved")

                if task["assigned_agent_id"] != agent_id:
                    raise PermissionError(
                        "Task is assigned to another agent"
                    )

                if task["status"] != TaskStatus.QUEUED.value:
                    raise ValueError(
                        f"Task cannot be claimed from status {task['status']}"
                    )

                dependencies = json.loads(task["depends_on"])

                for dependency_id in dependencies:
                    cursor = await db.execute(
                        "SELECT status FROM tasks WHERE task_id = ?",
                        (dependency_id,),
                    )
                    dependency = await cursor.fetchone()

                    if (
                        dependency is None
                        or dependency["status"] != TaskStatus.COMPLETED.value
                    ):
                        raise ValueError(
                            f"Dependency not completed: {dependency_id}"
                        )

                await db.execute(
                    """
                    UPDATE tasks
                    SET status = ?,
                        attempt_count = attempt_count + 1,
                        started_at = ?,
                        updated_at = ?
                    WHERE task_id = ?
                    """,
                    (
                        TaskStatus.RUNNING.value,
                        now,
                        now,
                        task_id,
                    ),
                )

                await db.execute(
                    """
                    UPDATE plans
                    SET execution_status = 'running',
                        updated_at = ?
                    WHERE plan_id = ?
                    """,
                    (now, task["plan_id"]),
                )

                await self._add_event(
                    db,
                    task["plan_id"],
                    "task_claimed",
                    task_id=task_id,
                    from_status=TaskStatus.QUEUED.value,
                    to_status=TaskStatus.RUNNING.value,
                    actor=agent_id,
                )

                await db.commit()

            except Exception:
                await db.rollback()
                raise

        return await self.get_task(task_id)

    async def complete_task(
        self,
        task_id: str,
        result_summary: str,
        workspace: str,
    ):
        """Complete a running task and unlock ready dependants."""

        now = self._now()

        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute("BEGIN IMMEDIATE")

            try:
                cursor = await db.execute(
                    "SELECT * FROM tasks WHERE task_id = ?",
                    (task_id,),
                )
                task = await cursor.fetchone()

                if task is None:
                    raise LookupError("Task not found")

                if task["status"] != TaskStatus.RUNNING.value:
                    raise ValueError("Only running tasks can be completed")

                await db.execute(
                    """
                    UPDATE tasks
                    SET status = ?,
                        completed_at = ?,
                        updated_at = ?,
                        last_error = NULL
                    WHERE task_id = ?
                    """,
                    (
                        TaskStatus.COMPLETED.value,
                        now,
                        now,
                        task_id,
                    ),
                )

                await self._add_event(
                    db,
                    task["plan_id"],
                    "task_completed",
                    task_id=task_id,
                    from_status=TaskStatus.RUNNING.value,
                    to_status=TaskStatus.COMPLETED.value,
                    actor=task["assigned_agent_id"],
                    details={
                        "workspace": workspace,
                        "result_summary": result_summary[:2000],
                    },
                )

                # Unlock tasks whose dependencies are all complete.
                cursor = await db.execute(
                    """
                    SELECT * FROM tasks
                    WHERE plan_id = ? AND status = ?
                    """,
                    (
                        task["plan_id"],
                        TaskStatus.BLOCKED.value,
                    ),
                )
                blocked_tasks = await cursor.fetchall()

                for dependent in blocked_tasks:
                    dependencies = json.loads(
                        dependent["depends_on"]
                    )

                    ready = True

                    for dependency_id in dependencies:
                        cursor = await db.execute(
                            "SELECT status FROM tasks WHERE task_id = ?",
                            (dependency_id,),
                        )
                        dependency = await cursor.fetchone()

                        if (
                            dependency is None
                            or dependency["status"] != TaskStatus.COMPLETED.value
                        ):
                            ready = False
                            break

                    if ready:
                        await db.execute(
                            """
                            UPDATE tasks
                            SET status = ?, updated_at = ?
                            WHERE task_id = ?
                            """,
                            (
                                TaskStatus.QUEUED.value,
                                now,
                                dependent["task_id"],
                            ),
                        )

                        await self._add_event(
                            db,
                            task["plan_id"],
                            "dependency_satisfied",
                            task_id=dependent["task_id"],
                            from_status=TaskStatus.BLOCKED.value,
                            to_status=TaskStatus.QUEUED.value,
                        )

                cursor = await db.execute(
                    """
                    SELECT COUNT(*) AS remaining
                    FROM tasks
                    WHERE plan_id = ?
                      AND status NOT IN (?, ?)
                    """,
                    (
                        task["plan_id"],
                        TaskStatus.COMPLETED.value,
                        TaskStatus.CANCELLED.value,
                    ),
                )
                remaining = (await cursor.fetchone())["remaining"]

                execution_status = (
                    "completed" if remaining == 0 else "running"
                )

                await db.execute(
                    """
                    UPDATE plans
                    SET execution_status = ?, updated_at = ?
                    WHERE plan_id = ?
                    """,
                    (
                        execution_status,
                        now,
                        task["plan_id"],
                    ),
                )

                await db.commit()

            except Exception:
                await db.rollback()
                raise

        return await self.get_tasks(
            plan_id=task["plan_id"]
        )

    async def fail_task(
        self,
        task_id: str,
        error: str,
    ):
        """Record a failed execution without automatic retry."""

        now = self._now()
        safe_error = error[:4000]

        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute("BEGIN IMMEDIATE")

            try:
                cursor = await db.execute(
                    "SELECT * FROM tasks WHERE task_id = ?",
                    (task_id,),
                )
                task = await cursor.fetchone()

                if task is None:
                    raise LookupError("Task not found")

                if task["status"] != TaskStatus.RUNNING.value:
                    raise ValueError("Only running tasks can be failed")

                await db.execute(
                    """
                    UPDATE tasks
                    SET status = ?,
                        last_error = ?,
                        updated_at = ?
                    WHERE task_id = ?
                    """,
                    (
                        TaskStatus.FAILED.value,
                        safe_error,
                        now,
                        task_id,
                    ),
                )

                await db.execute(
                    """
                    UPDATE plans
                    SET execution_status = 'failed',
                        updated_at = ?
                    WHERE plan_id = ?
                    """,
                    (now, task["plan_id"]),
                )

                await self._add_event(
                    db,
                    task["plan_id"],
                    "task_failed",
                    task_id=task_id,
                    from_status=TaskStatus.RUNNING.value,
                    to_status=TaskStatus.FAILED.value,
                    actor=task["assigned_agent_id"],
                    details={"error": safe_error},
                )

                await db.commit()

            except Exception:
                await db.rollback()
                raise

        return await self.get_task(task_id)

    async def get_tasks(
        self,
        plan_id=None,
        task_status=None,
        agent_id=None,
        limit=100,
    ):
        """Filter persisted tasks."""

        if not 1 <= limit <= 500:
            raise ValueError("Limit must be between 1 and 500")

        conditions = []
        params = []

        if plan_id:
            conditions.append("plan_id = ?")
            params.append(plan_id)

        if task_status:
            conditions.append("status = ?")
            params.append(task_status)

        if agent_id:
            conditions.append("assigned_agent_id = ?")
            params.append(agent_id)

        query = "SELECT * FROM tasks"

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        query += " ORDER BY created_at, task_id LIMIT ?"
        params.append(limit)

        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row

            cursor = await db.execute(query, params)
            rows = await cursor.fetchall()

            return [
                self._decode_task(row)
                for row in rows
            ]

    async def get_task(self, task_id):
        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row

            cursor = await db.execute(
                "SELECT * FROM tasks WHERE task_id = ?",
                (task_id,),
            )

            row = await cursor.fetchone()

            return self._decode_task(row) if row else None

    async def get_recent_events(self, limit=100, after_event_id=None):
        """Retrieve the latest events across all projects."""

        if not 1 <= limit <= 500:
            raise ValueError("Limit must be between 1 and 500")

        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row

            if after_event_id is not None:
                cursor = await db.execute(
                    """
                    SELECT * FROM task_events
                    WHERE event_id > ?
                    ORDER BY event_id DESC
                    LIMIT ?
                    """,
                    (after_event_id, limit),
                )
            else:
                cursor = await db.execute(
                    """
                    SELECT * FROM task_events
                    ORDER BY event_id DESC
                    LIMIT ?
                    """,
                    (limit,),
                )

            rows = await cursor.fetchall()

            result = []
            for row in rows:
                event = dict(row)
                event["details"] = json.loads(event["details"])
                result.append(event)

            return result

    async def get_events(self, plan_id, limit=200):
        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row

            cursor = await db.execute(
                """
                SELECT * FROM task_events
                WHERE plan_id = ?
                ORDER BY event_id
                LIMIT ?
                """,
                (plan_id, limit),
            )

            rows = await cursor.fetchall()
            result = []

            for row in rows:
                event = dict(row)
                event["details"] = json.loads(event["details"])
                result.append(event)

            return result

    async def get_plan(self, plan_id):
        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row

            cursor = await db.execute(
                "SELECT * FROM plans WHERE plan_id = ?",
                (plan_id,),
            )

            row = await cursor.fetchone()

            return dict(row) if row else None

    async def delete_plan(self, plan_id: str) -> dict:
        """Permanently delete a plan with its tasks, executions, planning
        session and events (all cascade). Refuses while any task is running.
        Workspace files on disk are not touched."""
        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute("BEGIN IMMEDIATE")
            try:
                cursor = await db.execute("SELECT * FROM plans WHERE plan_id = ?", (plan_id,))
                plan = await cursor.fetchone()
                if plan is None:
                    raise KeyError(plan_id)
                cursor = await db.execute(
                    "SELECT task_id FROM tasks WHERE plan_id = ? AND status = 'running'",
                    (plan_id,),
                )
                running = [row["task_id"] for row in await cursor.fetchall()]
                if running:
                    raise ValueError(
                        f"Task {running[0]} is running. Stop its session and submit, fail or "
                        "cancel it before deleting the plan."
                    )
                counts = {}
                for table in ("tasks", "task_executions", "task_events"):
                    cursor = await db.execute(f"SELECT COUNT(*) FROM {table} WHERE plan_id = ?", (plan_id,))
                    counts[table] = (await cursor.fetchone())[0]
                await db.execute("DELETE FROM plans WHERE plan_id = ?", (plan_id,))
                # Business plan, its versions, approvals and requirements (cascade).
                await db.execute("DELETE FROM business_plans WHERE plan_id = ? OR business_plan_id = ?", (plan_id, plan_id))
                await db.commit()
            except BaseException:
                await db.rollback()
                raise
        return {"plan": dict(plan), "deleted": counts}

    # ------------------------------------------------------------
    # Planning sessions (draft plans before import)
    # ------------------------------------------------------------

    @staticmethod
    def _decode_planning_session(row):
        if row is None:
            return None
        result = dict(row)
        result["project_details"] = json.loads(result["project_details"])
        return result

    async def create_planning_session(
        self,
        planning_id: str,
        objective: str,
        project_name: str | None,
        project_details: dict,
        workspace: str,
        instruction_file: str,
        expected_output_file: str,
    ):
        """Register a draft plan and its planning-session metadata."""

        now = self._now()

        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute("BEGIN IMMEDIATE")

            try:
                await db.execute(
                    """
                    INSERT INTO plans (
                        plan_id, objective, status, execution_status,
                        project_name, created_at, updated_at
                    )
                    VALUES (?, ?, ?, 'not_started', ?, ?, ?)
                    """,
                    (
                        planning_id,
                        objective,
                        TaskStatus.DRAFT.value,
                        project_name,
                        now,
                        now,
                    ),
                )

                await db.execute(
                    """
                    INSERT INTO planning_sessions (
                        planning_id, project_name, objective,
                        project_details, workspace, instruction_file,
                        expected_output_file, status, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        planning_id,
                        project_name,
                        objective,
                        json.dumps(project_details),
                        workspace,
                        instruction_file,
                        expected_output_file,
                        "awaiting_claude",
                        now,
                        now,
                    ),
                )

                await self._add_event(
                    db,
                    planning_id,
                    "planning_prepared",
                    to_status=TaskStatus.DRAFT.value,
                    actor="owner",
                    details={
                        "project_name": project_name or "",
                        "planning_status": "awaiting_claude",
                    },
                )

                await db.commit()

            except Exception:
                await db.rollback()
                raise

        return await self.get_planning_session(planning_id)

    async def get_planning_session(self, planning_id: str):
        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM planning_sessions WHERE planning_id = ?",
                (planning_id,),
            )
            return self._decode_planning_session(await cursor.fetchone())

    async def update_planning_status(
        self,
        planning_id: str,
        status: str,
        last_error: str | None = None,
        event_type: str | None = None,
        details: dict | None = None,
        actor: str = "beta-leonis",
    ):
        """Persist a planning-session status transition (idempotent)."""

        now = self._now()

        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute("BEGIN IMMEDIATE")

            try:
                cursor = await db.execute(
                    "SELECT status FROM planning_sessions WHERE planning_id = ?",
                    (planning_id,),
                )
                row = await cursor.fetchone()

                if row is None:
                    raise LookupError("Planning session not found")

                previous = row["status"]

                await db.execute(
                    """
                    UPDATE planning_sessions
                    SET status = ?, last_error = ?, updated_at = ?
                    WHERE planning_id = ?
                    """,
                    (
                        status,
                        (last_error or None) and last_error[:4000],
                        now,
                        planning_id,
                    ),
                )

                if event_type and previous != status:
                    await self._add_event(
                        db,
                        planning_id,
                        event_type,
                        actor=actor,
                        details={
                            "planning_status": status,
                            "previous_planning_status": previous,
                            **(details or {}),
                        },
                    )

                await db.commit()

            except Exception:
                await db.rollback()
                raise

        return await self.get_planning_session(planning_id)

    async def revert_import(self, plan_id: str, reason: str):
        """Undo a just-persisted import whose workflow start failed.

        Only plans that were drafts before import and that have not
        received any decision can be reverted.
        """

        now = self._now()

        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute("BEGIN IMMEDIATE")

            try:
                cursor = await db.execute(
                    "SELECT status FROM plans WHERE plan_id = ?",
                    (plan_id,),
                )
                plan = await cursor.fetchone()

                cursor = await db.execute(
                    "SELECT 1 FROM planning_sessions WHERE planning_id = ?",
                    (plan_id,),
                )
                has_session = await cursor.fetchone() is not None

                if (
                    plan is None
                    or not has_session
                    or plan["status"] != TaskStatus.AWAITING_APPROVAL.value
                ):
                    await db.rollback()
                    return False

                await db.execute(
                    "DELETE FROM task_events WHERE plan_id = ? AND event_type = 'task_created'",
                    (plan_id,),
                )
                await db.execute(
                    "DELETE FROM tasks WHERE plan_id = ?",
                    (plan_id,),
                )
                await db.execute(
                    "UPDATE plans SET status = ?, updated_at = ? WHERE plan_id = ?",
                    (TaskStatus.DRAFT.value, now, plan_id),
                )
                await self._add_event(
                    db,
                    plan_id,
                    "plan_import_reverted",
                    from_status=TaskStatus.AWAITING_APPROVAL.value,
                    to_status=TaskStatus.DRAFT.value,
                    details={"reason": reason[:500]},
                )
                await db.commit()
                return True

            except Exception:
                await db.rollback()
                raise

    async def existing_task_ids(self, task_ids: list[str]) -> set[str]:
        if not task_ids:
            return set()

        placeholders = ",".join("?" for _ in task_ids)

        async with aiosqlite.connect(self.database_path) as db:
            cursor = await db.execute(
                f"SELECT task_id FROM tasks WHERE task_id IN ({placeholders})",
                task_ids,
            )
            return {row[0] for row in await cursor.fetchall()}

    # ------------------------------------------------------------
    # Plan listing
    # ------------------------------------------------------------

    async def list_plans(self, limit: int = 200):
        """List all persisted plans with task aggregates."""

        if not 1 <= limit <= 500:
            raise ValueError("Limit must be between 1 and 500")

        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row

            cursor = await db.execute(
                """
                SELECT p.*,
                       ps.status AS planning_status,
                       ps.workspace AS planning_workspace,
                       ps.last_error AS planning_error
                FROM plans p
                LEFT JOIN planning_sessions ps
                       ON ps.planning_id = p.plan_id
                ORDER BY p.created_at DESC
                LIMIT ?
                """,
                (limit,),
            )
            plans = [dict(row) for row in await cursor.fetchall()]

            cursor = await db.execute(
                """
                SELECT plan_id, assigned_agent_id, status, risk_level,
                       COUNT(*) AS n
                FROM tasks
                GROUP BY plan_id, assigned_agent_id, status, risk_level
                """
            )
            aggregates = await cursor.fetchall()

        by_plan: dict[str, dict] = {}

        for row in aggregates:
            entry = by_plan.setdefault(
                row["plan_id"],
                {
                    "task_count": 0,
                    "status_counts": {},
                    "risk_counts": {},
                    "agent_counts": {},
                    "agent_status_counts": {},
                },
            )
            entry["task_count"] += row["n"]
            per_agent = entry["agent_status_counts"].setdefault(row["assigned_agent_id"], {})
            per_agent[row["status"]] = per_agent.get(row["status"], 0) + row["n"]
            for key, value in (
                ("status_counts", row["status"]),
                ("risk_counts", row["risk_level"]),
                ("agent_counts", row["assigned_agent_id"]),
            ):
                entry[key][value] = entry[key].get(value, 0) + row["n"]

        empty = {
            "task_count": 0,
            "status_counts": {},
            "risk_counts": {},
            "agent_counts": {},
            "agent_status_counts": {},
        }

        for plan in plans:
            stats = by_plan.get(plan["plan_id"], empty)
            plan.update(stats)
            plan["assigned_agents"] = sorted(stats["agent_counts"].keys())
            plan["workflow_mode"] = plan.get("workflow_mode") or WORKFLOW_MANUAL
            plan["requirements_state"] = requirements_state(
                plan,
                stats["agent_status_counts"].get(REQUIREMENTS_AGENT, {}),
            )

        return plans

    # ------------------------------------------------------------
    # Retry / cancellation
    # ------------------------------------------------------------

    async def retry_task(self, task_id: str, actor: str = "owner"):
        """Return a failed task to the queue within its attempt limit."""

        now = self._now()

        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute("BEGIN IMMEDIATE")

            try:
                cursor = await db.execute(
                    """
                    SELECT t.*, p.status AS plan_status
                    FROM tasks t JOIN plans p ON p.plan_id = t.plan_id
                    WHERE t.task_id = ?
                    """,
                    (task_id,),
                )
                task = await cursor.fetchone()

                if task is None:
                    raise LookupError("Task not found")

                if task["plan_status"] != TaskStatus.APPROVED.value:
                    raise PermissionError("Project plan is not approved")

                if task["status"] != TaskStatus.FAILED.value:
                    raise ValueError("Only failed tasks can be retried")

                if task["attempt_count"] >= task["max_attempts"]:
                    raise ValueError(
                        "Task has reached its maximum number of attempts "
                        f"({task['max_attempts']})"
                    )

                await db.execute(
                    "UPDATE tasks SET status = ?, updated_at = ? WHERE task_id = ?",
                    (TaskStatus.QUEUED.value, now, task_id),
                )

                await db.execute(
                    """
                    UPDATE plans SET execution_status = 'running', updated_at = ?
                    WHERE plan_id = ? AND execution_status = 'failed'
                    """,
                    (now, task["plan_id"]),
                )

                await self._add_event(
                    db,
                    task["plan_id"],
                    "task_retry_queued",
                    task_id=task_id,
                    from_status=TaskStatus.FAILED.value,
                    to_status=TaskStatus.QUEUED.value,
                    actor=actor,
                    details={
                        "attempt_count": task["attempt_count"],
                        "max_attempts": task["max_attempts"],
                    },
                )

                await db.commit()

            except Exception:
                await db.rollback()
                raise

        return await self.get_task(task_id)

    async def cancel_running_task(
        self,
        task_id: str,
        reason: str,
        actor: str = "owner",
    ):
        """Abandon a running execution and return the task to the queue.

        The attempt remains counted; the workspace is preserved.
        """

        now = self._now()

        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute("BEGIN IMMEDIATE")

            try:
                cursor = await db.execute(
                    "SELECT * FROM tasks WHERE task_id = ?",
                    (task_id,),
                )
                task = await cursor.fetchone()

                if task is None:
                    raise LookupError("Task not found")

                if task["status"] != TaskStatus.RUNNING.value:
                    raise ValueError("Only running tasks can be cancelled")

                await db.execute(
                    "UPDATE tasks SET status = ?, updated_at = ? WHERE task_id = ?",
                    (TaskStatus.QUEUED.value, now, task_id),
                )

                await self._add_event(
                    db,
                    task["plan_id"],
                    "task_cancelled",
                    task_id=task_id,
                    from_status=TaskStatus.RUNNING.value,
                    to_status=TaskStatus.QUEUED.value,
                    actor=actor,
                    details={"reason": reason[:1000]},
                )

                await db.commit()

            except Exception:
                await db.rollback()
                raise

        return await self.get_task(task_id)

    # ------------------------------------------------------------
    # Task executions (interactive Claude Code attempts)
    # ------------------------------------------------------------

    async def create_execution(
        self,
        execution_id: str,
        task_id: str,
        plan_id: str,
        agent_id: str,
        attempt: int,
        workspace: str,
        instruction_file: str,
        result_file: str,
        mode: str = "manual",
    ):
        now = self._now()

        async with aiosqlite.connect(self.database_path) as db:
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute(
                """
                INSERT INTO task_executions (
                    execution_id, task_id, plan_id, agent_id, attempt,
                    status, workspace, instruction_file, result_file,
                    created_at, updated_at, mode
                )
                VALUES (?, ?, ?, ?, ?, 'prepared', ?, ?, ?, ?, ?, ?)
                """,
                (
                    execution_id,
                    task_id,
                    plan_id,
                    agent_id,
                    attempt,
                    workspace,
                    instruction_file,
                    result_file,
                    now,
                    now,
                    mode,
                ),
            )
            await self._add_event(
                db,
                plan_id,
                "task_execution_prepared",
                task_id=task_id,
                actor="beta-leonis-auto" if mode == "auto" else "owner",
                details={"execution_id": execution_id, "attempt": attempt, "mode": mode},
            )
            await db.commit()

        return await self.get_execution(execution_id)

    EXECUTION_FIELDS = {
        "status",
        "mode",
        "terminal_session_id",
        "exit_code",
        "result_summary",
        "error",
        "started_at",
        "finished_at",
    }

    async def update_execution(self, execution_id: str, **fields):
        unknown = set(fields) - self.EXECUTION_FIELDS

        if unknown:
            raise ValueError(f"Unknown execution fields: {sorted(unknown)}")

        fields["updated_at"] = self._now()
        assignments = ", ".join(f"{key} = ?" for key in fields)

        async with aiosqlite.connect(self.database_path) as db:
            await db.execute(
                f"UPDATE task_executions SET {assignments} WHERE execution_id = ?",
                [*fields.values(), execution_id],
            )
            await db.commit()

        return await self.get_execution(execution_id)

    async def get_execution(self, execution_id: str):
        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM task_executions WHERE execution_id = ?",
                (execution_id,),
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def get_executions(
        self,
        task_id: str | None = None,
        plan_id: str | None = None,
        limit: int = 100,
    ):
        conditions = []
        params: list = []

        if task_id:
            conditions.append("task_id = ?")
            params.append(task_id)

        if plan_id:
            conditions.append("plan_id = ?")
            params.append(plan_id)

        query = "SELECT * FROM task_executions"

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)

        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(query, params)
            return [dict(row) for row in await cursor.fetchall()]

    # ------------------------------------------------------------
    # Gated automatic workflow
    # ------------------------------------------------------------

    async def decide_requirements(
        self,
        plan_id: str,
        approve: bool,
        comment: str | None,
        actor: str = "owner",
    ):
        """Approve the Product Manager's requirements, or request changes.

        Requesting changes re-opens the plan's Product Manager tasks and
        holds their dependants again. Nothing is executed here.
        """

        now = self._now()

        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute("BEGIN IMMEDIATE")

            try:
                cursor = await db.execute("SELECT * FROM plans WHERE plan_id = ?", (plan_id,))
                plan = await cursor.fetchone()

                if plan is None:
                    raise LookupError("Plan not found")

                plan = dict(plan)

                if plan.get("workflow_mode") == "business_gated":
                    raise PermissionError(
                        "This plan's requirements are reviewed and approved in the Requirements Review Center."
                    )
                if plan.get("workflow_mode") != WORKFLOW_GATED_AUTO:
                    raise PermissionError("This plan uses the manual workflow; it has no requirements approval.")

                if plan["status"] != TaskStatus.APPROVED.value:
                    raise ValueError("The plan must be approved first.")

                cursor = await db.execute("SELECT * FROM tasks WHERE plan_id = ?", (plan_id,))
                tasks = [self._decode_task(row) for row in await cursor.fetchall()]
                state = requirements_state(plan, pm_counts_from_tasks(tasks))

                if state != REQ_PENDING_REVIEW:
                    raise ValueError(f"Requirements are not awaiting review (state: {state}).")

                if approve:
                    await db.execute(
                        """
                        UPDATE plans
                        SET requirements_status = ?, requirements_comment = ?,
                            requirements_decided_at = ?, auto_paused_reason = NULL,
                            updated_at = ?
                        WHERE plan_id = ?
                        """,
                        (REQ_APPROVED, comment, now, now, plan_id),
                    )
                    await self._add_event(
                        db,
                        plan_id,
                        "requirements_approved",
                        actor=actor,
                        details={"comment": (comment or "")[:2000]},
                    )
                else:
                    await db.execute(
                        """
                        UPDATE plans
                        SET requirements_status = 'changes_requested',
                            requirements_comment = ?, requirements_decided_at = ?,
                            updated_at = ?
                        WHERE plan_id = ?
                        """,
                        (comment, now, now, plan_id),
                    )

                    reopened = []
                    for task in tasks:
                        if task["assigned_agent_id"] != REQUIREMENTS_AGENT or task["status"] != TaskStatus.COMPLETED.value:
                            continue
                        await db.execute(
                            """
                            UPDATE tasks
                            SET status = ?, completed_at = NULL, updated_at = ?
                            WHERE task_id = ?
                            """,
                            (TaskStatus.QUEUED.value, now, task["task_id"]),
                        )
                        task["status"] = TaskStatus.QUEUED.value
                        reopened.append(task["task_id"])
                        await self._add_event(
                            db,
                            plan_id,
                            "requirements_task_reopened",
                            task_id=task["task_id"],
                            from_status=TaskStatus.COMPLETED.value,
                            to_status=TaskStatus.QUEUED.value,
                            actor=actor,
                        )

                    status_by_id = {task["task_id"]: task["status"] for task in tasks}
                    for task in tasks:
                        if task["status"] != TaskStatus.QUEUED.value or task["assigned_agent_id"] == REQUIREMENTS_AGENT:
                            continue
                        if all(status_by_id.get(dep) == TaskStatus.COMPLETED.value for dep in task["depends_on"]):
                            continue
                        await db.execute(
                            "UPDATE tasks SET status = ?, updated_at = ? WHERE task_id = ?",
                            (TaskStatus.BLOCKED.value, now, task["task_id"]),
                        )
                        await self._add_event(
                            db,
                            plan_id,
                            "dependency_reopened",
                            task_id=task["task_id"],
                            from_status=TaskStatus.QUEUED.value,
                            to_status=TaskStatus.BLOCKED.value,
                        )

                    await self._add_event(
                        db,
                        plan_id,
                        "requirements_changes_requested",
                        actor=actor,
                        details={"reason": (comment or "")[:2000], "reopened_tasks": reopened},
                    )

                await db.commit()

            except Exception:
                await db.rollback()
                raise

        return await self.get_plan(plan_id)

    async def latest_event(self, event_type: str, task_id: str) -> dict | None:
        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM task_events WHERE event_type = ? AND task_id = ? ORDER BY event_id DESC LIMIT 1",
                (event_type, task_id),
            )
            row = await cursor.fetchone()

        return {**dict(row), "details": json.loads(row["details"])} if row else None

    async def open_feedback(self, task_id: str) -> list[dict]:
        """Feedback routed to a task since it was last completed, oldest first."""

        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT * FROM task_events
                WHERE task_id = ? AND event_type IN ('task_sent_back', 'observation_routed', 'task_reopened')
                  AND event_id > COALESCE(
                      (SELECT MAX(event_id) FROM task_events
                       WHERE task_id = ? AND event_type = 'task_completed'), 0)
                ORDER BY event_id
                """,
                (task_id, task_id),
            )
            rows = await cursor.fetchall()

        return [{**dict(row), "details": json.loads(row["details"])} for row in rows]

    async def accepted_findings(self, plan_id: str) -> set[str]:
        """Security findings the human accepted for this plan."""

        async with aiosqlite.connect(self.database_path) as db:
            cursor = await db.execute(
                "SELECT details FROM task_events WHERE plan_id = ? AND event_type = 'guardrails_accepted'",
                (plan_id,),
            )
            return {key for (details,) in await cursor.fetchall() for key in json.loads(details)["keys"]}

    async def send_back(
        self,
        held_task_id: str,
        target_task_id: str,
        feedback: str,
        max_rounds: int,
        actor: str = "owner",
        keys: list[str] | None = None,
        refused_execution_id: str | None = None,
        keep_pause: bool = False,
    ):
        """Reopen ``target`` with feedback and hold everything that builds on it.

        ``held`` is the running or failed task whose result was refused. It is
        either the target itself or one of the tasks that depend on it.
        """

        now = self._now()

        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute("BEGIN IMMEDIATE")

            try:
                cursor = await db.execute("SELECT plan_id FROM tasks WHERE task_id = ?", (held_task_id,))
                row = await cursor.fetchone()
                if row is None:
                    raise LookupError("Task not found")
                plan_id = row["plan_id"]

                cursor = await db.execute("SELECT * FROM tasks WHERE plan_id = ?", (plan_id,))
                tasks = {task["task_id"]: task for task in map(self._decode_task, await cursor.fetchall())}

                if target_task_id not in tasks:
                    raise LookupError("Task not found")

                # Everything that directly or indirectly depends on the target.
                dependants: set[str] = set()
                grew = True
                while grew:
                    grew = False
                    for task_id, task in tasks.items():
                        if task_id not in dependants and any(
                            dep == target_task_id or dep in dependants for dep in task["depends_on"]
                        ):
                            dependants.add(task_id)
                            grew = True

                if held_task_id != target_task_id and held_task_id not in dependants:
                    raise ValueError("The held task does not depend on the task it is sent back to")
                if tasks[held_task_id]["status"] not in {TaskStatus.RUNNING.value, TaskStatus.FAILED.value}:
                    raise ValueError("Only a running or failed task can be sent back")
                if any(
                    task["status"] == TaskStatus.RUNNING.value and task_id != held_task_id
                    for task_id, task in tasks.items()
                ):
                    raise ValueError("Another task of this plan is still running")

                cursor = await db.execute(
                    "SELECT COUNT(*) AS n FROM task_events WHERE event_type = 'task_sent_back' AND task_id = ?",
                    (target_task_id,),
                )
                rounds = (await cursor.fetchone())["n"]
                if rounds >= max_rounds:
                    raise ValueError(
                        f"This task was already sent back {rounds} times, which is the limit. "
                        "Fix the workspace yourself, then accept the result, or cancel the task."
                    )

                for task_id in (target_task_id, *sorted(dependants)):
                    task = tasks[task_id]
                    if task["status"] == TaskStatus.CANCELLED.value:
                        continue
                    status = TaskStatus.QUEUED.value if task_id == target_task_id else TaskStatus.BLOCKED.value
                    # Rework the human asked for must not run into the attempt
                    # limit, which only guards against repeated failures.
                    await db.execute(
                        """
                        UPDATE tasks
                        SET status = ?, completed_at = NULL, updated_at = ?,
                            max_attempts = MAX(max_attempts, attempt_count + 1)
                        WHERE task_id = ?
                        """,
                        (status, now, task_id),
                    )
                    await db.execute(
                        """
                        UPDATE task_executions
                        SET status = 'cancelled', error = ?, updated_at = ?,
                            finished_at = COALESCE(finished_at, ?)
                        WHERE task_id = ? AND status IN ('prepared', 'running', 'awaiting_review')
                        """,
                        (f"Sent back: {feedback}"[:1000], now, now, task_id),
                    )
                    if task_id != target_task_id and task["status"] == status:
                        continue
                    await self._add_event(
                        db,
                        plan_id,
                        "task_sent_back" if task_id == target_task_id else "dependency_reopened",
                        task_id=task_id,
                        from_status=task["status"],
                        to_status=status,
                        actor=actor,
                        details=(
                            {
                                "feedback": feedback[:6000],
                                "from_task": held_task_id,
                                "round": rounds + 1,
                                "keys": keys or [],
                                "refused_execution_id": refused_execution_id,
                            }
                            if task_id == target_task_id
                            else {}
                        ),
                    )

                await db.execute(
                    """
                    UPDATE plans
                    SET auto_paused_reason = CASE WHEN ? THEN auto_paused_reason END,
                        execution_status = 'running', updated_at = ?
                    WHERE plan_id = ?
                    """,
                    (keep_pause, now, plan_id),
                )
                await db.commit()

            except Exception:
                await db.rollback()
                raise

        return await self.get_task(target_task_id)

    # ------------------------------------------------------------
    # Versions of the approved requirements
    # ------------------------------------------------------------

    async def _requirements_version(self, plan_id: str, status: str) -> dict | None:
        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM requirements_baselines WHERE plan_id = ? AND status = ? ORDER BY version DESC LIMIT 1",
                (plan_id, status),
            )
            row = await cursor.fetchone()
        return {**dict(row), "files": json.loads(row["files"])} if row else None

    async def approved_requirements(self, plan_id: str) -> dict | None:
        """The version the human approved last."""
        return await self._requirements_version(plan_id, "approved")

    async def proposed_requirements(self, plan_id: str) -> dict | None:
        """The change that waits for the human, if any."""
        return await self._requirements_version(plan_id, "proposed")

    @staticmethod
    async def _next_requirements_version(db, plan_id: str) -> int:
        cursor = await db.execute(
            "SELECT COALESCE(MAX(version), 0) + 1 FROM requirements_baselines WHERE plan_id = ?", (plan_id,)
        )
        return (await cursor.fetchone())[0]

    async def save_approved_requirements(self, plan_id: str, files: dict, comment: str | None) -> int:
        """Store what the human approves. The same content keeps its version."""

        current = await self.approved_requirements(plan_id)
        if current and current["files"] == files:
            return current["version"]

        now = self._now()
        async with aiosqlite.connect(self.database_path) as db:
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute("BEGIN IMMEDIATE")
            version = await self._next_requirements_version(db, plan_id)
            await db.execute(
                """
                INSERT INTO requirements_baselines (plan_id, version, status, files, comment, created_at, decided_at)
                VALUES (?, ?, 'approved', ?, ?, ?, ?)
                """,
                (plan_id, version, json.dumps(files), comment, now, now),
            )
            await db.commit()
        return version

    async def propose_requirements_change(
        self, plan_id: str, files: dict, request: str | None, task_id: str | None
    ) -> int:
        """Record a change and withdraw the approval until the human decides."""

        now = self._now()
        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute("BEGIN IMMEDIATE")
            try:
                cursor = await db.execute(
                    "SELECT * FROM requirements_baselines WHERE plan_id = ? AND status = 'proposed'", (plan_id,)
                )
                earlier = await cursor.fetchone()
                if earlier and json.loads(earlier["files"]) == files and (earlier["request"] or None) == request:
                    await db.rollback()
                    return earlier["version"]
                if earlier:
                    # Changed again before the decision: the human must see the latest.
                    await db.execute(
                        "UPDATE requirements_baselines SET status = 'rejected', comment = 'Replaced by a later change', "
                        "decided_at = ? WHERE plan_id = ? AND version = ?",
                        (now, plan_id, earlier["version"]),
                    )
                    request = request or earlier["request"]
                    task_id = task_id or earlier["task_id"]
                version = await self._next_requirements_version(db, plan_id)
                await db.execute(
                    """
                    INSERT INTO requirements_baselines (plan_id, version, status, files, request, task_id, created_at)
                    VALUES (?, ?, 'proposed', ?, ?, ?, ?)
                    """,
                    (plan_id, version, json.dumps(files), request, task_id, now),
                )
                await db.execute(
                    "UPDATE plans SET requirements_status = 'change_proposed', updated_at = ? WHERE plan_id = ?",
                    (now, plan_id),
                )
                await self._add_event(
                    db,
                    plan_id,
                    "requirements_change_proposed",
                    task_id=task_id,
                    actor="beta-leonis-guardrails",
                    details={"version": version, "request": request},
                )
                await db.commit()
            except Exception:
                await db.rollback()
                raise
        return version

    async def decide_requirements_change(
        self, plan_id: str, version: int, approve: bool, files: dict | None = None, comment: str | None = None
    ):
        """Approve a change and restart the engineering work on it, or reject it.

        Work done under the old version does not count for the new one, so
        after an approval every engineering task that already ran runs again.
        """

        now = self._now()
        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute("BEGIN IMMEDIATE")
            try:
                cursor = await db.execute(
                    """
                    UPDATE requirements_baselines
                    SET status = ?, files = COALESCE(?, files), comment = ?, decided_at = ?
                    WHERE plan_id = ? AND version = ? AND status = 'proposed'
                    """,
                    (
                        "approved" if approve else "rejected",
                        json.dumps(files) if files is not None else None,
                        comment,
                        now,
                        plan_id,
                        version,
                    ),
                )
                if cursor.rowcount != 1:
                    raise ValueError("This change is no longer waiting for a decision.")

                await db.execute(
                    """
                    UPDATE plans
                    SET requirements_status = ?, requirements_decided_at = ?, updated_at = ?,
                        auto_paused_reason = CASE WHEN ? THEN NULL ELSE auto_paused_reason END,
                        execution_status = CASE WHEN ? THEN 'running' ELSE execution_status END
                    WHERE plan_id = ?
                    """,
                    (REQ_APPROVED, now, now, approve, approve, plan_id),
                )
                await self._add_event(
                    db,
                    plan_id,
                    "requirements_change_approved" if approve else "requirements_change_rejected",
                    actor="owner",
                    details={"version": version, "comment": (comment or "")[:2000]},
                )

                if approve:
                    await self._restart_engineering(db, plan_id, version, now)

                await db.commit()
            except Exception:
                await db.rollback()
                raise

    async def _restart_engineering(self, db, plan_id: str, version: int, now: str):
        cursor = await db.execute("SELECT * FROM tasks WHERE plan_id = ?", (plan_id,))
        tasks = {task["task_id"]: task for task in map(self._decode_task, await cursor.fetchall())}
        done = {
            task_id
            for task_id, task in tasks.items()
            if task["assigned_agent_id"] == REQUIREMENTS_AGENT and task["status"] == TaskStatus.COMPLETED.value
        }

        for task_id, task in tasks.items():
            if task["assigned_agent_id"] == REQUIREMENTS_AGENT or task["status"] == TaskStatus.CANCELLED.value:
                continue
            status = TaskStatus.QUEUED.value if set(task["depends_on"]) <= done else TaskStatus.BLOCKED.value
            await db.execute(
                """
                UPDATE task_executions
                SET status = 'cancelled', error = 'The approved requirements changed', updated_at = ?,
                    finished_at = COALESCE(finished_at, ?)
                WHERE task_id = ? AND status IN ('prepared', 'running', 'awaiting_review')
                """,
                (now, now, task_id),
            )
            await db.execute(
                """
                UPDATE tasks
                SET status = ?, completed_at = NULL, updated_at = ?,
                    max_attempts = MAX(max_attempts, attempt_count + 1)
                WHERE task_id = ?
                """,
                (status, now, task_id),
            )
            if task["attempt_count"]:
                await self._add_event(
                    db,
                    plan_id,
                    "task_reopened",
                    task_id=task_id,
                    from_status=task["status"],
                    to_status=status,
                    actor="owner",
                    details={
                        "feedback": (
                            f"The human approved version {version} of the requirements. Compare your earlier "
                            "work with the approved documents as they are now and update whatever no longer fits."
                        ),
                        "version": version,
                    },
                )
            elif task["status"] != status:
                await self._add_event(
                    db,
                    plan_id,
                    "dependency_satisfied" if status == TaskStatus.QUEUED.value else "dependency_reopened",
                    task_id=task_id,
                    from_status=task["status"],
                    to_status=status,
                )

    async def set_auto_pause(self, plan_id: str, reason: str | None, actor: str = "beta-leonis"):
        """Pause (reason) or resume (None) the automatic chain of a plan."""

        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys=ON")
            cursor = await db.execute(
                "SELECT workflow_mode, auto_paused_reason FROM plans WHERE plan_id = ?",
                (plan_id,),
            )
            row = await cursor.fetchone()

            if row is None:
                raise LookupError("Plan not found")

            if row["workflow_mode"] not in GATED_MODES:
                raise PermissionError("This plan uses the manual workflow.")

            if (row["auto_paused_reason"] or None) == (reason or None):
                return await self.get_plan(plan_id)

            await db.execute(
                "UPDATE plans SET auto_paused_reason = ?, updated_at = ? WHERE plan_id = ?",
                (reason[:1000] if reason else None, self._now(), plan_id),
            )
            await self._add_event(
                db,
                plan_id,
                "auto_chain_paused" if reason else "auto_chain_resumed",
                actor=actor,
                details={"reason": reason[:1000]} if reason else {},
            )
            await db.commit()

        return await self.get_plan(plan_id)
