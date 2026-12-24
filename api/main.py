import logging

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query

from jarvis_factory.api.schemas import (
    ChatRequest,
    ChatResponse,
    SessionCreate,
    SessionResponse,
    MessageCreate,
    MessageResponse,
)

from jarvis_factory.config.settings import get_settings

from jarvis_factory.integrations.llm import (
    LLMNotConfigured,
    ModelGateway,
    get_active_model,
    is_llm_configured,
)

from jarvis_factory.memory.store import ConversationStore


settings = get_settings()

logger = logging.getLogger("jarvis")

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):

    logger.info("Starting %s", settings.app_name)

    app.state.model_gateway = ModelGateway()

    app.state.memory_store = ConversationStore(
        settings.database_path
    )

    await app.state.memory_store.initialize()

    logger.info("JARVIS persistent memory initialized")

    yield

    logger.info("Shutting down %s", settings.app_name)


app = FastAPI(
    title=settings.app_name,
    description="Master orchestration service for the Agentic Software Factory.",
    version="0.3.0",
    lifespan=lifespan,
)


@app.get("/", tags=["System"])
async def root():

    return {
        "service": settings.app_name,
        "message": "Welcome to JARVIS",
        "status": "online",
        "documentation": "/docs",
    }


@app.get("/health", tags=["System"])
async def health():

    return {
        "status": "healthy",
        "service": settings.app_name,
        "environment": settings.app_env,
    }


@app.get("/api/v1/system/status", tags=["System"])
async def system_status():

    return {
        "service": settings.app_name,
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

        "orchestration": "not_configured",

        "agents": {
            "registered": 0,
            "planned": 6,
        },
    }


# ------------------------------
# JARVIS CHAT
# ------------------------------

@app.post(
    "/api/v1/chat",
    response_model=ChatResponse,
    tags=["JARVIS Chat"],
)
async def chat(request: ChatRequest):

    try:

        reply = await app.state.model_gateway.generate_reply(
            request.message
        )

        return ChatResponse(
            reply=reply,
            provider=settings.llm_provider,
            model=get_active_model(settings),
        )

    except LLMNotConfigured as exc:

        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from exc

    except Exception as exc:

        logger.exception("JARVIS AI request failed")

        raise HTTPException(
            status_code=502,
            detail="AI provider request failed.",
        ) from exc


# ------------------------------
# PERSISTENT MEMORY
# ------------------------------

@app.post(
    "/api/v1/sessions",
    response_model=SessionResponse,
    status_code=201,
    tags=["JARVIS Memory"],
)
async def create_session(request: SessionCreate):

    return await app.state.memory_store.create_session(
        request.title
    )


@app.get(
    "/api/v1/sessions",
    response_model=list[SessionResponse],
    tags=["JARVIS Memory"],
)
async def list_sessions():

    return await app.state.memory_store.list_sessions()


@app.post(
    "/api/v1/sessions/{session_id}/messages",
    response_model=MessageResponse,
    status_code=201,
    tags=["JARVIS Memory"],
)
async def save_message(
    session_id: str,
    request: MessageCreate,
):

    try:

        return await app.state.memory_store.add_message(
            session_id=session_id,
            role=request.role,
            content=request.content,
        )

    except LookupError as exc:

        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc


@app.get(
    "/api/v1/sessions/{session_id}/messages",
    response_model=list[MessageResponse],
    tags=["JARVIS Memory"],
)
async def get_messages(
    session_id: str,
    limit: int = Query(default=50, ge=1, le=200),
):

    sessions = await app.state.memory_store.list_sessions(
        limit=200
    )

    if not any(s["id"] == session_id for s in sessions):
        raise HTTPException(
            status_code=404,
            detail="Session not found",
        )

    return await app.state.memory_store.get_messages(
        session_id=session_id,
        limit=limit,
    )