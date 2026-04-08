import logging
import os
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import docker
from docker.errors import NotFound

from job_store import JOBS_BASE, cleanup_job_dir, is_job_active

logger = logging.getLogger(__name__)

CONTAINER_TTL_MINUTES = int(os.environ.get("CONTAINER_TTL_MINUTES", "5"))
JOB_DIR_TTL_HOURS = int(os.environ.get("JOB_DIR_TTL_HOURS", "2"))


def cleanup_job_dir_delayed(job_id: str, delay_seconds: int = 300):
    """Delay cleanup so the main app has time to read output files."""
    def _run():
        time.sleep(delay_seconds)
        cleanup_job_dir(job_id)

    threading.Thread(target=_run, daemon=True).start()


# ---------- Layer 2: startup orphan cleanup ----------

def cleanup_orphan_containers():
    try:
        client = docker.from_env()
        containers = client.containers.list(filters={"label": "opsmind.job=true"})
        for c in containers:
            job_id = c.labels.get("opsmind.job_id", "")
            if not is_job_active(job_id):
                try:
                    c.remove(force=True)
                    logger.warning(f"Cleaned up orphan container: {c.name}")
                except NotFound:
                    pass
                except Exception as e:
                    logger.error(f"Failed to remove orphan container {c.name}: {e}")
    except Exception as e:
        logger.error(f"Error during orphan container cleanup: {e}")


# ---------- Layer 3: periodic background cleanup ----------

def _periodic_cleanup():
    while True:
        time.sleep(60)
        try:
            client = docker.from_env()
            now = datetime.now(timezone.utc)

            for c in client.containers.list(filters={"label": "opsmind.job=true"}):
                try:
                    created_str = c.attrs.get("Created", "")
                    created = datetime.fromisoformat(created_str.replace("Z", "+00:00"))
                    age_minutes = (now - created).total_seconds() / 60
                    if age_minutes > CONTAINER_TTL_MINUTES:
                        c.remove(force=True)
                        logger.warning(f"Periodic cleanup: removed stale container {c.name}")
                except NotFound:
                    pass
                except Exception as e:
                    logger.warning(f"Error cleaning container {c.name}: {e}")

            jobs_path = Path(JOBS_BASE)
            if jobs_path.exists():
                cutoff = time.time() - JOB_DIR_TTL_HOURS * 3600
                for d in jobs_path.iterdir():
                    if d.is_dir() and d.stat().st_mtime < cutoff:
                        shutil.rmtree(d, ignore_errors=True)
                        logger.info(f"Periodic cleanup: removed old job dir {d.name}")

        except Exception as e:
            logger.error(f"Error in periodic cleanup: {e}")


def start_periodic_cleanup():
    threading.Thread(target=_periodic_cleanup, daemon=True).start()
