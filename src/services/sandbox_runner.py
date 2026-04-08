from __future__ import annotations

import logging
from time import monotonic
from typing import Dict, Optional, Type

from .sandbox_provider_local_docker import LocalDockerSandboxProvider
from .sandbox_provider_mock import MockSandboxProvider
from .sandbox_provider_volcengine import VolcengineSandboxProvider
from .sandbox_types import (
    SandboxExecutionRequest,
    SandboxExecutionResult,
    SandboxProvider,
    SandboxSettings,
)

logger = logging.getLogger(__name__)


class SandboxRunner:
    _PROVIDERS: Dict[str, Type[SandboxProvider]] = {
        "mock": MockSandboxProvider,
        "local_docker": LocalDockerSandboxProvider,
        "volcengine": VolcengineSandboxProvider,
    }

    def __init__(
        self,
        settings: Optional[SandboxSettings] = None,
        provider: Optional[SandboxProvider] = None,
    ) -> None:
        self.settings = settings or SandboxSettings.from_env()
        self.provider = provider

    def _resolve_provider(self) -> SandboxProvider:
        if self.provider is not None:
            return self.provider

        provider_name = (self.settings.provider or "mock").strip().lower()
        provider_cls = self._PROVIDERS.get(provider_name)
        if provider_cls is None:
            raise ValueError(f"unsupported sandbox provider: {provider_name}")
        return provider_cls()

    def run(self, request: SandboxExecutionRequest) -> SandboxExecutionResult:
        started_at = monotonic()
        if not self.settings.enabled or self.settings.mode == "off":
            return SandboxExecutionResult(
                provider=self.settings.provider or "mock",
                status="skipped",
                success=False,
                execution_time_ms=int((monotonic() - started_at) * 1000),
                error_type="disabled",
                error_message="sandbox is disabled",
            )

        provider = self._resolve_provider()
        try:
            return provider.submit(request, self.settings)
        except Exception as exc:
            logger.error("[sandbox] provider execution failed", exc_info=True)
            return SandboxExecutionResult(
                provider=getattr(provider, "name", self.settings.provider or "unknown"),
                status="error",
                success=False,
                execution_time_ms=int((monotonic() - started_at) * 1000),
                error_type="provider_error",
                error_message=str(exc),
            )
