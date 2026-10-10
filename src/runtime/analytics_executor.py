"""Add analytics operations without changing legacy/Harness query behavior."""
from src.services.analytics_store import AnalyticsError


class AnalyticsQueryExecutor:
    def __init__(self, delegate, workspace):
        self.delegate, self.workspace = delegate, workspace

    def prepare(self, request, context, emit):
        if request.analysis is not None:
            self.workspace.prepare(request, context)
        elif callable(getattr(self.delegate, 'prepare', None)):
            self.delegate.prepare(request, context, emit)

    def execute(self, request, context, emit):
        if request.analysis is None:
            return self.delegate.execute(request, context, emit)
        try:
            return self.workspace.execute(request, context, emit)
        except AnalyticsError as exc:
            return {'status': 'error', 'error': str(exc)}
        except Exception:
            return {'status': 'error', 'error': '分析未完成，请核对数据源、字段和口径'}

    def finalize(self, request, context, result, emit):
        if request.analysis is not None:
            self.workspace.finalize(request, context, result)
        elif callable(getattr(self.delegate, 'finalize', None)):
            self.delegate.finalize(request, context, result, emit)
