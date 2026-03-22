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
try:
    _chroma_warmup = _chromadb.PersistentClient(
        path=_os.getenv("CHROMA_PERSIST_PATH", "./data/chroma_db")
    )
    _chroma_warmup.get_or_create_collection("_warmup")
    del _chroma_warmup
except Exception:
    pass  # 预热失败不阻断启动，最坏情况退化到原有行为
# ────────────────────────────────────────────────────────────────────────────

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.api.routers import chat, files, sessions, settings, status

app = FastAPI(
    title="OpsMind API",
    description="OpsMind 智能分析平台后端接口",
    version="0.6.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(sessions.router, prefix="/api")
app.include_router(chat.router, prefix="/api")
app.include_router(files.router, prefix="/api")
app.include_router(settings.router, prefix="/api")
app.include_router(status.router, prefix="/api")


@app.get("/api/health")
def health():
    return {"status": "ok", "version": "0.6.0"}
