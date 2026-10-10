"""A bounded, confirmed revenue playbook. All source reads use ToolGateway."""
from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.agent_harness.tools import (Capability, CapabilityGrant, CatalogTool, ReadSqlTool,
                                    ToolGateway, ToolPolicy, ToolRegistry, ToolRequest)
from src.services.analytics_store import AnalyticsError
from src.services.db_engine import DBConnector
from src.utils.json_utils import make_json_safe


class RevenueDefinition(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(default='收入看板', min_length=1, max_length=80)
    orders_table: str
    order_id: str
    order_date: str
    order_amount: str
    order_status: str
    paid_status: str = Field(min_length=1, max_length=64)
    refunds_table: str
    refund_id: str
    refund_order_id: str
    refund_date: str
    refund_amount: str
    refund_status: str | None = None
    completed_refund_status: str | None = Field(default=None, max_length=64)
    dimension: str | None = None
    refund_attribution: Literal['refund_date', 'order_date']
    currency: Literal['CNY', 'USD', 'EUR', 'GBP', 'JPY'] = 'CNY'
    timezone: Literal['Asia/Shanghai', 'UTC'] = 'Asia/Shanghai'
    source_fingerprint: str = ''
    schema_fingerprint: str = ''

    @model_validator(mode='after')
    def identifiers(self):
        for key in ('orders_table', 'order_id', 'order_date', 'order_amount', 'order_status',
                    'refunds_table', 'refund_id', 'refund_order_id', 'refund_date', 'refund_amount', 'refund_status', 'dimension'):
            value = getattr(self, key)
            if value is not None and (not value.strip() or len(value) > 100 or any(ord(char) < 32 for char in value)):
                raise ValueError('表名和字段必须是非空、有界的真实结构名称')
        if bool(self.refund_status) != bool(self.completed_refund_status):
            raise ValueError('退款状态字段与完成状态值必须同时填写')
        return self


class ComparisonWindow(BaseModel):
    model_config = ConfigDict(extra='forbid')
    current_start: date
    current_end: date
    baseline_start: date
    baseline_end: date
    data_complete_through: date

    @model_validator(mode='after')
    def comparable(self):
        days = (self.current_end - self.current_start).days
        if days <= 0 or days > 366 or (self.baseline_end - self.baseline_start).days != days:
            raise ValueError('两个比较期间必须等长，且长度为 1～366 天；结束日不含')
        if self.baseline_end > self.current_start:
            raise ValueError('基线必须在当前期间之前，不能重叠')
        if self.current_end.toordinal() > self.data_complete_through.toordinal() + 1:
            raise ValueError('当前期间尚未完整入仓，请调整窗口或完整截至日期')
        if self.data_complete_through > date.today():
            raise ValueError('完整截至日期不能晚于今天')
        return self


def fingerprint(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def source_fingerprint(config) -> str:
    return fingerprint({k: config.get(k) for k in ('dialect', 'host', 'port', 'database', 'file', 'user')})


class ReadBoundary:
    def __init__(self, config, project_id, run_id, token=None, emit=None):
        self.connector = DBConnector(config)
        self.gateway = ToolGateway(ToolRegistry((CatalogTool(self.connector), ReadSqlTool(self.connector))),
                                   policy=ToolPolicy(allowed_projects=frozenset({project_id}), max_timeout_seconds=45,
                                                     max_output_bytes=48 * 1024), max_workers=2)
        self.grant = CapabilityGrant(project_id, frozenset({Capability.METADATA_READ, Capability.DATA_READ}))
        self.project_id, self.run_id, self.token, self.emit = project_id, run_id, token, emit
        self.evidence = []

    def call(self, tool, **args):
        index = len(self.evidence)
        if index >= 12:
            raise AnalyticsError('分析查询预算已用尽')
        if self.token is not None and self.token.is_set():
            raise AnalyticsError('分析已取消')
        observation = self.gateway.execute(ToolRequest(project_id=self.project_id, run_id=self.run_id,
            action_id=f'analytics-{index}', tool_name=tool, args=args, idempotency_key=f'{self.run_id}:{index}'),
            grant=self.grant, cancellation_token=self.token)
        if not observation.ok or observation.data.get('truncated'):
            raise AnalyticsError('只读查询未完成或结果超出上限，请核对字段映射和数据规模')
        data = dict(observation.data)
        self.evidence.append({'tool': tool, 'sql': args.get('sql'), 'data': make_json_safe(data)})
        if self.emit:
            self.emit('tool', {'name': tool, 'status': 'done', 'description': f'完成第 {index + 1} 项只读检查'})
        return data

    def schema(self, definition):
        details = {}
        for table, amount_field, date_field, fields in ((definition.orders_table, definition.order_amount, definition.order_date, (definition.order_id, definition.order_date, definition.order_amount,
                                 definition.order_status, definition.dimension)),
                              (definition.refunds_table, definition.refund_amount, definition.refund_date, (definition.refund_id, definition.refund_order_id,
                                 definition.refund_date, definition.refund_amount, definition.refund_status))):
            description = self.call('catalog', operation='describe_table', table=table, metadata_only=True)['table']
            columns = {col['name']: str(col['type']) for col in description['columns']}
            if any(field and field not in columns for field in fields):
                raise AnalyticsError('映射字段不在当前表结构中，请重新选择')
            amount_type = columns[amount_field].upper()
            if not any(kind in amount_type for kind in ('INT', 'DECIMAL', 'NUMERIC', 'REAL', 'FLOAT', 'DOUBLE', 'NUMBER', 'MONEY')):
                raise AnalyticsError('金额字段必须是数值类型，请先清洗或选择正确字段')
            if self.connector.dialect not in ('sqlite', 'duckdb'):
                if not any(kind in columns[date_field].upper() for kind in ('DATE', 'TIME')):
                    raise AnalyticsError('此数据库的日期字段须使用原生 DATE/TIMESTAMP 类型')
            details[table] = columns
        return fingerprint(details)

    def close(self):
        self.gateway.close(wait=True)
        self.connector.dispose()


def calculate(definition: RevenueDefinition, window: ComparisonWindow, boundary: ReadBoundary):
    if boundary.schema(definition) != definition.schema_fingerprint:
        raise AnalyticsError('表结构已变化，请创建新口径版本并确认')
    dialect = boundary.connector.dialect
    mark = '`' if dialect == 'mysql' else '"'
    def q(name):
        # Names are verified against the real catalog before any data query.
        # Escape quoting characters rather than rejecting valid human names.
        return mark + name.replace(mark, mark * 2) + mark
    def literal(value):
        text = str(value)
        if dialect == 'mysql':
            text = text.replace('\\', '\\\\')
        return "'" + text.replace("'", "''") + "'"
    o, r = definition, definition
    order_filter = f'{q(o.order_status)}={literal(o.paid_status)}'
    refund_filter = (f'{q(r.refund_status)}={literal(r.completed_refund_status)} AND ' if r.refund_status else '')
    cutoff = date.fromordinal(window.data_complete_through.toordinal() + 1).isoformat()
    dimension = f'COALESCE(CAST({q(o.dimension)} AS {"CHAR" if dialect == "mysql" else "VARCHAR"}),\'未分类\')' if o.dimension else "'全部'"
    invalid_refund_date = ''
    if dialect == 'sqlite':
        invalid_refund_date = f" OR date({q(r.refund_date)}) IS NULL OR date(substr({q(r.refund_date)},1,10),'+0 days')<>substr({q(r.refund_date)},1,10)"
    elif dialect == 'duckdb':
        invalid_refund_date = f' OR TRY_CAST({q(r.refund_date)} AS DATE) IS NULL'
    common = (f'WITH eligible_orders AS (SELECT {q(o.order_id)} AS order_key, {q(o.order_date)} AS paid_at, '
              f'{q(o.order_amount)} AS amount, {dimension} AS segment FROM {q(o.orders_table)} WHERE {order_filter}), '
              f'eligible_refunds AS (SELECT {q(r.refund_id)} AS refund_key, {q(r.refund_order_id)} AS order_key, '
              f'{q(r.refund_date)} AS refunded_at, {q(r.refund_amount)} AS amount FROM {q(r.refunds_table)} '
              f'WHERE {refund_filter}({q(r.refund_date)} < {literal(cutoff)} OR {q(r.refund_date)} IS NULL{invalid_refund_date})) ')
    extra_order, extra_refund = '', ''
    if dialect == 'sqlite':
        # SQLite's numeric affinity still permits text; SUM silently converts
        # malformed amounts to zero unless quality rejects them first.
        extra_order = " OR typeof(amount) NOT IN ('integer','real') OR date(paid_at) IS NULL OR date(substr(paid_at,1,10),'+0 days') IS NULL OR date(substr(paid_at,1,10),'+0 days')<>substr(paid_at,1,10)"
        extra_refund = " OR typeof(amount) NOT IN ('integer','real') OR date(refunded_at) IS NULL OR date(substr(refunded_at,1,10),'+0 days') IS NULL OR date(substr(refunded_at,1,10),'+0 days')<>substr(refunded_at,1,10)"
    elif dialect == 'duckdb':
        extra_order = " OR TRY_CAST(paid_at AS DATE) IS NULL"
        extra_refund = " OR TRY_CAST(refunded_at AS DATE) IS NULL"
    quality_sql = common + f'''SELECT
        (SELECT COUNT(*)-COUNT(DISTINCT order_key) FROM eligible_orders) AS order_duplicates,
        (SELECT COUNT(*)-COUNT(DISTINCT refund_key) FROM eligible_refunds) AS refund_duplicates,
        (SELECT COUNT(*) FROM eligible_orders WHERE paid_at IS NULL OR amount IS NULL OR amount<0{extra_order}) AS invalid_orders,
        (SELECT COUNT(*) FROM eligible_refunds WHERE refunded_at IS NULL OR amount IS NULL OR amount<0{extra_refund}) AS invalid_refunds,
        (SELECT COUNT(*) FROM eligible_refunds r LEFT JOIN eligible_orders o ON r.order_key=o.order_key WHERE o.order_key IS NULL) AS orphan_refunds'''
    quality = dict(boundary.call('read_sql', sql=quality_sql, limit=2)['rows'][0])
    if any(int(value) != 0 for value in quality.values()):
        raise AnalyticsError('质量检查未通过：存在重复键、缺失/负金额、缺失日期或退款关联错误，未发布本次结果')
    periods = {}
    for name, start, end in (('current', window.current_start, window.current_end), ('baseline', window.baseline_start, window.baseline_end)):
        order_where = f'paid_at>={literal(start.isoformat())} AND paid_at<{literal(end.isoformat())}'
        refund_time = 'r.refunded_at' if r.refund_attribution == 'refund_date' else 'o.paid_at'
        refund_where = f'{refund_time}>={literal(start.isoformat())} AND {refund_time}<{literal(end.isoformat())}'
        grouped_sql = common + f'''SELECT segment, SUM(gross) AS gross, SUM(refunds) AS refunds,
            SUM(records) AS records FROM (
            SELECT segment, amount AS gross, 0 AS refunds, 1 AS records FROM eligible_orders WHERE {order_where}
            UNION ALL SELECT o.segment, 0 AS gross, r.amount AS refunds, 1 AS records
            FROM eligible_refunds r JOIN eligible_orders o ON r.order_key=o.order_key WHERE {refund_where}
            ) parts GROUP BY segment ORDER BY segment'''
        rows = boundary.call('read_sql', sql=grouped_sql, limit=201)['rows']
        if len(rows) > 200:
            raise AnalyticsError('下钻维度超过 200 个分组，请选择更小的维度')
        independent_sql = common + f'''SELECT
            (SELECT COALESCE(SUM(amount),0) FROM eligible_orders WHERE {order_where}) AS gross,
            (SELECT COALESCE(SUM(r.amount),0) FROM eligible_refunds r JOIN eligible_orders o ON r.order_key=o.order_key WHERE {refund_where}) AS refunds'''
        independent = boundary.call('read_sql', sql=independent_sql, limit=2)['rows'][0]
        groups = []
        for row in rows:
            amounts = [Decimal(str(row[key])) for key in ('gross', 'refunds')]
            if not all(value.is_finite() for value in amounts):
                raise AnalyticsError('计算结果包含非有限金额，未发布本次结果')
            groups.append({'segment': str(row['segment']), 'gross': float(amounts[0]), 'refunds': float(amounts[1]),
                           'net': float(amounts[0] - amounts[1]), 'records': int(row['records'])})
        for key in ('gross', 'refunds'):
            total = sum((Decimal(str(group[key])) for group in groups), Decimal(0))
            expected = Decimal(str(independent[key]))
            if not expected.is_finite() or abs(total - expected) > Decimal('0.01'):
                raise AnalyticsError('分组与独立汇总不一致，未发布本次结果')
        gross, refunds = float(independent['gross']), float(independent['refunds'])
        periods[name] = {'start': start.isoformat(), 'end': end.isoformat(), 'groups': groups,
                         'gross': gross if rows else None, 'refunds': refunds if rows else None,
                         'net': gross - refunds if rows else None, 'data_state': 'available' if rows else 'no_data'}
    current, baseline = periods['current'], periods['baseline']
    changes = {key: current[key] - baseline[key] if current[key] is not None and baseline[key] is not None else None
               for key in ('gross', 'refunds', 'net')}
    changes['net_rate'] = changes['net'] / abs(baseline['net']) if changes['net'] is not None and baseline['net'] else None
    segments = sorted({g['segment'] for p in periods.values() for g in p['groups']})
    contributions = []
    for segment in segments:
        a = next((g['net'] for g in current['groups'] if g['segment'] == segment), 0)
        b = next((g['net'] for g in baseline['groups'] if g['segment'] == segment), 0)
        contributions.append({'segment': segment, 'change': a - b})
    if changes['net'] is not None and abs(sum(g['change'] for g in contributions) - changes['net']) > 0.01:
        raise AnalyticsError('维度贡献未能对账，未发布本次结果')
    return {'periods': periods, 'changes': changes, 'contributions': contributions, 'definition': definition.model_dump(),
            'parameters': window.model_dump(mode='json'), 'checks': {'semantic': 'confirmed', 'quality': quality,
             'calculation': 'matched', 'freshness': 'user_declared'}, 'evidence': boundary.evidence,
            'limitations': ['数据完整截至由用户声明；当前未自动验证入仓延迟。',
                            '保存的是本次查询与聚合快照，不能重建已变化的外部数据库。',
                            '变化贡献不代表因果；活动、投放等原因需要额外证据。']}


def investigate(snapshot):
    changes = snapshot['changes']
    has_data = changes['net'] is not None
    assessments = [
        {'hypothesis': '已支付订单金额减少构成净收入下降的一部分',
         'method': '比较同口径已支付金额；差额小于零为支持',
         'status': ('supported' if changes['gross'] < 0 else 'refuted') if has_data else 'inconclusive',
         'value': changes['gross']},
        {'hypothesis': '退款金额增加构成净收入下降的一部分',
         'method': '比较同口径退款金额；差额大于零为支持',
         'status': ('supported' if changes['refunds'] > 0 else 'refuted') if has_data else 'inconclusive',
         'value': changes['refunds']},
        {'hypothesis': '促销、渠道调整或用户行为变化导致收入变化',
         'method': '需要活动记录、实验或额外业务数据进行检验', 'status': 'inconclusive', 'value': None},
    ]
    return {**snapshot, 'hypotheses': assessments, 'conclusion_level': 'mathematical_contribution',
            'summary': (f"净收入变化 {changes['net']:.2f}；已支付金额变化 {changes['gross']:.2f}，退款变化 {changes['refunds']:.2f}。"
                        if has_data else '比较期间缺少数据，无法判定收入变化原因。')}
