import logging
import os
import threading
import time
from pathlib import Path

import docker
from docker.errors import APIError, NotFound

from job_store import (
    JOBS_BASE,
    create_job_dirs,
    get_available_columns,
    job_dir,
    read_result,
    read_stderr,
    read_stdout,
    update_meta_status,
    write_code,
    write_meta,
)
from cleanup import cleanup_job_dir_delayed

logger = logging.getLogger(__name__)

SANDBOX_IMAGE = os.environ.get("SANDBOX_IMAGE", "opsmind-sandbox-runner:latest")


def _docker_path(p: Path) -> str:
    """Convert Windows absolute path to Docker Desktop-compatible bind mount format.

    Docker Desktop on Windows rejects paths like C:\\srv\\... because the SDK
    strips the drive letter and passes \\srv\\... which is invalid.
    Using forward-slash format (C:/srv/...) avoids this issue.
    """
    s = str(p.resolve())
    return s.replace("\\", "/")
HOST_JOBS_PATH = os.environ.get("HOST_JOBS_PATH", "/srv/opsmind/jobs")
JOB_TIMEOUT_SECONDS = int(os.environ.get("JOB_TIMEOUT_SECONDS", "30"))
MAX_CONCURRENT_JOBS = int(os.environ.get("MAX_CONCURRENT_JOBS", "5"))

_running_jobs: set = set()
_jobs_lock = threading.Lock()

