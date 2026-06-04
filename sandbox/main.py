import logging
from contextlib import asynccontextmanager
from pathlib import Path

import docker
from dotenv import load_dotenv
from fastapi import FastAPI
from pydantic import BaseModel

# 加载同目录下的 .env，确保 HOST_JOBS_PATH 等环境变量正确读取
load_dotenv(Path(__file__).parent / ".env")

from cleanup import cleanup_orphan_containers, start_periodic_cleanup
from code_validator import validate_code
from job_store import acquire_session, release_session, cleanup_job_dir
from sandbox_runner import MAX_CONCURRENT_JOBS, execute_job, get_running_jobs_count

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    cleanup_orphan_containers()
    start_periodic_cleanup()
    logger.info("opsmind-sandbox started")
    yield


app = FastAPI(title="opsmind-sandbox", version="1.0.0", lifespan=lifespan)


class ExecuteRequest(BaseModel):
    job_id: str
    session_id: str
    code: str
    input_file_path: str = ""
    workspace_mode: bool = False


@app.post("/execute")
def execute(req: ExecuteRequest):
    # 1. AST validation
    err = validate_code(req.code)
    if err:
        return {
            "success": False,
            "job_id": req.job_id,
            "error_type": "validation",
            "stderr": err,
            "execution_time_ms": 0,
        }

    # 2. Session concurrency check
    if not acquire_session(req.session_id):
        return {
            "success": False,
            "job_id": req.job_id,
            "error_type": "concurrent",
            "stderr": f"Session {req.session_id} already has a running job",
            "execution_time_ms": 0,
        }

    try:
        return execute_job(
            job_id=req.job_id,
            session_id=req.session_id,
            code=req.code,
            input_file_path=req.input_file_path,
            workspace_mode=req.workspace_mode,
        )
    finally:
        release_session(req.session_id)


@app.get("/health")
def health():
    docker_ok = True
    try:
        docker.from_env().ping()
    except Exception:
        docker_ok = False

    return {
        "status": "ok" if docker_ok else "degraded",
        "docker": docker_ok,
        "running_jobs": get_running_jobs_count(),
        "max_jobs": MAX_CONCURRENT_JOBS,
    }


@app.delete("/jobs/{job_id}")
def delete_job(job_id: str):
    cleanup_job_dir(job_id)
    return {"cleaned": True}
