from fastapi.middleware.cors import CORSMiddleware
from beta_leonis.api.agent_routes import router as agent_router
from beta_leonis.api.execution_routes import router as execution_router
from beta_leonis.api.execution_routes import queue_router as execution_queue_router
from beta_leonis.api.terminal_routes import router as terminal_router
from beta_leonis.agents.auto_chain import AutoChainRunner
from beta_leonis.agents.interactive_execution import InteractiveExecutionService
from beta_leonis.orchestration.workflow_policy import WORKFLOW_GATED_AUTO, WORKFLOW_MODES
from beta_leonis.integrations.claude_cli import (
    ClaudeCli,
    TerminalSessionManager,
    resolve_executable,
)
from beta_leonis.orchestration.planning_service import PlanningService
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
import asyncio
from beta_leonis.agents.execution_manager import ExecutionManager
from beta_leonis.agents.execution_service import DeveloperExecutionService
import logging

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query

from beta_leonis.api.schemas import (
    ChatRequest,
    ChatResponse,
    SessionCreate,
    SessionResponse,
    MessageCreate,
    MessageResponse,
)

from beta_leonis.config.settings import get_settings

from beta_leonis.integrations.llm import (
    LLMNotConfigured,
    ModelGateway,
    get_active_model,
    is_llm_configured,
)

from beta_leonis.memory.store import ConversationStore
from beta_leonis.memory.task_queue import TaskQueueStore
from beta_leonis.orchestration.runtime import open_orchestrator
from beta_leonis.orchestration.orchestrator import Orchestrator
from beta_leonis.orchestration.planner import TaskPlanner
from beta_leonis.api.orchestration_routes import router as orchestration_router
from beta_leonis.api.business_routes import router as business_router
from beta_leonis.api.orchestrator_routes import router as orchestrator_router
from beta_leonis.integrations.claude_headless import HeadlessClaudeRunner
from beta_leonis.memory.business_store import BusinessStore
from beta_leonis.config.legacy_layout import migrate_legacy_layout
from beta_leonis.agents.workspace_manager import WorkspaceManager
from beta_leonis.orchestration.business_service import BusinessWorkflowService


settings = get_settings()

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger("beta_leonis")


@asynccontextmanager
async def lifespan(app: FastAPI):

    logger.info("Starting Beta Leonis")

    # Move databases and workspace folders that still use the former
    # project name, before anything opens them.
    migrate_legacy_layout(settings, WorkspaceManager().workspace_root)

    app.state.model_gateway = ModelGateway()
    app.state.task_planner = TaskPlanner()

    app.state.memory_store = ConversationStore(
        settings.database_path
    )

    await app.state.memory_store.initialize()

    app.state.task_queue = TaskQueueStore(
        settings.task_queue_database_path
    )

    await app.state.task_queue.initialize()

    # Interactive Claude Code CLI (Claude subscription via Claude Code).
    app.state.claude_cli = ClaudeCli(
        resolve_executable(settings.claude_executable)
    )

    if not app.state.claude_cli.available:
        logger.warning(
            "Claude Code CLI not found; interactive sessions are unavailable"
        )

    app.state.terminal_manager = TerminalSessionManager(
        app.state.claude_cli,
        limits={
            "planning": max(1, settings.max_planning_sessions),
            "execution": max(1, settings.max_execution_sessions),
        },
    )

    app.state.planning_service = PlanningService(
        task_queue=app.state.task_queue,
        planner=app.state.task_planner,
        terminals=app.state.terminal_manager,
        workflow_mode=(
            settings.default_workflow_mode
            if settings.default_workflow_mode in WORKFLOW_MODES
            else WORKFLOW_GATED_AUTO
        ),
    )

    app.state.interactive_execution = InteractiveExecutionService(
        task_queue=app.state.task_queue,
        terminals=app.state.terminal_manager,
    )

    app.state.auto_chain = AutoChainRunner(
        task_queue=app.state.task_queue,
        execution=app.state.interactive_execution,
        terminals=app.state.terminal_manager,
        idle_seconds=max(1.0, settings.auto_complete_idle_seconds),
        poll_seconds=max(0.5, settings.auto_chain_poll_seconds),
    )

    # Coordinates all six agents and collects the human decisions.
    # (app.state.orchestrator is the LangGraph plan-approval graph.)
    app.state.team_orchestrator = Orchestrator(
        task_queue=app.state.task_queue,
        execution=app.state.interactive_execution,
        auto_chain=app.state.auto_chain,
        terminals=app.state.terminal_manager,
    )

    app.state.decision_lock = asyncio.Lock()

    app.state.execution_manager = ExecutionManager(
        execution_service=DeveloperExecutionService(
            task_queue=app.state.task_queue
        ),
        max_concurrency=1,
    )

    async with open_orchestrator(
        settings.workflow_checkpoint_path
    ) as orchestrator:

        app.state.orchestrator = orchestrator

        # Business-first planning and requirements (headless Claude Code, no tools).
        app.state.business_workflow = BusinessWorkflowService(
            store=BusinessStore(settings.task_queue_database_path),
            task_queue=app.state.task_queue,
            runner=HeadlessClaudeRunner(
                app.state.claude_cli.executable,
                max_concurrency=max(1, settings.headless_max_concurrency),
            ),
            get_graph=lambda: app.state.orchestrator,
            decision_lock=app.state.decision_lock,
            get_auto_chain=lambda: getattr(app.state, "auto_chain", None),
            project_workspace=app.state.interactive_execution._project_workspace,
            business_timeout=max(30.0, settings.business_turn_timeout_seconds),
            requirements_timeout=max(60.0, settings.requirements_timeout_seconds),
        )
        await app.state.business_workflow.recover()

        logger.info("Beta Leonis memory initialized")
        logger.info("Beta Leonis orchestrator initialized")

        app.state.auto_chain.start()

        yield

    await app.state.auto_chain.stop()
    await app.state.business_workflow.shutdown()
    await app.state.terminal_manager.shutdown()
    await app.state.execution_manager.shutdown()

    logger.info("Stopping Beta Leonis")


