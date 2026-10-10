from __future__ import annotations

import asyncio
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from src.runtime.analytics_executor import AnalyticsQueryExecutor
from src.runtime.query_runtime import CancelQuery, Principal, QueryRequest, QueryRuntime
from src.runtime.session_authorizer import DatabaseSessionAuthorizer
from src.services.analytics_store import AnalyticsError, AnalyticsStore
from src.services.analytics_workspace import AnalyticsWorkspace
from src.services.revenue_analysis import ComparisonWindow
from src.services.evidence_pack import EvidencePack


DEFINITION = dict(name='收入看板', orders_table='orders', order_id='id', order_date='paid_at',
    order_amount='amount', order_status='status', paid_status='paid', refunds_table='refunds',
    refund_id='id', refund_order_id='order_id', refund_date='refunded_at', refund_amount='amount',
    dimension='channel', refund_attribution='refund_date', currency='CNY', timezone='UTC')
WINDOW = dict(current_start='2024-02-01', current_end='2024-02-08', baseline_start='2024-01-01',
              baseline_end='2024-01-08', data_complete_through='2024-02-07')


def seed_source(path, dialect='sqlite'):
    if dialect == 'duckdb':
        import duckdb
        connection = duckdb.connect(str(path))
    else:
        connection = sqlite3.connect(str(path))
    connection.execute('CREATE TABLE orders(id TEXT, paid_at TEXT, amount DECIMAL(12,2), status TEXT, channel TEXT)')
    connection.execute('CREATE TABLE refunds(id TEXT, order_id TEXT, refunded_at TEXT, amount DECIMAL(12,2))')
    connection.execute("INSERT INTO orders VALUES ('o1','2024-01-02',100,'paid','web'),('o2','2024-01-03',50,'paid','ads'),"
                       "('o3','2024-02-02',80,'paid','web'),('o4','2024-02-03',40,'paid','ads'),('cancelled','2024-02-02',999,'cancelled','web')")
    connection.execute("INSERT INTO refunds VALUES ('r1','o1','2024-01-05',10),('r2','o2','2024-02-02',20),('r3','o3','2024-02-04',20)")
    if dialect == 'sqlite':
        connection.commit()
    connection.close()


class OrdinaryQueries:
    def execute(self, request, context, emit):
        return {'status': 'success', 'response': 'ordinary query preserved'}


@pytest.fixture(params=['sqlite', 'duckdb'])
def workspace(request, tmp_path, temp_chat_db, monkeypatch):
    monkeypatch.setenv('DB_ENCRYPTION_KEY', Fernet.generate_key().decode())
    owner = temp_chat_db.create_user(email='analytics@local.test', password_hash='unused', display_name='Analyst')['id']
    source = tmp_path / ('source.db' if request.param == 'sqlite' else 'source.duckdb')
    seed_source(source, request.param)
    service = AnalyticsWorkspace(temp_chat_db, AnalyticsStore(tmp_path / 'analytics.db'))
    project = service.projects.create_project(user_id=owner, name='Revenue')['project_id']
    service.projects.bind_database(project, user_id=owner, config={'dialect': request.param, 'file': str(source)}, table_count=2)
    runtime = QueryRuntime(authorize=DatabaseSessionAuthorizer(temp_chat_db),
                           executor=AnalyticsQueryExecutor(OrdinaryQueries(), service), timeout_seconds=10)
    return service, runtime, project, owner, source


async def completed(service, runtime, project, owner, dashboard_id, operation='refresh', **kwargs):
    accepted = await service.start(runtime, project, owner, dashboard_id, operation,
                                   parameters=kwargs.pop('parameters', WINDOW), **kwargs)
    for _ in range(1000):
        value = service.run(project, owner, accepted['id'])
        if value['status'] not in ('pending', 'running', 'finalizing'):
            return value
        await asyncio.sleep(0.01)
    raise AssertionError('analytics run did not finish')


def confirmed(workspace, **changes):
    service, runtime, project, owner, source = workspace
    dashboard = service.save(project, owner, {**DEFINITION, **changes})
    return service.confirm(project, owner, dashboard['id'], dashboard['revision'])


