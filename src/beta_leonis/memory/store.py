import uuid
from datetime import datetime, timezone
from pathlib import Path

import aiosqlite


class ConversationStore:

    def __init__(self, database_path: str):
        self.database_path = Path(database_path).expanduser()

    @staticmethod
    def _now() -> str:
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
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL
                        CHECK(role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(session_id)
                        REFERENCES sessions(id)
                        ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_messages_session
                ON messages(session_id, id);

                CREATE INDEX IF NOT EXISTS idx_sessions_updated
                ON sessions(updated_at);
            """)

            await db.commit()

    async def create_session(self, title="New conversation"):
        session_id = uuid.uuid4().hex
        now = self._now()

        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row

            await db.execute(
                """
                INSERT INTO sessions
                (id, title, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (session_id, title, now, now),
            )

            await db.commit()

            cursor = await db.execute(
                "SELECT * FROM sessions WHERE id = ?",
                (session_id,),
            )
            row = await cursor.fetchone()

            return dict(row)

    async def get_session(self, session_id):
        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row

            cursor = await db.execute(
                "SELECT * FROM sessions WHERE id = ?",
                (session_id,),
            )
            row = await cursor.fetchone()

            return dict(row) if row else None

    async def list_sessions(self, limit=50):
        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row

            cursor = await db.execute(
                """
                SELECT * FROM sessions
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (limit,),
            )

            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def add_message(self, session_id, role, content):
        now = self._now()

        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row

            cursor = await db.execute(
                "SELECT id FROM sessions WHERE id = ?",
                (session_id,),
            )

            if await cursor.fetchone() is None:
                raise LookupError("Session not found")

            cursor = await db.execute(
                """
                INSERT INTO messages
                (session_id, role, content, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (session_id, role, content, now),
            )

            message_id = cursor.lastrowid

            await db.execute(
                """
                UPDATE sessions
                SET updated_at = ?
                WHERE id = ?
                """,
                (now, session_id),
            )

            await db.commit()

            cursor = await db.execute(
                "SELECT * FROM messages WHERE id = ?",
                (message_id,),
            )

            return dict(await cursor.fetchone())

    async def get_messages(self, session_id, limit=50):
        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row

            cursor = await db.execute(
                """
                SELECT * FROM messages
                WHERE session_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (session_id, limit),
            )

            rows = await cursor.fetchall()
            return [dict(row) for row in reversed(rows)]
