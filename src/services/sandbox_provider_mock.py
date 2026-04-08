from __future__ import annotations

from pathlib import Path
from time import monotonic

import pandas as pd

from .sandbox_types import SandboxExecutionRequest, SandboxExecutionResult, SandboxSettings


class MockSandboxProvider:
    name = "mock"

    def submit(
        self,
        request: SandboxExecutionRequest,
        settings: SandboxSettings,
    ) -> SandboxExecutionResult:
        started_at = monotonic()
        snapshot_path = Path(request.snapshot_path)
        if not snapshot_path.exists():
            return SandboxExecutionResult(
                provider=self.name,
                status="error",
                success=False,
                execution_time_ms=int((monotonic() - started_at) * 1000),
                error_type="missing_snapshot",
                error_message=f"snapshot not found: {snapshot_path}",
            )

        if not str(request.code or "").strip():
            return SandboxExecutionResult(
                provider=self.name,
                status="error",
                success=False,
                execution_time_ms=int((monotonic() - started_at) * 1000),
                error_type="empty_code",
                error_message="sandbox code is empty",
            )

        rows = request.metadata.get("snapshot_rows")
        columns = request.metadata.get("snapshot_columns")
        if rows is None or columns is None:
            df = pd.read_csv(snapshot_path)
            rows = len(df)
            columns = len(df.columns)

        stdout = (
            "[mock sandbox] accepted request\n"
            f"rows={rows}, columns={columns}\n"
            f"code_chars={len(request.code)}"
        )
        return SandboxExecutionResult(
            provider=self.name,
            status="success",
            success=True,
            execution_time_ms=int((monotonic() - started_at) * 1000),
            stdout=stdout,
            metadata={
                "snapshot_path": str(snapshot_path),
                "snapshot_rows": rows,
                "snapshot_columns": columns,
            },
        )