def test_revenue_journey_cross_month_refunds_evidence_and_playbook(workspace):
    service, runtime, project, owner, source = workspace
    dashboard = confirmed(workspace)
    async def journey():
        refresh = await completed(service, runtime, project, owner, dashboard['id'])
        assert refresh['status'] == 'succeeded', refresh
        assert refresh['result']['changes']['net'] == -60
        assert refresh['result']['periods']['current']['net'] == 80
        assert sum(g['change'] for g in refresh['result']['contributions']) == -60
        investigation = await completed(service, runtime, project, owner, dashboard['id'], 'investigate', parent_id=refresh['id'])
        assert investigation['status'] == 'succeeded', investigation
        assert [h['status'] for h in investigation['result']['hypotheses']] == ['supported', 'supported', 'inconclusive']
        assert investigation['result']['evidence_id'] != refresh['result']['evidence_id']
        playbook = service.save_playbook(project, owner, investigation['id'], '收入变化')
        accepted = await service.rerun(runtime, project, owner, playbook['id'], WINDOW)
        for _ in range(500):
            rerun = service.run(project, owner, accepted['id'])
            if rerun['status'] not in ('pending', 'running', 'finalizing'):
                break
            await asyncio.sleep(.01)
        assert rerun['status'] == 'succeeded', rerun
        assert rerun['id'] != refresh['id']
        assert rerun['parent_id'] == investigation['id']
        assert rerun['result']['hypotheses']
        assert rerun['result']['evidence_id'] != investigation['result']['evidence_id']
        pack = EvidencePack.get_by_id(rerun['result']['evidence_id'], user_id=owner, database=service.database)
        assert pack['tool_calls_log'] and pack['verified']
        assert service.run(project, owner, refresh['id'])['result']['periods']['current']['net'] == 80
    asyncio.run(journey())


def test_refund_order_date_uses_original_order_period_without_join_inflation(workspace):
    service, runtime, project, owner, _ = workspace
    dashboard = confirmed(workspace, refund_attribution='order_date')
    result = asyncio.run(completed(service, runtime, project, owner, dashboard['id']))
    assert result['status'] == 'succeeded', result
    assert result['result']['periods']['baseline']['net'] == 120
    assert result['result']['periods']['current']['net'] == 100
    assert result['result']['changes']['net'] == -20


def test_unconfirmed_definition_and_unfair_periods_do_not_start_sql(workspace):
    service, runtime, project, owner, _ = workspace
    dashboard = service.save(project, owner, DEFINITION)
    with pytest.raises(AnalyticsError, match='确认'):
        asyncio.run(service.start(runtime, project, owner, dashboard['id'], 'refresh', WINDOW))
    assert not service.overview(project, owner)['runs']
    with pytest.raises(ValueError, match='等长'):
        ComparisonWindow.model_validate({**WINDOW, 'current_end': '2024-02-09'})
    with pytest.raises(ValueError, match='完整'):
        ComparisonWindow.model_validate({**WINDOW, 'data_complete_through': '2024-02-05'})


def test_revision_is_immutable_and_old_result_remains_readable(workspace):
    service, runtime, project, owner, _ = workspace
    dashboard = confirmed(workspace)
    original = asyncio.run(completed(service, runtime, project, owner, dashboard['id']))
    updated = service.save(project, owner, {**DEFINITION, 'refund_attribution': 'order_date'}, dashboard['id'], 1)
    assert updated['revision'] == 2 and updated['confirmed_at'] is None
    assert service.store.dashboard(project, dashboard['id'], 1)['definition']['refund_attribution'] == 'refund_date'
    assert service.run(project, owner, original['id'])['result']['definition_revision'] == 1
    with pytest.raises(AnalyticsError, match='版本'):
        service.confirm(project, owner, dashboard['id'], 1)


def test_missing_period_is_not_rendered_as_zero_or_a_refuted_cause(workspace):
    service, runtime, project, owner, _ = workspace
    dashboard = confirmed(workspace)
    async def journey():
        refresh = await completed(service, runtime, project, owner, dashboard['id'], parameters={**WINDOW,
            'current_start': '2024-03-01', 'current_end': '2024-03-08', 'data_complete_through': '2024-03-07'})
        assert refresh['status'] == 'succeeded', refresh
        assert refresh['result']['periods']['current']['net'] is None
        result = await completed(service, runtime, project, owner, dashboard['id'], 'investigate', parent_id=refresh['id'])
        assert all(h['status'] == 'inconclusive' for h in result['result']['hypotheses'])
    asyncio.run(journey())


