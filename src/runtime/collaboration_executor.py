"""Opt-in parent-run adapter; ordinary chat remains delegated."""
from src.services.analyst_contracts import WorkspaceError


class CollaborationQueryExecutor:
    def __init__(self, delegate, collaboration):
        self.delegate,self.collaboration=delegate,collaboration

    def preflight(self, request, snapshot):
        if request.collaboration is not None:
            self.collaboration.preflight(request,snapshot)

    def prepare(self, request, context, emit):
        if request.collaboration is not None:
            self.collaboration.prepare(request,context)
        elif callable(getattr(self.delegate,"prepare",None)):
            self.delegate.prepare(request,context,emit)

    def execute(self, request, context, emit):
        if request.collaboration is None:
            return self.delegate.execute(request,context,emit)
        try:
            return self.collaboration.execute(request,context,emit)
        except WorkspaceError as exc:
            return {"status":"error","error":str(exc)}
        except Exception:
            return {"status":"error","error":"协作未完成，请核对计划、模型配置与数据源"}

    def finalize(self, request, context, result, emit):
        if request.collaboration is not None:
            return self.collaboration.finalize(request,context,result)
        if callable(getattr(self.delegate,"finalize",None)):
            return self.delegate.finalize(request,context,result,emit)
        return None
