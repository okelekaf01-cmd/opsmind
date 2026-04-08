from __future__ import annotations

from time import monotonic

from .sandbox_types import SandboxExecutionRequest, SandboxExecutionResult, SandboxSettings


class VolcengineSandboxProvider:
    name = "volcengine"
    _REQUIRED_FIELDS = (
        "base_url",
        "region",
        "access_key",
        "secret_key",
        "template_id",
    )

    def _missing_fields(self, settings: SandboxSettings) -> list[str]:
        missing = []
        for field_name in self._REQUIRED_FIELDS:
            if not getattr(settings, field_name):
                missing.append(field_name)
        return missing

    def submit(
        self,
        request: SandboxExecutionRequest,
        settings: SandboxSettings,
    ) -> SandboxExecutionResult:
        started_at = monotonic()
        if not settings.allow_data_egress:
            return SandboxExecutionResult(
                provider=self.name,
                status="skipped",
                success=False,
                execution_time_ms=int((monotonic() - started_at) * 1000),
                error_type="data_egress_disabled",
                error_message="sandbox data egress is disabled",
            )

        missing = self._missing_fields(settings)
        if missing:
            return SandboxExecutionResult(
                provider=self.name,
                status="skipped",
                success=False,
                execution_time_ms=int((monotonic() - started_at) * 1000),
                error_type="not_configured",
                error_message="volcengine sandbox provider is not fully configured",
                metadata={"missing_fields": missing},
            )

        # Phase 1 仅预留火山 provider 接口位；真正 API 对接待供应商方案确定后补齐。
        return SandboxExecutionResult(
            provider=self.name,
            status="skipped",
            success=False,
            execution_time_ms=int((monotonic() - started_at) * 1000),
            error_type="not_implemented",
            error_message="volcengine sandbox provider scaffolded for phase 1, API integration pending",
            metadata={
                "base_url": settings.base_url,
                "region": settings.region,
                "template_id": settings.template_id,
                "snapshot_path": request.snapshot_path,
            },
        )