def test_store_recovers_unknown_run_without_replaying_or_removing_success(tmp_path):
    store = AnalyticsStore(tmp_path / 'analytics.db')
    dashboard = store.save_dashboard('p', 'u', DEFINITION)
    store.confirm('p', dashboard['id'], 1)
    successful = store.reserve('p', 'u', dashboard['id'], 1, 'refresh', WINDOW)
    store.finish('p', successful['id'], 'succeeded', {'amount': 10})
    abandoned = store.reserve('p', 'u', dashboard['id'], 1, 'refresh', WINDOW)
    recovered = AnalyticsStore(tmp_path / 'analytics.db')
    assert recovered.run('p', abandoned['id'])['status'] == 'interrupted'
    assert recovered.dashboard('p', dashboard['id'])['latest_successful'] == successful['id']


def test_identifiers_reject_sql_and_missing_dimension_does_not_generate_fake_columns(workspace):
    service, _, project, owner, _ = workspace
    with pytest.raises(ValueError):
        service.save(project, owner, {**DEFINITION, 'order_amount': 'amount); DROP TABLE orders;--'})
    with pytest.raises(AnalyticsError, match='字段'):
        service.save(project, owner, {**DEFINITION, 'dimension': 'nonexistent'})


def test_real_fields_with_spaces_are_catalog_checked_and_safely_quoted(workspace):
    service, runtime, project, owner, source = workspace
    change_source(source, 'ALTER TABLE orders RENAME COLUMN amount TO "order total"')
    dashboard = confirmed(workspace, order_amount='order total')
    result = asyncio.run(completed(service, runtime, project, owner, dashboard['id']))
    assert result['status'] == 'succeeded', result
    assert result['result']['periods']['current']['net'] == 80


def change_source(source, sql):
    if source.suffix == '.duckdb':
        import duckdb
        connection = duckdb.connect(str(source))
    else:
        connection = sqlite3.connect(str(source))
    try:
        connection.execute(sql)
        connection.commit()
    finally:
        connection.close()


def test_duplicate_refunds_fail_quality_without_replacing_success(workspace):
    service, runtime, project, owner, source = workspace
    dashboard = confirmed(workspace)
    previous = asyncio.run(completed(service, runtime, project, owner, dashboard['id']))
    change_source(source, "INSERT INTO refunds SELECT * FROM refunds WHERE id='r3'")
    rejected = asyncio.run(completed(service, runtime, project, owner, dashboard['id']))
    assert rejected['status'] == 'failed' and rejected['result'] is None
    assert '质量' in rejected['error']
    assert service.store.dashboard(project, dashboard['id'])['latest_successful'] == previous['id']
    assert service.run(project, owner, previous['id'])['result']['periods']['current']['net'] == 80


def test_schema_drift_and_zero_baseline(workspace):
    service, runtime, project, owner, source = workspace
    dashboard = confirmed(workspace)
    change_source(source, "UPDATE orders SET amount=10 WHERE id='o1'")
    change_source(source, "UPDATE orders SET amount=0 WHERE id='o2'")
    zero = asyncio.run(completed(service, runtime, project, owner, dashboard['id']))
    assert zero['status'] == 'succeeded', zero
    assert zero['result']['periods']['baseline']['net'] == 0
    assert zero['result']['changes']['net_rate'] is None
    change_source(source, 'ALTER TABLE orders ADD COLUMN new_column TEXT')
    drifted = asyncio.run(completed(service, runtime, project, owner, dashboard['id']))
    assert drifted['status'] == 'failed' and '表结构' in drifted['error']
    assert service.store.dashboard(project, dashboard['id'])['latest_successful'] == zero['id']


def test_malformed_refund_date_cannot_be_silently_excluded_by_cutoff(workspace):
    service, runtime, project, owner, source = workspace
    dashboard = confirmed(workspace)
    change_source(source, "UPDATE refunds SET refunded_at='not-a-date' WHERE id='r3'")
    result = asyncio.run(completed(service, runtime, project, owner, dashboard['id']))
    assert result['status'] == 'failed' and '质量' in result['error'], result
    assert result['result'] is None


