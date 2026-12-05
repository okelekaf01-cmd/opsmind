"""
OpsMind FastAPI 适配层入口
创建 app、注册 CORS、挂载路由
"""
# ── Windows 兼容：预热 chromadb HNSW native lib ──────────────────────────────
# chromadb 内部使用 hnswlib（C++ native 扩展）做向量索引。
# 在 Windows 上，若 numpy 先于 hnswlib 加载（由 data_engine.py 导入触发），
# 两者的 native memory allocator 会冲突导致 segfault。
# 解决方案：在所有 router import（会间接引入 numpy）之前，
# 主动触发一次 chromadb collection 访问，让 hnswlib 先完成 native 初始化。
import os as _os
import chromadb as _chromadb
from src.services.chroma_engine import repair_legacy_chroma_configs as _repair_chroma_configs
try:
    _repair_chroma_configs(_os.getenv("CHROMA_PERSIST_PATH", "./data/chroma_db"))
    _chroma_warmup = _chromadb.PersistentClient(
        path=_os.getenv("CHROMA_PERSIST_PATH", "./data/chroma_db")
    )
    _chroma_warmup.get_or_create_collection("_warmup")
    del _chroma_warmup
except Exception:
    pass  # 预热失败不阻断启动，最坏情况退化到原有行为
# ────────────────────────────────────────────────────────────────────────────

import asyncio as _asyncio
import logging as _logging
import traceback as _traceback
from contextlib import asynccontextmanager as _asynccontextmanager
from pathlib import Path as _Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from src.agent_tasks import (
    DefaultTaskPlanner,
    DurableScheduler,
    SQLiteTaskStore,
    Supervisor,
    TaskService,
    WorkerRegistry,
)
from src.api.deps import get_query_runtime
from src.api.routers import auth, chat, data_projects, dataspaces, db_connections, evidence, feishu_bot, files, knowledge, metrics, sessions, settings, status, tasks
from src.api.routers import mcp as mcp_router
from src.api.routers import analytics
from src.api.routers import workspace
from src.api.task_runtime import DeterministicReportWorker, QueryRuntimeTaskExecutor, QueryRuntimeTaskVerifier
from src.main_workflow import get_core

APP_VERSION = "0.7.0"


def _bounded_positive_env(name: str, default: int, *, maximum: int = 8) -> int:
    """Read local Worker limits defensively; invalid values keep a safe default."""
    try:
        value = int(_os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default
    return min(max(1, value), maximum)


@_asynccontextmanager
async def _task_lifespan(application: FastAPI):
    """Own the independent local Agent Mode journal and scheduler lifecycle."""
    agent_mode_enabled = _os.getenv("OPSMIND_AGENT_MODE", "enabled").strip().lower() not in {
        "0", "false", "disabled", "off",
    }
    application.state.agent_mode_enabled = agent_mode_enabled
    if not agent_mode_enabled:
        yield
        return
    core = get_core()
    store = SQLiteTaskStore(_Path("./data/agent_tasks.db"))
    service = TaskService(store)
    max_concurrency = _bounded_positive_env("OPSMIND_AGENT_TASK_MAX_CONCURRENCY", 2)
    role_concurrency = {
        "sql_worker": min(
            max_concurrency,
            _bounded_positive_env("OPSMIND_AGENT_TASK_SQL_WORKER_CONCURRENCY", 1),
        ),
        "report_worker": min(
            max_concurrency,
            _bounded_positive_env("OPSMIND_AGENT_TASK_REPORT_WORKER_CONCURRENCY", 1),
        ),
    }
    worker_registry = WorkerRegistry(
        {
            "sql_worker": QueryRuntimeTaskExecutor(get_query_runtime(core), store),
            "report_worker": DeterministicReportWorker(),
        },
        role_concurrency=role_concurrency,
    )
    # The composition root intentionally chooses the deterministic local
    # planner.  A host may inject a constrained model-backed TaskPlanner on
    # application state before lifespan startup without widening Worker tools.
    planner = getattr(application.state, "task_planner", None) or DefaultTaskPlanner()
    scheduler = DurableScheduler(
        store,
        worker_registry=worker_registry,
        planner=planner,
        verifier=QueryRuntimeTaskVerifier(core.context_manager.db),
        max_concurrency=max_concurrency,
        role_concurrency=role_concurrency,
    )
    supervisor = Supervisor(scheduler)
    stop_requested = _asyncio.Event()

    async def scheduler_loop() -> None:
        while not stop_requested.is_set():
            try:
                await supervisor.run_once()
            except Exception:
                _logging.getLogger("opsmind.agent_tasks").exception(
                    "Agent Task scheduler tick failed"
                )
            try:
                await _asyncio.wait_for(stop_requested.wait(), timeout=0.25)
            except _asyncio.TimeoutError:
                pass

    application.state.task_store = store
    application.state.task_service = service
    application.state.task_scheduler = scheduler
    application.state.task_supervisor = supervisor
    application.state.task_worker_registry = worker_registry
    scheduler_task = _asyncio.create_task(scheduler_loop(), name="agent-task-scheduler")
    try:
        yield
    finally:
        stop_requested.set()
        await scheduler_task
        await supervisor.shutdown()
        store.close()

app = FastAPI(
    title="OpsMind API",
    description="OpsMind 智能分析平台后端接口",
    version=APP_VERSION,
    lifespan=_task_lifespan,
)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """捕获所有未处理异常，开发环境返回详情，生产环境返回通用错误。"""
    import logging as _logging
    _logging.getLogger("opsmind").error("Unhandled exception: %s", _traceback.format_exc())
    if _APP_ENV == "development":
        detail = f"{type(exc).__name__}: {exc}\n{_traceback.format_exc()}"
    else:
        detail = "服务器内部错误，请稍后重试"
    return JSONResponse(status_code=500, content={"detail": detail})

_APP_ENV = _os.getenv("APP_ENV", "development")
_raw_origins = _os.getenv("ALLOWED_ORIGINS", "")
if _raw_origins.strip():
    _allow_origins = [o.strip() for o in _raw_origins.split(",") if o.strip()]
else:
    _allow_origins = [
        "http://localhost:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:3001",
    ]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/api")
app.include_router(sessions.router, prefix="/api")
app.include_router(chat.router, prefix="/api")
app.include_router(files.router, prefix="/api")
app.include_router(knowledge.router, prefix="/api")
app.include_router(settings.router, prefix="/api")
app.include_router(status.router, prefix="/api")
app.include_router(db_connections.router, prefix="/api")
app.include_router(data_projects.router, prefix="/api")
app.include_router(analytics.router, prefix="/api")
app.include_router(workspace.router, prefix="/api")
app.include_router(evidence.router, prefix="/api")
app.include_router(metrics.router, prefix="/api")
app.include_router(dataspaces.router, prefix="/api")
app.include_router(feishu_bot.router, prefix="/api")
app.include_router(mcp_router.router, prefix="")
app.include_router(tasks.router, prefix="/api")


@app.get("/api/health")
def health():
    return {"status": "ok", "version": app.version}
