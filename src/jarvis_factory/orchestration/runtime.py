from contextlib import asynccontextmanager
from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from jarvis_factory.orchestration.graph import (
    build_orchestrator,
)


@asynccontextmanager
async def open_orchestrator(checkpoint_path: str):

    path = Path(checkpoint_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)

    async with AsyncSqliteSaver.from_conn_string(
        str(path)
    ) as checkpointer:

        await checkpointer.setup()

        orchestrator = build_orchestrator(
            checkpointer
        )

        yield orchestrator