def test_sqlite_text_amount_cannot_be_silently_summed_as_zero(workspace):
    service, runtime, project, owner, source = workspace
    if source.suffix != '.db':
        import duckdb
        with pytest.raises(duckdb.ConversionException):
            change_source(source, "UPDATE orders SET amount='not-numeric' WHERE id='o3'")
        return  # DuckDB rejects the invalid value at its actual typed boundary.
    dashboard = confirmed(workspace)
    change_source(source, "UPDATE orders SET amount='not-numeric' WHERE id='o3'")
    result = asyncio.run(completed(service, runtime, project, owner, dashboard['id']))
    assert result['status'] == 'failed' and '质量' in result['error'], result
    assert result['result'] is None


def test_evidence_failure_never_publishes_and_ordinary_query_still_delegates(workspace, monkeypatch):
    service, runtime, project, owner, _ = workspace
    dashboard = confirmed(workspace)
    previous = asyncio.run(completed(service, runtime, project, owner, dashboard['id']))
    monkeypatch.setattr(EvidencePack, 'create', lambda **kwargs: (_ for _ in ()).throw(OSError('synthetic persistence failure')))
    failed = asyncio.run(completed(service, runtime, project, owner, dashboard['id']))
    assert failed['status'] == 'failed' and failed['result'] is None
    assert service.store.dashboard(project, dashboard['id'])['latest_successful'] == previous['id']
    async def ordinary():
        session = service.projects.create_session(project, user_id=owner)
        run = await runtime.start(QueryRequest(session_id=session['session_id'], query='hello', principal=Principal(owner)))
        async for _ in run.events():
            pass
        result = await run.result()
        assert result.response == 'ordinary query preserved'
    asyncio.run(ordinary())


def test_historical_method_reruns_old_definition_without_overwriting_new_head(workspace):
    service, runtime, project, owner, _ = workspace
    dashboard = confirmed(workspace)
    async def journey():
        refresh = await completed(service, runtime, project, owner, dashboard['id'])
        service.save(project, owner, {**DEFINITION, 'refund_attribution': 'order_date'}, dashboard['id'], 1)
        investigation = await completed(service, runtime, project, owner, dashboard['id'], 'investigate', parent_id=refresh['id'])
        assert investigation['status'] == 'succeeded' and investigation['revision'] == 1
        method = service.save_playbook(project, owner, investigation['id'], 'Historical method')
        rerun = await service.rerun(runtime, project, owner, method['id'], WINDOW)
        while active_run := service.run(project, owner, rerun['id']):
            if active_run['status'] not in ('pending', 'running', 'finalizing'):
                break
            await asyncio.sleep(.01)
        assert active_run['status'] == 'succeeded' and active_run['revision'] == 1
        assert active_run['result']['changes']['net'] == -60
        assert service.store.dashboard(project, dashboard['id'])['latest_successful'] == refresh['id']
    asyncio.run(journey())


@pytest.mark.parametrize('ending', ['cancel', 'timeout'])
def test_late_results_cannot_publish_after_cancel_or_deadline(workspace, ending):
    service, _, project, owner, _ = workspace
    dashboard = confirmed(workspace)
    entered, release = threading.Event(), threading.Event()
    class DelayedExecutor(AnalyticsQueryExecutor):
        def execute(self, request, context, emit):
            result = super().execute(request, context, emit)
            entered.set()
            release.wait(5)
            return result
    runtime = QueryRuntime(authorize=DatabaseSessionAuthorizer(service.database),
        executor=DelayedExecutor(OrdinaryQueries(), service), timeout_seconds=2 if ending == 'timeout' else 10)
    async def journey():
        accepted = await service.start(runtime, project, owner, dashboard['id'], 'refresh', WINDOW)
        assert await asyncio.to_thread(entered.wait, 2)
        if ending == 'cancel':
            assert await runtime.cancel(CancelQuery(principal=Principal(owner), session_id=accepted['session_id'], run_id=accepted['runtime_id']))
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            record = service.run(project, owner, accepted['id'])
            if record['status'] in ('cancelled', 'timed_out'):
                break
            await asyncio.sleep(.02)
        release.set()
        await asyncio.sleep(.1)
        terminal = service.run(project, owner, accepted['id'])
        assert terminal['status'] == ('cancelled' if ending == 'cancel' else 'timed_out'), terminal
        assert terminal['result'] is None
        assert service.store.dashboard(project, dashboard['id'])['latest_successful'] is None
        assert not EvidencePack.get_by_session(accepted['session_id'], user_id=owner, database=service.database)
    try:
        asyncio.run(journey())
    finally:
        release.set()