PREAMBLE = """\
# --- preamble injected by sandbox-service ---
import warnings
warnings.filterwarnings('ignore')
import pandas as pd
import numpy as np
import json as _json
import atexit as _atexit
import hashlib as _hl

import plotly.express as px
import plotly.graph_objects as go
from scipy import stats as _scipy_stats

OUTPUT_DIR = '/sandbox/output'
_render_spec = []   # declare_chart / declare_table 的声明队列
_manifest    = []   # save_plotly 逃生通道的输出队列


def declare_chart(df, chart_type, title='', **config):
    \"\"\"
    声明一个图表。
    将已聚合/计算好的 DataFrame 存为 CSV，由 host 端
    InteractiveChartGenerator 负责渲染为 Plotly HTML。

    chart_type  与 InteractiveChartGenerator.CHART_RENDER_SPEC 键名对齐，
                如 bar / line / pie / scatter / heatmap / boxplot 等。
    title       图表标题（字符串）。
    **config    列映射参数，与对应 create_*() 方法签名对齐，
                如 x_col="月份", y_col="销售额", agg_func="sum"。
    \"\"\"
    _idx  = len(_render_spec)
    _key  = _hl.md5(f"{chart_type}_{title}_{_idx}".encode()).hexdigest()[:8]
    _fname = f"chart_{_idx}_{_key}.csv"
    df.to_csv(f"{OUTPUT_DIR}/{_fname}", index=False, encoding='utf-8-sig')
    _render_spec.append({
        "type":       "chart",
        "chart_type": chart_type,
        "title":      title,
        "data_file":  _fname,
        "config":     {k: v for k, v in config.items() if v is not None},
    })
    print(f"[chart] {chart_type}: {title}")


def declare_table(df, table_type='sorted', title='', **config):
    \"\"\"
    声明一个表格。
    将已处理好的 DataFrame 存为 CSV，由 host 端渲染为 HTML 表格。

    table_type  描述性字符串，如 sorted / groupby / pivot /
                crosstab / correlation / basic_stats（仅作元数据）。
    title       表格标题。
    **config    可选列配置（元数据，供未来扩展）。
    \"\"\"
    _idx  = len(_render_spec)
    _key  = _hl.md5(f"{table_type}_{title}_{_idx}".encode()).hexdigest()[:8]
    _fname = f"table_{_idx}_{_key}.csv"
    df.to_csv(f"{OUTPUT_DIR}/{_fname}", index=False, encoding='utf-8-sig')
    _render_spec.append({
        "type":       "table",
        "table_type": table_type,
        "title":      title,
        "data_file":  _fname,
        "config":     {k: v for k, v in config.items() if v is not None},
    })
    print(f"[table] {table_type}: {title}")


def save_plotly(fig, filename, chart_type='custom', title=''):
    \"\"\"
    逃生通道：InteractiveChartGenerator 不支持的特殊图类型才用此函数。
    绝大多数情况应优先使用 declare_chart()。
    \"\"\"
    # 自动追加 .html 扩展名（否则 provider 端 _ALLOWED_EXTS 过滤后 chart 为空）
    if not filename.endswith(('.html', '.htm', '.png', '.svg', '.jpeg', '.jpg')):
        filename = f"{filename}.html"
    fig.update_layout(
        height=480,
        margin=dict(l=48, r=24, t=56, b=48),
        font=dict(family='Arial Unicode MS, Arial', size=12),
    )
    import plotly.io as _pio
    _pio.write_html(fig, f"{OUTPUT_DIR}/{filename}", include_plotlyjs='cdn', full_html=True)
    _manifest.append({"filename": filename, "chart_type": chart_type, "title": title})
    print(f"[chart:custom] {chart_type}: {title}")


def ttest_groups(df, group_col, value_col, group_a, group_b):
    \"\"\"独立样本 t 检验：比较两组在数值指标上的均值差异是否显著。
    返回 {test, statistic, p_value, significant, mean_a, mean_b}。\"\"\"
    a = df[df[group_col] == group_a][value_col].dropna()
    b = df[df[group_col] == group_b][value_col].dropna()
    stat, p = _scipy_stats.ttest_ind(a, b)
    return {"test": "independent t-test", "statistic": float(stat), "p_value": float(p),
            "significant": bool(p < 0.05), "mean_a": float(a.mean()), "mean_b": float(b.mean()),
            "n_a": len(a), "n_b": len(b)}


def anova_test(df, group_col, value_col):
    \"\"\"单因素 ANOVA：检验多个组在数值指标上的均值是否存在显著差异。
    返回 {test, statistic, p_value, significant, group_means}。\"\"\"
    groups = [g[value_col].dropna().values for _, g in df.groupby(group_col)]
    stat, p = _scipy_stats.f_oneway(*groups)
    means = {str(k): float(g[value_col].mean()) for k, g in df.groupby(group_col)}
    return {"test": "one-way ANOVA", "statistic": float(stat), "p_value": float(p),
            "significant": bool(p < 0.05), "group_means": means}


def chi2_test(df, col1, col2):
    \"\"\"卡方独立性检验：判断两个分类变量是否相关。
    返回 {test, statistic, p_value, dof, significant}。\"\"\"
    table = pd.crosstab(df[col1], df[col2])
    stat, p, dof, _ = _scipy_stats.chi2_contingency(table)
    return {"test": "chi-square independence", "statistic": float(stat), "p_value": float(p),
            "dof": int(dof), "significant": bool(p < 0.05)}


def correlation_test(df, col1, col2, method='pearson'):
    \"\"\"相关性检验：计算两个数值列的相关性及显著性。
    method: 'pearson' | 'spearman'。
    返回 {test, coefficient, p_value, significant}。\"\"\"
    a = df[col1].dropna()
    b = df[col2].dropna()
    idx = a.index.intersection(b.index)
    if method == 'pearson':
        r, p = _scipy_stats.pearsonr(a[idx], b[idx])
    else:
        r, p = _scipy_stats.spearmanr(a[idx], b[idx])
    return {"test": f"{method} correlation", "coefficient": float(r), "p_value": float(p),
            "significant": bool(p < 0.05), "n": len(idx)}


def proportion_ztest(count_a, nobs_a, count_b, nobs_b):
    \"\"\"两样本比例 Z 检验：比较两组的转化率/比率是否显著不同。
    返回 {test, statistic, p_value, significant, rate_a, rate_b}。\"\"\"
    from statsmodels.stats.proportion import proportions_ztest
    stat, p = proportions_ztest([count_a, count_b], [nobs_a, nobs_b])
    return {"test": "two-sample proportion z-test", "statistic": float(stat), "p_value": float(p),
            "significant": bool(p < 0.05), "rate_a": count_a / nobs_a, "rate_b": count_b / nobs_b}


def _write_specs():
    if _render_spec:
        with open(f"{OUTPUT_DIR}/render_spec.json", "w", encoding="utf-8") as _f:
            _json.dump(_render_spec, _f, ensure_ascii=False)
    if _manifest:
        with open(f"{OUTPUT_DIR}/manifest.json", "w", encoding="utf-8") as _f:
            _json.dump(_manifest, _f, ensure_ascii=False)

_atexit.register(_write_specs)

_input_file = '/sandbox/input/data.csv'
if _input_file.endswith('.csv'):
    df = pd.read_csv(_input_file)
else:
    df = pd.read_excel(_input_file)
# --- end preamble ---
"""


def get_running_jobs_count() -> int:
    with _jobs_lock:
        return len(_running_jobs)


