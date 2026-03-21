"""
OpsMind FastAPI 适配层入口
创建 app、注册 CORS、挂载路由
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.api.routers import chat, files, sessions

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


@app.get("/api/health")
def health():
    return {"status": "ok", "version": "0.6.0"}
