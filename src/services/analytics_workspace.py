"""Application service shared by HTTP and the Runtime analytics adapter."""
from __future__ import annotations

import threading
import logging
from pathlib import Path

from src.runtime.query_runtime import Principal, QueryRequest, QueryOutcome
from src.services.analytics_store import AnalyticsError, AnalyticsNotFound, AnalyticsStore, now
from src.services.data_project import DataProjectService
from src.services.evidence_pack import EvidencePack
from src.services.revenue_analysis import (ComparisonWindow, ReadBoundary, RevenueDefinition,
                                          calculate, investigate, source_fingerprint)

_INIT_LOCK = threading.RLock()
logger = logging.getLogger(__name__)


def get_analytics_workspace(core):
    with _INIT_LOCK:
        service = getattr(core, '_analytics_workspace', None)
        if service is None:
            database = core.context_manager.db
            service = AnalyticsWorkspace(database, AnalyticsStore(Path(database.db_path).parent / 'analytics_workspace.db'))
            core._analytics_workspace = service
        return service


class AnalyticsWorkspace:
    def __init__(self, database, store):
        self.database, self.store = database, store
        self.projects = DataProjectService(database)

    def authorize(self, project_id, user_id):
        self.projects.get_owned_project(project_id, user_id)

    def overview(self, project_id, user_id):
        self.authorize(project_id, user_id)
        return self.store.overview(project_id)

    def inspect(self, project_id, user_id, body):
        source = self.projects.resolve_effective_source(project_id, user_id)
        definition = RevenueDefinition.model_validate(body)
        boundary = ReadBoundary(source['db_config'], project_id, 'mapping-check')
        try:
            definition.schema_fingerprint = boundary.schema(definition)
            definition.source_fingerprint = source_fingerprint(source['db_config'])
            return definition.model_dump()
        finally:
            boundary.close()

    def save(self, project_id, user_id, body, dashboard_id=None, revision=None):
        self.authorize(project_id, user_id)
        if dashboard_id:
            self.store.dashboard(project_id, dashboard_id)
        definition = self.inspect(project_id, user_id, body)
        return self.store.save_dashboard(project_id, user_id, definition, dashboard_id, revision)

    def confirm(self, project_id, user_id, dashboard_id, revision):
        self.authorize(project_id, user_id)
        dashboard = self.store.dashboard(project_id, dashboard_id, revision)
        inspected = self.inspect(project_id, user_id, dashboard['definition'])
        if inspected != dashboard['definition']:
            raise AnalyticsError('数据源或表结构已变化，请新建口径版本')
        return self.store.confirm(project_id, dashboard_id, revision)

    def run(self, project_id, user_id, ident):
        self.authorize(project_id, user_id)
        return self.store.run(project_id, ident)

    async def start(self, runtime, project_id, user_id, dashboard_id, operation, parameters=None,
                    parent_id=None, revision=None):
        self.authorize(project_id, user_id)
        dashboard = self.store.dashboard(project_id, dashboard_id, revision)
        if operation in ('refresh', 'rerun'):
            parameters = ComparisonWindow.model_validate(parameters).model_dump(mode='json')
        elif operation == 'investigate':
            parent = self.store.run(project_id, parent_id)
            if parent['dashboard_id'] != dashboard_id or parent['status'] != 'succeeded' or parent['operation'] not in ('refresh', 'rerun'):
                raise AnalyticsError('请选择该看板已成功的刷新结果')
            dashboard = self.store.dashboard(project_id, dashboard_id, parent['revision'])
            parameters = parent['parameters']
        else:
            raise AnalyticsError('不支持的分析动作')
        if not dashboard['confirmed_at']:
            raise AnalyticsError('请先确认当前版本的指标口径')
        session = self.projects.create_session(project_id, user_id=user_id, title=dashboard['definition']['name'])
        reserved = self.store.reserve(project_id, user_id, dashboard_id, dashboard['revision'], operation, parameters, parent_id)
        try:
            run = await runtime.start(QueryRequest(session_id=session['session_id'], query='收入变化调查' if operation == 'investigate' else '刷新收入看板',
                principal=Principal(user_id), mode='investigate', analysis={'project_id': project_id, 'refresh_id': reserved['id']}))
        except Exception:
            self.store.finish(project_id, reserved['id'], 'failed', error='运行未能启动，请检查数据源与权限')
            raise
        self.store.bind(project_id, reserved['id'], run.run_id, session['session_id'])
        return {**self.store.run(project_id, reserved['id']), 'runtime_id': run.run_id, 'session_id': session['session_id']}

    def prepare(self, request, context):
        data = request.analysis
        self.authorize(data['project_id'], request.principal.subject)
        record = self.store.run(data['project_id'], data['refresh_id'])
        if record['owner_id'] != request.principal.subject or context.snapshot.data.get('project_id') != data['project_id']:
            raise AnalyticsNotFound('分析运行不存在')
        self.store.bind(data['project_id'], data['refresh_id'], context.run_id, context.snapshot.session_id)

    def execute(self, request, context, emit):
        data = request.analysis
        self.authorize(data['project_id'], request.principal.subject)
        record = self.store.run(data['project_id'], data['refresh_id'])
        if (record['owner_id'] != request.principal.subject or record['runtime_id'] != context.run_id
                or record['session_id'] != context.snapshot.session_id or record['status'] != 'running'):
            raise AnalyticsError('运行状态已变化，未执行分析')
        dashboard = self.store.dashboard(data['project_id'], record['dashboard_id'], record['revision'])
        if not dashboard['confirmed_at']:
            raise AnalyticsError('指标口径尚未确认')
        if record['operation'] == 'investigate':
            parent = self.store.run(data['project_id'], record['parent_id'])
            result = investigate(parent['result'])
            result['parent_refresh_id'] = parent['id']
        else:
            definition = RevenueDefinition.model_validate(dashboard['definition'])
            config = context.snapshot.data['db_config']
            if source_fingerprint(config) != definition.source_fingerprint:
                raise AnalyticsError('项目数据源已变化，请新建并确认口径版本')
            boundary = ReadBoundary(config, data['project_id'], context.run_id, context.cancellation_token, emit)
            try:
                result = calculate(definition, ComparisonWindow.model_validate(record['parameters']), boundary)
                if record['operation'] == 'rerun':
                    result = investigate(result)
            finally:
                boundary.close()
        if context.cancellation_token.is_set():
            raise AnalyticsError('分析已取消')
        result['definition_revision'] = record['revision']
        result['queried_at'] = now()
        return {'status': 'success', 'response': result.get('summary', '收入看板刷新完成'), 'intent': 'DATA',
                'analytics_result': result}

    def finalize(self, request, context, runtime_result):
        data = request.analysis
        if runtime_result.outcome != QueryOutcome.SUCCEEDED:
            reason = runtime_result.error.get('message') if runtime_result.error else '分析未完成'
            self.store.finish(data['project_id'], data['refresh_id'], runtime_result.outcome.value, error=reason)
            return
        if not self.store.claim_finalize(data['project_id'], data['refresh_id']):
            return
        try:
            record = self.store.run(data['project_id'], data['refresh_id'])
            result = dict(runtime_result.legacy_payload['analytics_result'])
            self.authorize(data['project_id'], request.principal.subject)
            if record['operation'] in ('refresh', 'rerun'):
                current_source = self.projects.resolve_effective_source(data['project_id'], request.principal.subject)
                if source_fingerprint(current_source['db_config']) != result['definition']['source_fingerprint']:
                    raise AnalyticsError('数据源在运行期间改变，未发布本次结果')
                if self.store.dashboard(data['project_id'], record['dashboard_id'])['revision'] != record['revision'] and not record['parent_id']:
                    raise AnalyticsError('口径在运行期间改变，未发布本次结果')
            message_id = self.database.add_message('assistant', runtime_result.response, now(), intent='DATA',
                session_id=context.snapshot.session_id, metadata={'analytics_run_id': record['id'], 'runtime_id': context.run_id})
            pack_id = EvidencePack.create(session_id=context.snapshot.session_id, message_id=str(message_id),
                user_id=request.principal.subject, verified=True, execution_mode='confirmed_revenue_playbook',
                tool_calls_log=result['evidence'], artifacts={'charts': [], 'tables': [], 'downloads': []},
                model_version='deterministic-revenue-v1', data_fingerprint=result['definition']['source_fingerprint'],
                sql_lineage={'sql': '\n'.join(e['sql'] for e in result['evidence'] if e.get('sql')),
                             'verification_scope': 'confirmed template and aggregates; freshness is user declared'}, database=self.database)
            result['evidence_id'] = pack_id
            self.store.finish(data['project_id'], data['refresh_id'], 'succeeded', result)
        except Exception as exc:
            logger.exception('Analytics result publication failed')
            message = str(exc) if isinstance(exc, AnalyticsError) else '证据或分析结果保存失败，已保留上一成功结果'
            self.store.finish(data['project_id'], data['refresh_id'], 'failed', error=message)

    def save_playbook(self, project_id, user_id, run_id, name):
        self.authorize(project_id, user_id)
        return self.store.save_playbook(project_id, user_id, run_id, name)

    async def rerun(self, runtime, project_id, user_id, playbook_id, parameters):
        self.authorize(project_id, user_id)
        playbook = self.store.playbook(project_id, playbook_id)
        return await self.start(runtime, project_id, user_id, playbook['dashboard_id'], 'rerun', parameters,
                                parent_id=playbook['parent_id'], revision=playbook['revision'])
