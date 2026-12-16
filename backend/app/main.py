from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes_approvals import router as approvals_router
from app.api.routes_projects import router as projects_router
from app.api.routes_providers import router as providers_router
from app.api.routes_system import router as system_router
from app.api.routes_tasks import router as tasks_router
from app.api.ws import ws_manager
from app.config import settings
from app.db.database import init_db
from app.safety.redactor import install_log_redaction, secret_redactor

install_log_redaction()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db()
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(system_router)
app.include_router(providers_router)
app.include_router(projects_router)
app.include_router(tasks_router)
app.include_router(approvals_router)


@app.exception_handler(Exception)
async def safe_global_exception_handler(request: Request, exc: Exception):
    safe_msg = secret_redactor.scrub(str(exc))
    headers: dict[str, str] = {}
    origin = request.headers.get("origin")
    if origin and origin in settings.allowed_origins:
        headers["Access-Control-Allow-Origin"] = origin
        headers["Access-Control-Allow-Credentials"] = "true"
    return JSONResponse(
        status_code=500,
        content={"error": "Internal server error", "detail": safe_msg},
        headers=headers,
    )


@app.get("/api/health")
async def health_check():
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": settings.app_version,
        "engine_type": "local_workspace_orchestrator",
        "antigravity_ide_remote_control": False,
    }


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await ws_manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        await ws_manager.disconnect(websocket)
