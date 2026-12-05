"""Adapter for independently executable project work, without chat side effects."""
from src.runtime.query_runtime import QueryOutcome
from src.services.analyst_contracts import WorkspaceError


class WorkspaceQueryExecutor:
    def __init__(self, delegate, workspace):
        self.delegate, self.workspace = delegate, workspace

    def prepare(self, request, context, emit):
        if request.workspace is not None:
            self.workspace.prepare(request,context)
        elif callable(getattr(self.delegate,"prepare",None)):
            self.delegate.prepare(request,context,emit)

    def execute(self, request, context, emit):
        if request.workspace is None:
            return self.delegate.execute(request,context,emit)
        try:
            return self.workspace.execute(request,context,emit)
        except WorkspaceError as exc:
            return {"status":"error","error":str(exc)}
        except Exception:
            # Driver/model/filesystem exceptions may contain private connection details.
            return {"status":"error","error":"工作动作未完成，请核对模型配置、SQL、参数与数据源"}

    def finalize(self, request, context, result, emit):
        if request.workspace is not None:
            return self.workspace.finalize(request,context,result)
        if callable(getattr(self.delegate,"finalize",None)):
            return self.delegate.finalize(request,context,result,emit)
        return None