app = FastAPI(
    title="Beta Leonis",
    description="Agentic Software Engineering Expert Team",
    version="0.4.0",
    lifespan=lifespan,
)


app.include_router(orchestration_router)
app.include_router(business_router)
app.include_router(orchestrator_router)

@app.get("/")
async def root():
    return {
        "service": "Beta Leonis",
        "status": "online",
        "documentation": "/docs",
    }


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "service": "Beta Leonis",
    }


@app.get("/api/v1/system/status")
async def system_status():

    return {
        "service": "Beta Leonis",
        "status": "running",
        "llm": {
            "provider": settings.llm_provider,
            "model": get_active_model(settings),
            "configured": is_llm_configured(settings),
        },
        "memory": {
            "provider": "sqlite",
            "persistent": True,
        },
        "orchestration": "langgraph_approval_gate",
        "execution": {
            "mode": "interactive_claude_code",
            "legacy_sdk_execution_enabled": settings.legacy_sdk_execution_enabled,
        },
        "agents": {
            "registered": 6,
            "planned": 6,
        },
    }


# -----------------------------------
# CONVERSATIONAL Beta Leonis
# -----------------------------------

@app.post(
    "/api/v1/chat",
    response_model=ChatResponse,
)
async def chat(request: ChatRequest):

    store = app.state.memory_store

    # Reuse an existing session or create a new one.
    if request.session_id:

        session = await store.get_session(
            request.session_id
        )

        if session is None:
            raise HTTPException(
                status_code=404,
                detail="Conversation session not found",
            )

        session_id = request.session_id

    else:

        title = " ".join(request.message.split())[:80]

        session = await store.create_session(
            title=title or "New conversation"
        )

        session_id = session["id"]

    # Save the user's message first.
    await store.add_message(
        session_id=session_id,
        role="user",
        content=request.message,
    )

    # Retrieve recent conversation context.
    history = await store.get_messages(
        session_id=session_id,
        limit=20,
    )

    conversation = [
        {
            "role": message["role"],
            "content": message["content"],
        }
        for message in history
    ]

    # Generate the AI response.
    try:

        reply = await app.state.model_gateway.generate_reply(
            conversation
        )

        if not reply.strip():
            raise RuntimeError("AI provider returned an empty response")

    except LLMNotConfigured as exc:

        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from exc

    except Exception as exc:

        logger.exception("Beta Leonis conversational request failed")

        raise HTTPException(
            status_code=502,
            detail="AI provider request failed.",
        ) from exc

    # Save the assistant's response.
    await store.add_message(
        session_id=session_id,
        role="assistant",
        content=reply,
    )

    return ChatResponse(
        reply=reply,
        provider=settings.llm_provider,
        model=get_active_model(settings),
        session_id=session_id,
    )


# -----------------------------------
# MEMORY: SESSIONS
# -----------------------------------

@app.post(
    "/api/v1/sessions",
    response_model=SessionResponse,
    status_code=201,
)
async def create_session(request: SessionCreate):

    return await app.state.memory_store.create_session(
        request.title
    )


@app.get(
    "/api/v1/sessions",
    response_model=list[SessionResponse],
)
async def list_sessions():

    return await app.state.memory_store.list_sessions()


# -----------------------------------
# MEMORY: MESSAGES
# -----------------------------------

@app.post(
    "/api/v1/sessions/{session_id}/messages",
    response_model=MessageResponse,
    status_code=201,
)
async def save_message(
    session_id: str,
    request: MessageCreate,
):

    try:

        return await app.state.memory_store.add_message(
            session_id,
            request.role,
            request.content,
        )

    except LookupError as exc:

        raise HTTPException(
            status_code=404,
            detail="Session not found",
        ) from exc


@app.get(
    "/api/v1/sessions/{session_id}/messages",
    response_model=list[MessageResponse],
)
async def get_messages(
    session_id: str,
    limit: int = Query(default=50, ge=1, le=200),
):

    session = await app.state.memory_store.get_session(
        session_id
    )

    if session is None:
        raise HTTPException(
            status_code=404,
            detail="Session not found",
        )

    return await app.state.memory_store.get_messages(
        session_id,
        limit,
    )


from beta_leonis.api.task_routes import router as task_router

app.include_router(task_router)


app.include_router(execution_router)


app.include_router(agent_router)

app.include_router(execution_queue_router)

app.include_router(terminal_router)


STATE_CHANGING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@app.middleware("http")
async def reject_foreign_origins(request: Request, call_next):
    """Block cross-site requests to state-changing endpoints.

    Browsers always send Origin on cross-origin POSTs; a page on any
    other site therefore cannot create plans, approve them or launch
    Claude Code sessions. Requests without Origin (curl, tests) are
    allowed because the service only listens on loopback.
    """

    origin = request.headers.get("origin")

    if (
        request.method in STATE_CHANGING_METHODS
        and origin is not None
        and origin not in settings.dashboard_origins
    ):
        return JSONResponse(
            status_code=403,
            content={"detail": "Origin not allowed."},
        )

    return await call_next(request)


# Local Beta Leonis dashboard access.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.dashboard_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type"],
    max_age=600,
)


# Protect against DNS-rebinding: only loopback host names are served.
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["127.0.0.1", "localhost", "::1", "[::1]", "testserver"],
)