def test_http_full_journey_and_project_isolation(api_harness, tmp_path, monkeypatch):
    from src.api.deps import get_query_runtime
    from src.api.main import app
    from src.services.analytics_workspace import get_analytics_workspace
    monkeypatch.setenv('DB_ENCRYPTION_KEY', Fernet.generate_key().decode())
    client = api_harness.client
    login = client.post('/api/auth/login', json={'email': api_harness.admin_email, 'password': api_harness.admin_password})
    headers = {'Authorization': 'Bearer ' + login.json()['access_token']}
    service = get_analytics_workspace(api_harness.core)
    owner = service.database.get_user_by_email(api_harness.admin_email)['id']
    source = tmp_path / 'sales.db'
    seed_source(source)
    project = service.projects.create_project(user_id=owner, name='Revenue')['project_id']
    other = service.projects.create_project(user_id=owner, name='Other')['project_id']
    foreign_owner = service.database.create_user(email='other@local.test', password_hash='unused', display_name='Other')['id']
    foreign = service.projects.create_project(user_id=foreign_owner, name='Private')['project_id']
    service.projects.bind_database(project, user_id=owner, config={'dialect': 'sqlite', 'file': str(source)}, table_count=2)
    runtime = QueryRuntime(authorize=DatabaseSessionAuthorizer(service.database), executor=AnalyticsQueryExecutor(OrdinaryQueries(),service))
    app.dependency_overrides[get_query_runtime] = lambda: runtime
    base = f'/api/data-projects/{project}/analytics'
    assert client.get(base).status_code == 401
    dashboard_response = client.post(base + '/dashboards', headers=headers, json={'definition': DEFINITION})
    assert dashboard_response.status_code == 201, dashboard_response.text
    dashboard = dashboard_response.json()
    path = base + '/dashboards/' + dashboard['id']
    assert client.post(path + '/refresh', headers=headers, json=WINDOW).status_code == 400
    assert client.post(path + '/confirm', headers=headers, json={'revision': 1}).status_code == 200
    assert client.post(path + '/refresh', headers=headers, json={**WINDOW, 'current_end':'2024-02-09'}).status_code == 422
    def await_http_run(accepted):
        assert accepted.status_code == 202, accepted.text
        ident = accepted.json()['id']
        for _ in range(200):
            run = client.get(base + '/runs/' + ident, headers=headers).json()
            if run['status'] not in ('pending','running','finalizing'):
                assert run['status'] == 'succeeded', run
                return run
            time.sleep(.02)
        raise AssertionError('HTTP run did not finish')
    refresh = await_http_run(client.post(path + '/refresh', headers=headers, json=WINDOW))
    assert refresh['result']['periods']['current']['net'] == 80
    investigation = await_http_run(client.post(path + '/investigate', headers=headers, json={'refresh_id':refresh['id']}))
    playbook = client.post(base + '/playbooks', headers=headers, json={'run_id':investigation['id'], 'name':'Method'})
    assert playbook.status_code == 201
    rerun = await_http_run(client.post(base + '/playbooks/' + playbook.json()['id'] + '/rerun', headers=headers, json=WINDOW))
    assert rerun['result']['hypotheses']
    assert client.get(f'/api/data-projects/{other}/analytics/runs/{refresh["id"]}', headers=headers).status_code == 404
    assert client.get(f'/api/data-projects/{foreign}/analytics', headers=headers).status_code == 404
    assert client.post(f'/api/data-projects/{other}/analytics/dashboards/{dashboard["id"]}/confirm', headers=headers, json={'revision':1}).status_code == 404
    assert client.post(f'/api/data-projects/{other}/analytics/playbooks/{playbook.json()["id"]}/rerun', headers=headers, json=WINDOW).status_code == 404
    pack = client.get('/api/evidence-packs/' + refresh['result']['evidence_id'], headers=headers)
    assert pack.status_code == 200, pack.text
