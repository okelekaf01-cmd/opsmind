import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

JOBS_BASE = os.environ.get("HOST_JOBS_PATH", "/srv/opsmind/jobs")

_running_sessions: set = set()
_sessions_lock = threading.Lock()


# ---------- session concurrency ----------

def acquire_session(session_id: str) -> bool:
    with _sessions_lock:
        if session_id in _running_sessions:
            return False
        _running_sessions.add(session_id)
        return True


def release_session(session_id: str):
    with _sessions_lock:
        _running_sessions.discard(session_id)


def running_session_count() -> int:
    with _sessions_lock:
        return len(_running_sessions)


# ---------- paths ----------

def job_dir(job_id: str) -> Path:
    return Path(JOBS_BASE) / job_id


def create_job_dirs(job_id: str):
    base = job_dir(job_id)
    (base / "input").mkdir(parents=True, exist_ok=True)
    (base / "output").mkdir(parents=True, exist_ok=True)


# ---------- meta.json ----------

def write_meta(job_id: str, session_id: str, status: str = "running"):
    meta = {
        "job_id": job_id,
        "session_id": session_id,
        "status": status,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    (job_dir(job_id) / "meta.json").write_text(json.dumps(meta))


def update_meta_status(job_id: str, status: str):
    path = job_dir(job_id) / "meta.json"
    if path.exists():
        meta = json.loads(path.read_text())
        meta["status"] = status
        path.write_text(json.dumps(meta))


def read_meta(job_id: str) -> Optional[dict]:
    path = job_dir(job_id) / "meta.json"
    if not path.exists():
        return None
    return json.loads(path.read_text())


def is_job_active(job_id: str) -> bool:
    meta = read_meta(job_id)
    return meta is not None and meta.get("status") == "running"


# ---------- code.py ----------

def write_code(job_id: str, preamble: str, user_code: str):
    content = "# -*- coding: utf-8 -*-\n" + preamble + "\n" + user_code
    (job_dir(job_id) / "code.py").write_text(content, encoding="utf-8")


# ---------- output readers ----------

def read_result(job_id: str) -> Optional[dict]:
    path = job_dir(job_id) / "output" / "result.json"
    if not path.exists():
        return None
    return json.loads(path.read_text())


def read_stdout(job_id: str) -> str:
    p = job_dir(job_id) / "output" / "stdout.txt"
    return p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""


def read_stderr(job_id: str) -> str:
    p = job_dir(job_id) / "output" / "stderr.txt"
    return p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""


def get_available_columns(input_file_path: str) -> list:
    """Read column names from data file for error context."""
    try:
        import pandas as pd
        if input_file_path.endswith(".csv"):
            df = pd.read_csv(input_file_path, nrows=0)
        else:
            df = pd.read_excel(input_file_path, nrows=0)
        return list(df.columns)
    except Exception:
        return []


def cleanup_job_dir(job_id: str):
    import shutil
    jd = job_dir(job_id)
    if jd.exists():
        shutil.rmtree(jd, ignore_errors=True)
