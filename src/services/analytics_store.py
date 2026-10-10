"""Versioned analytics state; deliberately separate from legacy app schemas."""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AnalyticsError(ValueError):
    pass


class AnalyticsNotFound(AnalyticsError):
    pass


class AnalyticsStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise AnalyticsError("分析存储版本不兼容")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS dashboards (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, owner_id TEXT NOT NULL,
                    revision INTEGER NOT NULL, latest_successful TEXT, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS dashboard_revisions (
                    dashboard_id TEXT NOT NULL, revision INTEGER NOT NULL, definition TEXT NOT NULL,
                    confirmed_at TEXT, PRIMARY KEY(dashboard_id, revision));
                CREATE TABLE IF NOT EXISTS analytics_runs (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, owner_id TEXT NOT NULL,
                    dashboard_id TEXT NOT NULL, revision INTEGER NOT NULL, operation TEXT NOT NULL,
                    parameters TEXT NOT NULL, parent_id TEXT, runtime_id TEXT, session_id TEXT,
                    status TEXT NOT NULL, result TEXT, error TEXT, created_at TEXT NOT NULL,
                    finished_at TEXT);
                CREATE INDEX IF NOT EXISTS analytics_runs_project ON analytics_runs(project_id, created_at);
                CREATE TABLE IF NOT EXISTS analysis_playbooks (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, owner_id TEXT NOT NULL,
                    dashboard_id TEXT NOT NULL, revision INTEGER NOT NULL, name TEXT NOT NULL,
                    parent_id TEXT NOT NULL, created_at TEXT NOT NULL);
                PRAGMA user_version=1;
            """)
            # A single Runtime owns this store. Never replay an unknown old operation.
            db.execute("UPDATE analytics_runs SET status='interrupted', error=?, finished_at=? "
                       "WHERE status IN ('pending','running','finalizing')", ("上次运行已中断，请重新运行", now()))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(str(self.path), timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def decode(row):
        if row is None:
            raise AnalyticsNotFound("分析对象不存在")
        value = dict(row)
        for key in ('definition', 'parameters', 'result'):
            if key in value and value[key] is not None:
                value[key] = json.loads(value[key])
        return value

    def dashboard(self, project_id, dashboard_id, revision=None):
        with self.connect() as db:
            head = db.execute("SELECT * FROM dashboards WHERE id=? AND project_id=?", (dashboard_id, project_id)).fetchone()
            if head is None:
                raise AnalyticsNotFound("看板不存在")
            selected = revision or head['revision']
            detail = self.decode(db.execute("SELECT * FROM dashboard_revisions WHERE dashboard_id=? AND revision=?",
                                           (dashboard_id, selected)).fetchone())
            return {**dict(head), **detail, 'id': dashboard_id}

    def save_dashboard(self, project_id, owner_id, definition, dashboard_id=None, expected_revision=None):
        dashboard_id = dashboard_id or str(uuid.uuid4())
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            head = db.execute("SELECT * FROM dashboards WHERE id=? AND project_id=?", (dashboard_id, project_id)).fetchone()
            if head:
                if expected_revision != head['revision']:
                    raise AnalyticsError("看板版本已变化，请重新打开后编辑")
                revision = head['revision'] + 1
                db.execute("UPDATE dashboards SET revision=? WHERE id=?", (revision, dashboard_id))
            else:
                if expected_revision is not None:
                    raise AnalyticsError("看板不存在")
                revision = 1
                db.execute("INSERT INTO dashboards VALUES (?,?,?,?,NULL,?)", (dashboard_id, project_id, owner_id, revision, now()))
            db.execute("INSERT INTO dashboard_revisions VALUES (?,?,?,NULL)",
                       (dashboard_id, revision, json.dumps(definition, ensure_ascii=False)))
        return self.dashboard(project_id, dashboard_id)

    def confirm(self, project_id, dashboard_id, revision):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            head = db.execute("SELECT revision FROM dashboards WHERE id=? AND project_id=?", (dashboard_id, project_id)).fetchone()
            if head is None or head['revision'] != revision:
                raise AnalyticsError("看板版本已变化，请重新确认口径")
            db.execute("UPDATE dashboard_revisions SET confirmed_at=COALESCE(confirmed_at,?) WHERE dashboard_id=? AND revision=?",
                       (now(), dashboard_id, revision))
        return self.dashboard(project_id, dashboard_id)

    def reserve(self, project_id, owner_id, dashboard_id, revision, operation, parameters, parent_id=None):
        ident = str(uuid.uuid4())
        with self.connect() as db:
            db.execute("INSERT INTO analytics_runs(id,project_id,owner_id,dashboard_id,revision,operation,parameters,parent_id,status,created_at) "
                       "VALUES (?,?,?,?,?,?,?,?,?,?)", (ident, project_id, owner_id, dashboard_id, revision, operation,
                       json.dumps(parameters, ensure_ascii=False), parent_id, 'pending', now()))
        return self.run(project_id, ident)

    def run(self, project_id, ident):
        with self.connect() as db:
            return self.decode(db.execute("SELECT * FROM analytics_runs WHERE id=? AND project_id=?", (ident, project_id)).fetchone())

    def bind(self, project_id, ident, runtime_id, session_id):
        with self.connect() as db:
            db.execute("UPDATE analytics_runs SET runtime_id=?,session_id=?,status='running' WHERE id=? AND project_id=? AND status='pending'",
                       (runtime_id, session_id, ident, project_id))
        return self.run(project_id, ident)

    def finish(self, project_id, ident, status, result=None, error=None):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            run = db.execute("SELECT * FROM analytics_runs WHERE id=? AND project_id=?", (ident, project_id)).fetchone()
            if run is None or run['status'] not in ('pending', 'running', 'finalizing'):
                return
            db.execute("UPDATE analytics_runs SET status=?,result=?,error=?,finished_at=? WHERE id=?",
                       (status, json.dumps(result, ensure_ascii=False, allow_nan=False) if result is not None else None, error, now(), ident))
            if status == 'succeeded' and run['operation'] in ('refresh', 'rerun'):
                # A rerun of an old playbook is historical; it cannot replace a new definition.
                db.execute("UPDATE dashboards SET latest_successful=? WHERE id=? AND revision=?",
                           (ident, run['dashboard_id'], run['revision']))

    def claim_finalize(self, project_id, ident):
        with self.connect() as db:
            cursor = db.execute("UPDATE analytics_runs SET status='finalizing' WHERE id=? AND project_id=? AND status='running'", (ident, project_id))
            return cursor.rowcount == 1

    def overview(self, project_id):
        with self.connect() as db:
            heads = [dict(r) for r in db.execute("SELECT id FROM dashboards WHERE project_id=? ORDER BY created_at DESC", (project_id,))]
            runs = [self.decode(r) for r in db.execute("SELECT * FROM analytics_runs WHERE project_id=? ORDER BY created_at DESC LIMIT 50", (project_id,))]
            playbooks = [dict(r) for r in db.execute("SELECT * FROM analysis_playbooks WHERE project_id=? ORDER BY created_at DESC", (project_id,))]
        return {'dashboards': [self.dashboard(project_id, h['id']) for h in heads], 'runs': runs, 'playbooks': playbooks}

    def save_playbook(self, project_id, owner_id, run_id, name):
        run = self.run(project_id, run_id)
        if run['status'] != 'succeeded' or run['operation'] not in ('investigate', 'rerun'):
            raise AnalyticsError("请先完成一次变化调查，再保存分析方法")
        ident = str(uuid.uuid4())
        with self.connect() as db:
            db.execute("INSERT INTO analysis_playbooks VALUES (?,?,?,?,?,?,?,?)", (ident, project_id, owner_id,
                       run['dashboard_id'], run['revision'], name, run_id, now()))
        return self.playbook(project_id, ident)

    def playbook(self, project_id, ident):
        with self.connect() as db:
            return self.decode(db.execute("SELECT * FROM analysis_playbooks WHERE id=? AND project_id=?", (ident, project_id)).fetchone())