def execute_job(job_id: str, session_id: str, code: str, input_file_path: str) -> dict:
    start_time = time.time()

    with _jobs_lock:
        if len(_running_jobs) >= MAX_CONCURRENT_JOBS:
            return {
                "success": False,
                "job_id": job_id,
                "error_type": "concurrent",
                "stderr": f"Max concurrent jobs ({MAX_CONCURRENT_JOBS}) reached",
                "execution_time_ms": 0,
            }
        _running_jobs.add(job_id)

    try:
        return _run(job_id, session_id, code, input_file_path, start_time)
    finally:
        with _jobs_lock:
            _running_jobs.discard(job_id)


def _run(job_id: str, session_id: str, code: str, input_file_path: str, start_time: float) -> dict:
    create_job_dirs(job_id)
    write_meta(job_id, session_id, status="running")
    write_code(job_id, PREAMBLE, code)

    # When sandbox-service runs inside Docker, volume mounts must reference
    # the HOST path (since we're talking to the host Docker daemon via socket).
    host_job_dir = Path(HOST_JOBS_PATH) / job_id

    client = docker.from_env()
    container = None
    timed_out = False

    try:
        container = client.containers.run(
            image=SANDBOX_IMAGE,
            name=f"opsmind-job-{job_id}",
            command=["bash", "/sandbox/runner.sh"],
            labels={
                "opsmind.job": "true",
                "opsmind.job_id": job_id,
                "opsmind.session_id": session_id,
            },
            network_mode="none",
            mem_limit="512m",
            memswap_limit="512m",
            nano_cpus=int(0.5 * 1e9),
            pids_limit=64,
            read_only=True,
            tmpfs={"/tmp": "size=50m"},
            volumes={
                _docker_path(host_job_dir / "input"): {"bind": "/sandbox/input", "mode": "ro"},
                _docker_path(host_job_dir / "output"): {"bind": "/sandbox/output", "mode": "rw"},
                _docker_path(host_job_dir / "code.py"): {"bind": "/sandbox/code.py", "mode": "ro"},
            },
            detach=True,
        )

        try:
            container.wait(timeout=JOB_TIMEOUT_SECONDS)
        except Exception:
            timed_out = True
            try:
                container.kill()
            except Exception:
                pass

    except APIError as e:
        elapsed = _elapsed(start_time)
        update_meta_status(job_id, "failed")
        cleanup_job_dir_delayed(job_id)
        return {
            "success": False,
            "job_id": job_id,
            "error_type": "container",
            "stderr": str(e),
            "execution_time_ms": elapsed,
        }

    finally:
        if container is not None:
            try:
                container.remove(force=True)
            except NotFound:
                pass
            except Exception as e:
                logger.warning(f"Could not remove container for job {job_id}: {e}")

    elapsed = _elapsed(start_time)

    if timed_out:
        update_meta_status(job_id, "timeout")
        cleanup_job_dir_delayed(job_id)
        return {
            "success": False,
            "job_id": job_id,
            "error_type": "timeout",
            "stderr": f"Execution exceeded {JOB_TIMEOUT_SECONDS}s timeout",
            "execution_time_ms": elapsed,
        }

    result = read_result(job_id)
    stdout = read_stdout(job_id)
    stderr = read_stderr(job_id)

    if result is None:
        update_meta_status(job_id, "failed")
        cleanup_job_dir_delayed(job_id)
        return {
            "success": False,
            "job_id": job_id,
            "error_type": "container",
            "stderr": stderr or "Container exited without writing result.json",
            "execution_time_ms": elapsed,
        }

    exit_code = result.get("exit_code", 1)
    output_files = result.get("output_files", [])

    if exit_code != 0:
        update_meta_status(job_id, "failed")
        columns = get_available_columns(input_file_path)
        cleanup_job_dir_delayed(job_id)
        response = {
            "success": False,
            "job_id": job_id,
            "error_type": "runtime",
            "stderr": stderr,
            "execution_time_ms": elapsed,
        }
        if columns:
            response["available_columns"] = columns
        return response

    # Map container output paths back to host paths
    charts = []
    for f in output_files:
        filename = Path(f).name
        ext = Path(f).suffix.lstrip(".")
        relative = Path(f).relative_to("/sandbox")
        host_path = str(host_job_dir / relative)
        charts.append({"filename": filename, "path": host_path, "type": ext})

    update_meta_status(job_id, "done")
    cleanup_job_dir_delayed(job_id)

    return {
        "success": True,
        "job_id": job_id,
        "charts": charts,
        "stdout": stdout,
        "execution_time_ms": elapsed,
    }


def _elapsed(start_time: float) -> int:
    return int((time.time() - start_time) * 1000)
