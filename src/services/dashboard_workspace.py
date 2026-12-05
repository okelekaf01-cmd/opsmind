"""Version-pinned dashboard composition and atomic manual refresh batches."""
from __future__ import annotations

from .analyst_contracts import DashboardDraft, Parameter, WorkspaceError, bind_values, fingerprint, safe_id
from .analyst_store import now


class DashboardWorkspace:
    def __init__(self, workspace):
        self.workspace = workspace

    def save(self, project_id, user, body, ident=None, expected=None):
        work = self.workspace
        work.authorize(project_id,user)
        definition = self.definition(project_id,user,body)
        return work.store.save("dashboard",project_id,user,definition,ident,expected)

    def definition(self, project_id, user, body, *, resolve=None):
        work = self.workspace
        resolve = resolve or (lambda kind, ident, revision: work.asset(kind,project_id,user,ident,revision))
        draft = DashboardDraft.model_validate(body)
        public = {p.name:p for p in draft.parameters}
        used = set()
        for card in draft.cards:
            chart = resolve("chart",card.chart_id,card.chart_revision)["definition"]
            query = resolve("query",chart["query_id"],chart["query_revision"])["definition"]
            parameters = work.draft(query).parameters
            if set(card.parameter_mapping) != {p.name for p in parameters}:
                raise WorkspaceError("每个查询参数都需要显式映射到公共参数")
            for parameter in parameters:
                name = card.parameter_mapping[parameter.name]
                declaration = public.get(name)
                if declaration is None or declaration.kind != parameter.kind:
                    raise WorkspaceError("公共参数映射缺失或类型不匹配")
                if parameter.kind == "enum" and not set(declaration.choices).issubset(parameter.choices):
                    raise WorkspaceError("公共枚举的允许值超出查询范围")
                used.add(name)
        if used != set(public):
            raise WorkspaceError("存在没有映射到卡片的公共参数")
        return {**draft.model_dump(),"schema_version":1}

    def freeze(self, project_id, user, asset, values):
        """Resolve only immutable references; later head changes cannot alter this batch."""
        work = self.workspace
        definition = asset["definition"]
        # Reuse the exact parameter value contract used by standalone queries.
        parameters = bind_values([Parameter.model_validate(p) for p in definition["parameters"]],values)
        cards=[]
        for card in definition["cards"]:
            chart = work.asset("chart",project_id,user,card["chart_id"],card["chart_revision"])
            query = work.asset("query",project_id,user,chart["definition"]["query_id"],chart["definition"]["query_revision"])
            bound = work.draft(query["definition"]).bind({name:parameters[public] for name,public in card["parameter_mapping"].items()})
            cards.append({**card,"chart":chart,"query":query,"parameters":bound})
        return {"parameters":parameters,"cards":cards,"columns":definition["columns"],"name":definition["name"]}

    def recommend_layout(self, project_id, user, chart_refs):
        if not chart_refs or len(chart_refs)>8:
            raise WorkspaceError("请选择 1 至 8 张图表")
        cards=[]
        for ref in chart_refs:
            chart=self.workspace.asset("chart",project_id,user,ref["chart_id"],ref["chart_revision"])
            cards.append({**ref,"span":2 if chart["definition"]["spec"]["kind"]=="table" else 1})
        # Preserve analyst ordering. Only suggest column count and spans.
        return {"columns":1 if len(cards)==1 else 2,"cards":cards,
                "reason":"表格使用整行方便核对；对比图并排，便于在相同视线中比较。顺序保持你的选择。"}

    def execute(self, op, project_id, user, token, emit):
        work=self.workspace
        cached, snapshots, cards = {}, [], []
        for frozen in op["input"]["cards"]:
            name=frozen["chart"]["definition"]["name"]
            try:
                if token.is_set():
                    raise WorkspaceError("看板刷新已取消")
                emit("status",{"message":f"刷新看板卡片：{name}"})
                key=fingerprint({"query":frozen["query"]["id"],"revision":frozen["query"]["revision"],"parameters":frozen["parameters"]})
                if key not in cached:
                    query_op={**op,"target_id":frozen["query"]["id"],"revision":frozen["query"]["revision"],
                              "input":{"parameters":frozen["parameters"]}}
                    staged=work.execute_query(query_op,project_id,user,token,emit)
                    snapshot=staged["snapshot"]
                    if snapshot["completeness"]!="complete":
                        raise WorkspaceError("查询仅返回截断预览，请先聚合或缩小范围")
                    cached[key]=snapshot
                    snapshots.append(snapshot)
                snapshot=cached[key]
                result={**snapshot,"rows":work.snapshot_rows(snapshot)}
                old_chart=frozen["chart"]["definition"]
                if old_chart["field_fingerprint"] != fingerprint({"columns":snapshot["columns"],"types":snapshot["types"]}):
                    original=work.store.snapshot(project_id,old_chart["result_id"])
                    if snapshot["row_count"] != 0 or snapshot["columns"] != original["columns"]:
                        raise WorkspaceError("结果字段已变化，需要重新绑定图表")
                rendered=work.render_snapshot(old_chart,result)
                cards.append({"id":frozen["id"],"name":name,"status":"succeeded","span":frozen["span"],
                    "kind":old_chart["spec"]["kind"],"row_count":snapshot["row_count"],
                    "chart_id":frozen["chart_id"],"chart_revision":frozen["chart_revision"],
                    "query_id":snapshot["query_id"],"query_revision":snapshot["query_revision"],
                    "queried_at":snapshot["queried_at"],**rendered})
            except Exception as exc:
                error=str(exc) if isinstance(exc,WorkspaceError) else "卡片未完成，请检查查询、结果与存储"
                failed=[{"id":c["id"],"name":c["name"],"status":"unpublished"} for c in cards]
                failed.append({"id":frozen["id"],"name":name,"status":"failed","error":error})
                return {"status":"error","error":f"{name}：{error}；保留上次完整成功批次",
                        "workspace_failure":{"cards":failed}}
        return {"status":"success","response":"看板批次已完成","workspace_staged":{
            "batch_id":op["id"],"dashboard_id":op["target_id"],"dashboard_revision":op["revision"],
            "name":op["input"]["name"],"columns":op["input"]["columns"],"parameters":op["input"]["parameters"],
            "cards":cards,"snapshots":snapshots,"completed_at":now()}}

    def latest(self, project_id, user, ident):
        self.workspace.authorize(project_id,user)
        return self.workspace.store.latest_batch(project_id,safe_id(ident))

    def rendered(self, project_id, user, operation_id, card_id):
        op=self.workspace.operation(project_id,user,operation_id)
        if op["kind"]!="dashboard" or op["status"]!="succeeded":
            raise WorkspaceError("看板批次尚未成功发布")
        safe_id(card_id)
        card=next((c for c in op["output"]["cards"] if c["id"]==card_id),None)
        if card is None:
            from .analyst_contracts import WorkspaceNotFound
            raise WorkspaceNotFound("看板卡片不存在")
        return self.workspace.verified_artifact(card)
