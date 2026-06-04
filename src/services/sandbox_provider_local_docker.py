"""
LocalDockerSandboxProvider

通过 HTTP 调用本地 opsmind-sandbox 服务执行 Python 分析代码。
沙箱服务与主应用共享同一个 HOST_JOBS_PATH 目录（挂载卷或本机路径），
provider 负责准备输入快照，沙箱服务负责隔离执行，provider 负责收集输出图表。

依赖的环境变量：
  SANDBOX_BASE_URL      沙箱服务地址，默认 http://localhost:8001
  SANDBOX_JOBS_PATH     共享任务目录，与沙箱服务的 HOST_JOBS_PATH 一致
                        默认 /srv/opsmind/jobs（Docker）或 C:/srv/opsmind/jobs（Windows）
  CHARTS_PATH           主应用图表输出目录，输出文件会复制到此处供前端访问
                        默认 ./data/exports/charts
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import uuid
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING
from urllib.error import URLError
from urllib.request import Request, urlopen

if TYPE_CHECKING:
    import pandas as pd

from .sandbox_types import SandboxExecutionRequest, SandboxExecutionResult, SandboxSettings

logger = logging.getLogger(__name__)

# 允许的输出文件扩展名（防止收集意外文件）
_ALLOWED_EXTS = {".html", ".png", ".svg", ".csv"}

# declare_chart / declare_table 生成的中间产物 CSV（由 host 端 _render_spec_items
# 读取并渲染成 HTML），不应作为最终 artifact 暴露给前端——前端会误把 .csv 当 png
# 走"下载静态图"分支，导致触发下载且 /api/charts/{x}.csv 返回 400。
import re as _re
_INTERMEDIATE_CSV_PATTERN = _re.compile(r"^(chart|table)_\d+_[a-f0-9]+\.csv$")


def _default_jobs_path() -> str:
    """根据平台选择合理的默认路径。"""
    if sys.platform == "win32":
        return "C:/srv/opsmind/jobs"
    return "/srv/opsmind/jobs"


def _default_charts_path() -> Path:
    """
    返回主应用 data/exports/charts 的绝对路径。
    以本文件位置（src/services/）为基准向上两级推导，
    用 resolve() 强制转为绝对路径，避免 cwd 影响。
    """
    return Path(__file__).resolve().parent.parent.parent / "data" / "exports" / "charts"


def _http_post(url: str, payload: dict, timeout: float) -> dict:
    """用标准库发送 JSON POST，避免引入额外依赖。"""
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = Request(
        url,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class LocalDockerSandboxProvider:
    """
    opsmind-sandbox HTTP 服务的客户端 Provider。

    执行链路：
      1. 生成 job_id，在 SANDBOX_JOBS_PATH/<job_id>/input/ 写入 data.csv
         （xlsx/xls 自动转换，保证 preamble 能读到）
      2. POST /execute → 沙箱服务在 Docker 容器中运行代码
      3. 把 output/ 里的图表文件复制到 CHARTS_PATH，生成 /api/charts/<file> URL
      4. 返回标准化的 SandboxExecutionResult
    """

    name = "local_docker"

    def submit(
        self,
        request: SandboxExecutionRequest,
        settings: SandboxSettings,
    ) -> SandboxExecutionResult:
        started_at = monotonic()

        sandbox_url = (settings.base_url or "http://localhost:8001").rstrip("/")
        jobs_base = Path(os.environ.get("SANDBOX_JOBS_PATH", _default_jobs_path()))
        charts_path = Path(os.environ.get("CHARTS_PATH") or _default_charts_path())
        job_id = str(uuid.uuid4())

        # ── Step 1：根据 workspace_mode 走不同的输入准备 ──────────────────────
        if request.workspace_mode:
            # workspace 模式：不准备 input/data.csv 快照，沙箱直接挂载
            # /srv/opsmind/sessions/{sid}/workspace 到容器的 /workspace。
            dest_csv = ""
        else:
            input_dir = jobs_base / job_id / "input"
            try:
                input_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                return self._err(started_at, "provider_error", f"无法创建任务目录: {exc}")

            dest_csv_path = input_dir / "data.csv"
            snapshot = Path(request.snapshot_path)

            if not snapshot.exists():
                return self._err(started_at, "missing_snapshot", f"数据快照不存在: {snapshot}")

            try:
                suffix = snapshot.suffix.lower()
                if suffix in (".xlsx", ".xls"):
                    import pandas as _pd
                    df = _pd.read_excel(snapshot)
                    df.to_csv(dest_csv_path, index=False, encoding="utf-8-sig")
                elif suffix == ".parquet":
                    import pandas as _pd
                    df = _pd.read_parquet(snapshot)
                    df.to_csv(dest_csv_path, index=False, encoding="utf-8-sig")
                elif suffix in (".csv", ".tsv", ".txt"):
                    shutil.copy2(snapshot, dest_csv_path)
                else:
                    # 未知格式：尝试 pandas 自动检测并转 CSV
                    import pandas as _pd
                    df = _pd.read_parquet(snapshot) if suffix == ".parquet" else _pd.read_csv(snapshot)
                    df.to_csv(dest_csv_path, index=False, encoding="utf-8-sig")
            except Exception as exc:
                return self._err(started_at, "provider_error", f"准备输入数据失败: {exc}")
            dest_csv = str(dest_csv_path)

        # ── Step 2：调用沙箱服务 ──────────────────────────────────────────────
        payload = {
            "job_id": job_id,
            "session_id": request.session_id or "",
            "code": request.code,
            "input_file_path": dest_csv,
            "workspace_mode": bool(request.workspace_mode),
        }
        http_timeout = float(request.timeout_seconds) + 10  # 留给网络往返的余量

        try:
            data = _http_post(f"{sandbox_url}/execute", payload, timeout=http_timeout)
        except URLError as exc:
            return self._err(started_at, "network", f"无法连接沙箱服务 {sandbox_url}: {exc}")
        except Exception as exc:
            return self._err(started_at, "network", str(exc))

        elapsed_ms = data.get("execution_time_ms", int((monotonic() - started_at) * 1000))

        if not data.get("success"):
            return SandboxExecutionResult(
                provider=self.name,
                status="error",
                success=False,
                execution_time_ms=elapsed_ms,
                stderr=data.get("stderr", ""),
                error_type=data.get("error_type", "runtime"),
                error_message=data.get("stderr", ""),
                metadata={
                    "job_id": job_id,
                    "available_columns": data.get("available_columns", []),
                },
            )

        # ── Step 3：收集产物 ─────────────────────────────────────────────────
        # workspace_mode：LLM 写的 parquet 都在 /workspace（host 端 sessions/...），
        # 不需要从 jobs/output 复制 chart 文件，纯粹拿 stdout/stderr 回流。
        if request.workspace_mode:
            logger.info(
                "[sandbox:local_docker] job=%s ok (workspace_mode), time=%dms",
                job_id[:8], elapsed_ms,
            )
            return SandboxExecutionResult(
                provider=self.name,
                status="success",
                success=True,
                execution_time_ms=elapsed_ms,
                stdout=data.get("stdout", ""),
                stderr=data.get("stderr", ""),
                metadata={"job_id": job_id, "workspace_mode": True},
            )

        artifacts, render_spec = self._collect_artifacts(
            sandbox_charts=data.get("charts", []),
            jobs_base=jobs_base,
            job_id=job_id,
            charts_path=charts_path,
        )

        logger.info(
            "[sandbox:local_docker] job=%s ok, charts=%d, render_spec=%d, time=%dms",
            job_id[:8],
            len(artifacts),
            len(render_spec),
            elapsed_ms,
        )

        return SandboxExecutionResult(
            provider=self.name,
            status="success",
            success=True,
            execution_time_ms=elapsed_ms,
            stdout=data.get("stdout", ""),
            artifacts=artifacts,
            metadata={"job_id": job_id, "render_spec": render_spec},
        )

    # ── 内部辅助 ─────────────────────────────────────────────────────────────

    def _collect_artifacts(
        self,
        sandbox_charts: list,
        jobs_base: Path,
        job_id: str,
        charts_path: Path,
    ) -> tuple:
        """
        收集沙箱 output/ 目录的产出，分两类处理：

        1. render_spec.json（由 declare_chart/declare_table 写入）
           → 读取 spec，把 CSV 数据文件复制到 charts_path，
             render_spec 列表回传给 agent 层做 host 端渲染。

        2. manifest.json（由 save_plotly 逃生通道写入）
           → 把 HTML 文件复制到 charts_path，直接作为 artifacts 返回。

        返回值：(artifacts, render_spec)
          artifacts   — save_plotly 输出的 HTML artifact 列表
          render_spec — declare_chart/declare_table 的 spec 列表（agent 层渲染）
        """
        try:
            charts_path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            logger.warning("[sandbox:local_docker] 无法创建 charts 目录: %s", exc)
            return [], []

        output_dir = jobs_base / job_id / "output"

        # ── 1. 读取 render_spec.json，复制 CSV 数据文件 ──────────────────────
        render_spec: list = []
        render_spec_path = output_dir / "render_spec.json"
        if render_spec_path.exists():
            try:
                render_spec = json.loads(render_spec_path.read_text(encoding="utf-8"))
                for item in render_spec:
                    data_file = item.get("data_file", "")
                    if not data_file:
                        continue
                    src = output_dir / data_file
                    if src.is_file():
                        try:
                            shutil.copy2(src, charts_path / data_file)
                        except OSError as exc:
                            logger.warning(
                                "[sandbox:local_docker] 复制数据文件失败 %s: %s",
                                data_file, exc,
                            )
            except Exception as exc:
                logger.warning("[sandbox:local_docker] 读取 render_spec.json 失败: %s", exc)

        # ── 2. 读取 manifest.json，复制 save_plotly 的 HTML 文件 ─────────────
        manifest_by_name: dict = {}
        manifest_path = output_dir / "manifest.json"
        if manifest_path.exists():
            try:
                entries = json.loads(manifest_path.read_text(encoding="utf-8"))
                for entry in entries:
                    if entry.get("filename"):
                        manifest_by_name[entry["filename"]] = entry
            except Exception as exc:
                logger.warning("[sandbox:local_docker] 读取 manifest.json 失败: %s", exc)

        # manifest 没有时退化到 sandbox_charts（老格式兼容）
        file_list = list(manifest_by_name) if manifest_by_name else [
            c.get("filename", "") for c in sandbox_charts if c.get("filename")
        ]

        artifacts = []
        for filename in file_list:
            if not filename or Path(filename).suffix.lower() not in _ALLOWED_EXTS:
                continue

            # 过滤 declare_chart/declare_table 的中间 CSV（host 端已用它们渲染成 HTML）
            if _INTERMEDIATE_CSV_PATTERN.match(filename):
                continue

            src_path = output_dir / filename
            if not src_path.is_file():
                logger.warning("[sandbox:local_docker] 输出文件不存在: %s", src_path)
                continue

            dst = charts_path / filename
            try:
                shutil.copy2(src_path, dst)
            except OSError as exc:
                logger.warning("[sandbox:local_docker] 复制图表失败 %s: %s", filename, exc)
                continue

            meta = manifest_by_name.get(filename, {})
            ext = Path(filename).suffix.lstrip(".")
            artifacts.append({
                "filename": filename,
                "url": f"/api/charts/{filename}",
                "type": ext,
                "chart_type": meta.get("chart_type") or ext,
                "title": meta.get("title", ""),
                "path": str(dst),
            })

        return artifacts, render_spec

    @staticmethod
    def _err(
        started_at: float,
        error_type: str,
        message: str,
    ) -> SandboxExecutionResult:
        logger.error("[sandbox:local_docker] %s: %s", error_type, message)
        return SandboxExecutionResult(
            provider="local_docker",
            status="error",
            success=False,
            execution_time_ms=int((monotonic() - started_at) * 1000),
            error_type=error_type,
            error_message=message,
        )
