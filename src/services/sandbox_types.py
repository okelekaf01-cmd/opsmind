from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class SandboxSettings:
    enabled: bool = True
    mode: str = "off"
    provider: str = "mock"
    allow_data_egress: bool = False
    timeout_seconds: int = 90
    region: str = ""
    base_url: str = ""
    access_key: str = ""
    secret_key: str = ""
    template_id: str = ""

    @classmethod
    def from_env(cls) -> "SandboxSettings":
        mode = (os.getenv("SANDBOX_MODE", "off") or "off").strip().lower()
        provider = (os.getenv("SANDBOX_PROVIDER", "mock") or "mock").strip().lower()
        try:
            timeout_seconds = max(1, int(os.getenv("SANDBOX_TIMEOUT_SECONDS", "90")))
        except ValueError:
            timeout_seconds = 90
        return cls(
            enabled=_env_flag("SANDBOX_ENABLED", False),
            mode=mode,
            provider=provider,
            allow_data_egress=_env_flag("SANDBOX_ALLOW_DATA_EGRESS", False),
            timeout_seconds=timeout_seconds,
            region=(os.getenv("SANDBOX_REGION", "") or "").strip(),
            base_url=(os.getenv("SANDBOX_BASE_URL", "") or "").strip(),
            access_key=(os.getenv("SANDBOX_ACCESS_KEY", "") or "").strip(),
            secret_key=(os.getenv("SANDBOX_SECRET_KEY", "") or "").strip(),
            template_id=(os.getenv("SANDBOX_TEMPLATE_ID", "") or "").strip(),
        )


@dataclass
class SandboxExecutionRequest:
    query: str
    code: str
    snapshot_path: str
    session_id: Optional[str] = None
    timeout_seconds: int = 90
    metadata: Dict[str, Any] = field(default_factory=dict)
    # 新链路：True 表示走 workspace 模式（挂载 session workspace，跳过 input 快照）
    workspace_mode: bool = False


@dataclass
class SandboxExecutionResult:
    provider: str
    status: str
    success: bool
    execution_time_ms: int = 0
    stdout: str = ""
    stderr: str = ""
    error_type: Optional[str] = None
    error_message: Optional[str] = None
    artifacts: List[Dict[str, Any]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "status": self.status,
            "success": self.success,
            "execution_time_ms": self.execution_time_ms,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "error_type": self.error_type,
            "error_message": self.error_message,
            "artifacts": list(self.artifacts),
            "metadata": dict(self.metadata),
        }


class SandboxProvider(Protocol):
    name: str

    def submit(
        self,
        request: SandboxExecutionRequest,
        settings: SandboxSettings,
    ) -> SandboxExecutionResult:
        ...
