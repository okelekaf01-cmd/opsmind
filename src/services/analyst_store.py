"""Single-writer transactional project assets; no dependencies on chat history."""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .analyst_contracts import WorkspaceConflict, WorkspaceError, WorkspaceNotFound, encoded, fingerprint


def uid():
    return uuid.uuid4().hex


def now():
    return datetime.now(timezone.utc).isoformat()


ACTIVE = ("queued", "running", "finalizing")


class AnalystStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            # Preserve a consistent SQLite v1 copy before the additive upgrade.
            # Existing immutable result/chart files are never rewritten here.
            with sqlite3.connect(str(self.path),timeout=15) as previous:
                version=previous.execute("PRAGMA user_version").fetchone()[0]
                if version in (1,2):
                    backup=self.path.with_name(f"{self.path.stem}.v{version}-{uid()}.backup")
                    with sqlite3.connect(str(backup)) as destination:
                        previous.backup(destination)
        with self.connect() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] not in (0, 1, 2, 3):
                raise WorkspaceError("协作存储版本不兼容")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS queries(
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, owner_id TEXT NOT NULL,
                    revision INTEGER NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS query_revisions(
                    query_id TEXT NOT NULL REFERENCES queries(id), revision INTEGER NOT NULL,
                    definition TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(query_id,revision));
                CREATE TABLE IF NOT EXISTS query_proposals(
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, owner_id TEXT NOT NULL,
                    query_id TEXT, base_revision INTEGER, status TEXT NOT NULL,
                    content TEXT NOT NULL, applied_query_id TEXT, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS workspace_operations(
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, owner_id TEXT NOT NULL,
                    kind TEXT NOT NULL, target_id TEXT, revision INTEGER, request_key TEXT NOT NULL,
                    input TEXT NOT NULL, input_hash TEXT NOT NULL, status TEXT NOT NULL,
                    runtime_id TEXT, session_id TEXT, output TEXT, error TEXT,
                    created_at TEXT NOT NULL, finished_at TEXT,
                    UNIQUE(project_id,owner_id,request_key));
                CREATE UNIQUE INDEX IF NOT EXISTS active_workspace_target
                    ON workspace_operations(kind,target_id) WHERE target_id IS NOT NULL
                    AND kind IN ('query','chart') AND status IN ('queued','running','finalizing');
                CREATE TABLE IF NOT EXISTS result_snapshots(
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL,
                    operation_id TEXT NOT NULL UNIQUE REFERENCES workspace_operations(id),
                    metadata TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS charts(
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, owner_id TEXT NOT NULL,
                    revision INTEGER NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS chart_revisions(
                    chart_id TEXT NOT NULL REFERENCES charts(id), revision INTEGER NOT NULL,
                    definition TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(chart_id,revision));
                CREATE TABLE IF NOT EXISTS dashboards(
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, owner_id TEXT NOT NULL,
                    revision INTEGER NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS dashboard_revisions(
                    dashboard_id TEXT NOT NULL REFERENCES dashboards(id), revision INTEGER NOT NULL,
                    definition TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(dashboard_id,revision));
                CREATE TABLE IF NOT EXISTS dashboard_result_snapshots(
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL,
                    operation_id TEXT NOT NULL REFERENCES workspace_operations(id),
                    metadata TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS active_dashboard_target
                    ON workspace_operations(kind,target_id) WHERE kind='dashboard'
                    AND status IN ('queued','running','finalizing');
                CREATE TABLE IF NOT EXISTS workspace_conversations(
                    session_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, owner_id TEXT NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT '{}');
                CREATE TABLE IF NOT EXISTS workspace_drafts(
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, owner_id TEXT NOT NULL,
                    session_id TEXT NOT NULL, kind TEXT NOT NULL, revision INTEGER NOT NULL,
                    base TEXT, definition TEXT NOT NULL, parameters TEXT NOT NULL DEFAULT '{}',
                    author TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'editing', updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS collaboration_turns(
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, owner_id TEXT NOT NULL,
                    session_id TEXT NOT NULL, request_key TEXT NOT NULL, input_hash TEXT NOT NULL,
                    input TEXT NOT NULL, runtime_id TEXT, status TEXT NOT NULL, output TEXT,
                    error TEXT, delivery TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL,
                    UNIQUE(session_id,request_key));
                CREATE UNIQUE INDEX IF NOT EXISTS active_collaboration_session ON collaboration_turns(session_id)
                    WHERE status IN ('queued','running','finalizing');
                PRAGMA user_version=3;
            """)
            db.execute("UPDATE workspace_operations SET status='interrupted',error=?,finished_at=? "
                       "WHERE status IN ('queued','running','finalizing')", ("上次运行已中断，请手动重跑", now()))
            db.execute("UPDATE collaboration_turns SET status='interrupted',error=? "
                       "WHERE status IN ('queued','running','finalizing')",("上次协作已中断，请手动继续",))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(str(self.path), timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def decode(row):
        if row is None:
            raise WorkspaceNotFound("工作对象不存在")
        value = dict(row)
        for key in ("definition", "input", "output", "content", "metadata", "base", "parameters", "state"):
            if key in value and value[key] is not None:
                value[key] = json.loads(value[key])
        return value

    def _asset(self, db, kind, project_id, ident, revision=None):
        table, key, rev_table = self.tables(kind)
        head = db.execute(f"SELECT * FROM {table} WHERE id=? AND project_id=?", (ident, project_id)).fetchone()
        if head is None:
            raise WorkspaceNotFound("工作对象不存在")
        detail = db.execute(f"SELECT definition FROM {rev_table} WHERE {key}=? AND revision=?",
                            (ident, revision or head["revision"])).fetchone()
        if detail is None:
            raise WorkspaceNotFound("工作对象版本不存在")
        return {**dict(head), "revision": revision or head["revision"], "definition": json.loads(detail[0])}

    def asset(self, kind, project_id, ident, revision=None):
        with self.connect() as db:
            return self._asset(db, kind, project_id, ident, revision)

    def _save(self, db, kind, project_id, owner, definition, ident=None, expected=None, new_id=None):
        table, key, rev_table = self.tables(kind)
        if ident:
            previous = self._asset(db, kind, project_id, ident)
            if expected != previous["revision"]:
                raise WorkspaceConflict("版本已更新，请保留草稿后重新加载")
            revision = previous["revision"] + 1
            db.execute(f"UPDATE {table} SET revision=? WHERE id=?", (revision, ident))
        else:
            ident, revision = new_id or uid(), 1
            db.execute(f"INSERT INTO {table} VALUES (?,?,?,?,?)", (ident, project_id, owner, revision, now()))
        db.execute(f"INSERT INTO {rev_table} VALUES (?,?,?,?)", (ident, revision, encoded(definition), now()))
        return self._asset(db, kind, project_id, ident)

    def save(self, kind, project_id, owner, definition, ident=None, expected=None):
        with self.connect() as db:
            return self._save(db, kind, project_id, owner, definition, ident, expected)

    @staticmethod
    def tables(kind):
        try:
            return {"query":("queries","query_id","query_revisions"),
                    "chart":("charts","chart_id","chart_revisions"),
                    "dashboard":("dashboards","dashboard_id","dashboard_revisions")}[kind]
        except KeyError as exc:
            raise WorkspaceError("未知资产类型") from exc

    def overview(self, project_id):
        with self.connect() as db:
            return {"queries": [self._asset(db,"query",project_id,r[0]) for r in db.execute(
                        "SELECT id FROM queries WHERE project_id=? ORDER BY created_at DESC", (project_id,)).fetchall()],
                    "charts": [self._asset(db,"chart",project_id,r[0]) for r in db.execute(
                        "SELECT id FROM charts WHERE project_id=? ORDER BY created_at DESC", (project_id,)).fetchall()],
                    "dashboards": [self._asset(db,"dashboard",project_id,r[0]) for r in db.execute(
                        "SELECT id FROM dashboards WHERE project_id=? ORDER BY created_at DESC", (project_id,)).fetchall()],
                    "operations": [self.decode(r) for r in db.execute(
                        "SELECT * FROM workspace_operations WHERE project_id=? ORDER BY created_at DESC LIMIT 100", (project_id,)).fetchall()]}

    def reserve(self, project_id, owner, kind, target, revision, body, request_key):
        digest = fingerprint({"kind":kind,"target":target,"revision":revision,"input":body})
        with self.connect() as db:
            existing = db.execute("SELECT * FROM workspace_operations WHERE project_id=? AND owner_id=? AND request_key=?",
                                  (project_id,owner,request_key)).fetchone()
            if existing:
                if existing["input_hash"] != digest:
                    raise WorkspaceConflict("同一重试标识对应不同输入")
                return self.decode(existing), False
            ident = uid()
            try:
                db.execute("INSERT INTO workspace_operations(id,project_id,owner_id,kind,target_id,revision,request_key,"
                           "input,input_hash,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,'queued',?)",
                           (ident,project_id,owner,kind,target,revision,request_key,encoded(body),digest,now()))
            except sqlite3.IntegrityError as exc:
                raise WorkspaceConflict("该对象已有运行，请等待或取消") from exc
            return self.decode(db.execute("SELECT * FROM workspace_operations WHERE id=?",(ident,)).fetchone()), True

    def operation(self, project_id, ident):
        with self.connect() as db:
            return self.decode(db.execute("SELECT * FROM workspace_operations WHERE id=? AND project_id=?",(ident,project_id)).fetchone())

    def bind(self, project_id, ident, runtime_id, session_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM workspace_operations WHERE id=? AND project_id=?",(ident,project_id)).fetchone()
            if row is None or row["status"] not in ACTIVE or (row["runtime_id"] and row["runtime_id"] != runtime_id):
                raise WorkspaceConflict("运行状态已变化")
            db.execute("UPDATE workspace_operations SET runtime_id=?,session_id=?,status='running' WHERE id=?",(runtime_id,session_id,ident))

    def proposal(self, project_id, ident):
        with self.connect() as db:
            return self.decode(db.execute("SELECT * FROM query_proposals WHERE id=? AND project_id=?",(ident,project_id)).fetchone())

    def apply_proposal(self, project_id, owner, ident, expected):
        with self.connect() as db:
            proposal = self.decode(db.execute("SELECT * FROM query_proposals WHERE id=? AND project_id=?",(ident,project_id)).fetchone())
            if proposal["status"] != "ready" or expected != proposal["base_revision"]:
                raise WorkspaceConflict("提案不可应用，或基础版本已变化")
            asset = self._save(db,"query",project_id,owner,proposal["content"]["definition"],proposal["query_id"],expected)
            db.execute("UPDATE query_proposals SET status='applied',applied_query_id=? WHERE id=?",(asset["id"],ident))
            return asset

    def finish(self, project_id, ident, runtime_id, status, output=None, error=None):
        with self.connect() as db:
            op = self.decode(db.execute("SELECT * FROM workspace_operations WHERE id=? AND project_id=?",(ident,project_id)).fetchone())
            if op["status"] not in ACTIVE or (op["runtime_id"] and runtime_id != op["runtime_id"]):
                raise WorkspaceConflict("运行已终结或执行身份不匹配")
            if status in ("succeeded","waiting_input") and output:
                if op["kind"] == "query":
                    result = output["snapshot"]
                    db.execute("INSERT INTO result_snapshots VALUES(?,?,?,?,?)",(result["id"],project_id,ident,encoded(result),now()))
                elif op["kind"] == "proposal":
                    db.execute("INSERT INTO query_proposals VALUES(?,?,?,?,?,?,?,NULL,?)",
                        (output["proposal_id"],project_id,op["owner_id"],op["input"].get("query_id"),op["input"].get("base_revision"),
                         "waiting_input" if status=="waiting_input" else "ready",encoded(output),now()))
                elif op["kind"] == "dashboard":
                    for result in output["snapshots"]:
                        db.execute("INSERT INTO dashboard_result_snapshots VALUES(?,?,?,?,?)",
                            (result["id"],project_id,ident,encoded(result),now()))
            db.execute("UPDATE workspace_operations SET status=?,output=?,error=?,finished_at=? WHERE id=?",
                       (status,encoded(output) if output is not None else None,error,now(),ident))

    def snapshot(self, project_id, ident):
        with self.connect() as db:
            return self.decode(db.execute("SELECT * FROM result_snapshots WHERE id=? AND project_id=? "
                "UNION ALL SELECT * FROM dashboard_result_snapshots WHERE id=? AND project_id=?",
                (ident,project_id,ident,project_id)).fetchone())["metadata"]

    def latest_batch(self, project_id, ident):
        with self.connect() as db:
            self._asset(db,"dashboard",project_id,ident)
            row=db.execute("SELECT * FROM workspace_operations WHERE project_id=? AND target_id=? "
                "AND kind='dashboard' AND status='succeeded' ORDER BY created_at DESC LIMIT 1",(project_id,ident)).fetchone()
            return self.decode(row) if row else None

    def conversation(self, project_id, owner, session):
        with self.connect() as db:
            row=db.execute("SELECT * FROM workspace_conversations WHERE session_id=? AND project_id=? AND owner_id=?",
                           (session,project_id,owner)).fetchone()
            state=self.decode(row) if row else {"session_id":session,"project_id":project_id,"owner_id":owner,"revision":0,"state":{}}
            state["drafts"]=[self.decode(r) for r in db.execute(
                "SELECT * FROM workspace_drafts WHERE session_id=? AND project_id=? AND owner_id=? ORDER BY updated_at DESC LIMIT 30",
                (session,project_id,owner))]
            state["turns"]=[self.decode(r) for r in db.execute(
                "SELECT * FROM collaboration_turns WHERE session_id=? AND project_id=? AND owner_id=? ORDER BY created_at DESC LIMIT 30",
                (session,project_id,owner))]
            return state

    def turn(self, project_id, owner, session, ident):
        with self.connect() as db:
            return self.decode(db.execute("SELECT * FROM collaboration_turns WHERE id=? AND project_id=? AND owner_id=? AND session_id=?",
                (ident,project_id,owner,session)).fetchone())

    def reserve_turn(self, project_id, owner, session, body, key, runtime_id):
        digest=fingerprint(body)
        with self.connect() as db:
            existing=db.execute("SELECT * FROM collaboration_turns WHERE session_id=? AND request_key=?",
                                (session,key)).fetchone()
            if existing:
                value=self.decode(existing)
                if value["project_id"]!=project_id or value["owner_id"]!=owner:
                    raise WorkspaceNotFound("协作轮次不存在")
                if value["input_hash"]!=digest:
                    raise WorkspaceConflict("重试标识对应不同的协作输入")
                return value,False
            db.execute("INSERT OR IGNORE INTO workspace_conversations(session_id,project_id,owner_id) VALUES(?,?,?)",
                       (session,project_id,owner))
            row=db.execute("SELECT * FROM workspace_conversations WHERE session_id=? AND project_id=? AND owner_id=?",
                           (session,project_id,owner)).fetchone()
            if row is None:
                raise WorkspaceNotFound("协作会话不存在")
            if body["collaboration"]["expected_revision"]!=row["revision"]:
                raise WorkspaceConflict("协作状态已更新，请保留输入并重新加载")
            ident=uid()
            try:
                db.execute("INSERT INTO collaboration_turns(id,project_id,owner_id,session_id,request_key,input_hash,input,runtime_id,status,created_at) "
                    "VALUES(?,?,?,?,?,?,?,?,'running',?)",(ident,project_id,owner,session,key,digest,encoded(body),runtime_id,now()))
            except sqlite3.IntegrityError as exc:
                raise WorkspaceConflict("该对话已有活动协作轮") from exc
            return self.decode(db.execute("SELECT * FROM collaboration_turns WHERE id=?",(ident,)).fetchone()),True

    def draft(self, project_id, owner, ident):
        with self.connect() as db:
            return self.decode(db.execute("SELECT * FROM workspace_drafts WHERE id=? AND project_id=? AND owner_id=?",
                                         (ident,project_id,owner)).fetchone())

    def save_draft(self, project_id, owner, session, kind, definition, parameters, base=None, ident=None, expected=None):
        with self.connect() as db:
            if ident:
                previous=self.decode(db.execute("SELECT * FROM workspace_drafts WHERE id=? AND project_id=? AND owner_id=? AND session_id=?",
                    (ident,project_id,owner,session)).fetchone())
                if expected!=previous["revision"] or previous["status"]!="editing":
                    raise WorkspaceConflict("草稿已更新或已审阅，请保留修改后重新加载")
                if previous["kind"]!=kind or previous["base"]!=base:
                    raise WorkspaceConflict("不能改变当前草稿的对象或基础版本")
                db.execute("UPDATE workspace_drafts SET definition=?,parameters=?,revision=revision+1,author='analyst',updated_at=? WHERE id=?",
                    (encoded(definition),encoded(parameters),now(),ident))
            else:
                ident=uid()
                db.execute("INSERT INTO workspace_drafts VALUES(?,?,?,?,?,1,?,?,?,'analyst','editing',?)",
                    (ident,project_id,owner,session,kind,encoded(base) if base else None,encoded(definition),encoded(parameters),now()))
            return self.decode(db.execute("SELECT * FROM workspace_drafts WHERE id=?",(ident,)).fetchone())

    def finish_turn(self, project_id, owner, session, ident, runtime_id, status, staged=None, error=None):
        """One commit publishes AI assets, operations and conversation projection."""
        with self.connect() as db:
            turn=self.decode(db.execute("SELECT * FROM collaboration_turns WHERE id=? AND project_id=? AND owner_id=? AND session_id=?",
                                        (ident,project_id,owner,session)).fetchone())
            if turn["status"] not in ACTIVE or turn["runtime_id"]!=runtime_id:
                raise WorkspaceConflict("协作轮已终结或运行身份无效")
            if status in ("succeeded","waiting_input"):
                if not staged:
                    raise WorkspaceError("协作成果缺失")
                for guard in staged.get("draft_guards",[]):
                    row=db.execute("SELECT revision,status FROM workspace_drafts WHERE id=? AND project_id=? AND owner_id=? AND session_id=?",
                        (guard["id"],project_id,owner,session)).fetchone()
                    if row is None or row["revision"]!=guard["revision"] or row["status"]!="editing":
                        raise WorkspaceConflict("你已修改草稿，AI 候选未覆盖新内容，请基于新版本继续")
                for guard in staged.get("asset_guards",[]):
                    head=self._asset(db,guard["kind"],project_id,guard["id"])
                    if head["revision"]!=guard["revision"]:
                        raise WorkspaceConflict("工作台已保存新版本，AI 候选未覆盖，请重新继续")
                for asset in staged.get("assets",[]):
                    self._save(db,asset["kind"],project_id,owner,asset["definition"],
                        asset["id"] if asset["expected"] else None,asset["expected"],new_id=asset["id"])
                for operation in staged.get("operations",[]):
                    db.execute("INSERT INTO workspace_operations(id,project_id,owner_id,kind,target_id,revision,request_key,input,input_hash,status,"
                        "runtime_id,session_id,output,created_at,finished_at) VALUES(?,?,?,?,?,?,?,?,?,'succeeded',?,?,?,?,?)",
                        (operation["id"],project_id,owner,operation["kind"],operation["target_id"],operation["revision"],
                         f"collab:{ident}:{operation['id']}",encoded(operation.get("input",{})),fingerprint(operation.get("input",{})),
                         runtime_id,session,encoded(operation["output"]),now(),now()))
                    output=operation["output"]
                    if operation["kind"]=="query":
                        snapshot=output["snapshot"]
                        db.execute("INSERT INTO result_snapshots VALUES(?,?,?,?,?)",(snapshot["id"],project_id,operation["id"],encoded(snapshot),now()))
                    elif operation["kind"]=="dashboard":
                        for snapshot in output["snapshots"]:
                            db.execute("INSERT INTO dashboard_result_snapshots VALUES(?,?,?,?,?)",(snapshot["id"],project_id,operation["id"],encoded(snapshot),now()))
                for draft in staged.get("drafts",[]):
                    db.execute("INSERT INTO workspace_drafts VALUES(?,?,?,?,?,1,?,?,?,'ai','editing',?)",
                        (draft["id"],project_id,owner,session,draft["kind"],encoded(draft.get("base")) if draft.get("base") else None,
                         encoded(draft["definition"]),encoded(draft.get("parameters",{})),now()))
                for guard in staged.get("accepted_drafts",[]):
                    db.execute("UPDATE workspace_drafts SET status=?,base=COALESCE(?,base),updated_at=? WHERE id=?",
                               (guard.get("status","applied"),encoded(guard["base"]) if guard.get("base") else None,now(),guard["id"]))
                state=staged.get("state",{})
                db.execute("UPDATE workspace_conversations SET revision=revision+1,state=? WHERE session_id=? AND project_id=? AND owner_id=?",
                           (encoded(state),session,project_id,owner))
                output=staged["payload"]
            else:
                output=None
            db.execute("UPDATE collaboration_turns SET status=?,output=?,error=? WHERE id=?",
                       (status,encoded(output) if output is not None else None,error,ident))

    def mark_turn_delivery(self, ident):
        with self.connect() as db:
            db.execute("UPDATE collaboration_turns SET delivery='delivered' WHERE id=?",(ident,))
