"""
意图识别路由器 — 二维分类版

纵向（业务领域 Domain）× 横向（分析逻辑 Logic）双维度识别，
为 chart_recommender 和 LLM 提示词注入精准的业务上下文。

分类结构：
    primary  : "CHAT" | "RAG" | "DATA" | "SCHEMA" —— 一级路由
    domain   : FINANCE | GROWTH | HR | GOVT | null  —— 四大业务领域
    logic    : ACHIEVING | COMPOSITION | FLOW | DISTRIBUTION | TREND | CORRELATION
             | COMPARISON | GEOSPATIAL | QUALITY | PROCESS | null

SCHEMA 类（PRD 4.29 阶段 A）专门处理"询问当前数据空间元信息"
（如：哪些表、表名、字段名、能否 join、主键外键、数据空间里有什么）。
该类绕开 LLM 自由发挥，强制走 db_list_tables / kb_search_tables，
模板化渲染答案，避免 LLM 凭训练先验编造表名/字段名。
"""

import json
import logging
import os
import re
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from dotenv import load_dotenv
from openai import OpenAI
from src.utils.llm_timeouts import LLM_TIMEOUT_SECONDS
from src.utils.model_config import ModelRole, get_model, get_timeout

load_dotenv()
logger = logging.getLogger(__name__)

def _get_client() -> OpenAI:
    """按需创建分类模型客户端，避免在模块导入阶段因缺 key 崩溃。"""
    api_key = os.getenv("DEEPSEEK_API_KEY")
    api_base = os.getenv("DEEPSEEK_API_BASE")
    if not api_key:
        raise ValueError("DEEPSEEK_API_KEY 未设置")
    return OpenAI(api_key=api_key, base_url=api_base)


# ─── 枚举定义 ──────────────────────────────────────────────────────────────────

class Domain(str, Enum):
    """四大核心业务领域"""
    FINANCE = "FINANCE"   # 财务：钱的来源、去向与盈亏
    GROWTH  = "GROWTH"    # 增长：人的转化、留存与价值
    HR      = "HR"        # 人力：人的分布、效能与成本
    GOVT    = "GOVT"      # 政务：事的进度、公平与覆盖


class LogicPattern(str, Enum):
    """十大通用分析逻辑模式"""
    ACHIEVING    = "ACHIEVING"    # 进度与达成：实际 vs 目标
    COMPOSITION  = "COMPOSITION"  # 结构与演变：部分构成整体
    FLOW         = "FLOW"         # 流转与损耗：状态间转移
    DISTRIBUTION = "DISTRIBUTION" # 分布与集中：区间/离群点
    TREND        = "TREND"        # 趋势与波动：时间维度变化
    CORRELATION  = "CORRELATION"  # 关联与对比：变量间关系
    COMPARISON   = "COMPARISON"   # 排名对比：横向多维比较
    GEOSPATIAL   = "GEOSPATIAL"   # 地理分布：区域/省份热力
    QUALITY      = "QUALITY"      # 工程质量：异常检测/帕累托
    PROCESS      = "PROCESS"      # 流程规划：进度/时序/甘特


# ─── 业务领域背景知识（注入 LLM 提示词） ────────────────────────────────────────

DOMAIN_CONTEXT: dict[str, str] = {
    Domain.FINANCE: (
        "财务分析领域：核心关注钱的来源、去向与盈亏。"
        "隐含业务常识：借贷平衡、毛利=收入-成本、净利润率、预算执行率、现金流节点。"
    ),
    Domain.GROWTH: (
        "增长分析领域：核心关注用户转化、留存与价值。"
        "隐含业务常识：用户生命周期LTV、漏斗阶段顺序（曝光→激活→付费→留存）、留存衰减律、DAU/MAU比值。"
    ),
    Domain.HR: (
        "人力资源分析领域：核心关注人员分布、效能与成本。"
        "隐含业务常识：职级金字塔（基层>中层>高层）、薪酬P25/P50/P75分位数、考勤异常判定（缺勤>3次/月）、离职预警。"
    ),
    Domain.GOVT: (
        "政务分析领域：核心关注事项进度、公平性与覆盖率。"
        "隐含业务常识：行政区划映射、政策达标阈值、办件时效（5/10/15个工作日）、投诉响应率、人均资源均衡性。"
    ),
}

# ─── 分析逻辑背景知识 ─────────────────────────────────────────────────────────

LOGIC_CONTEXT: dict[str, str] = {
    LogicPattern.ACHIEVING: (
        "进度与达成分析：对比实际值与目标值，计算完成率和缺口，识别高/低达成单元。"
        "优先图表：子弹图、仪表盘、分组柱状图（实际vs目标对比）。"
    ),
    LogicPattern.COMPOSITION: (
        "结构与演变分析：分析整体由哪些部分构成，或数值如何从A演变到B。"
        "优先图表：瀑布图、旭日图、百分比堆叠柱状图、堆叠面积图。"
    ),
    LogicPattern.FLOW: (
        "流转与损耗分析：追踪数据在不同状态/节点间的转移量和损耗率。"
        "优先图表：桑基图、漏斗图、路径图。"
    ),
    LogicPattern.DISTRIBUTION: (
        "分布与集中分析：寻找数据的集中区间、离群点（异常值）和分布形态。"
        "优先图表：箱线图、小提琴图、直方图、KDE核密度图。"
    ),
    LogicPattern.TREND: (
        "趋势与波动分析：关注随时间变化的速率、周期性和异常波动点。"
        "优先图表：折线图（多系列）、面积图、堆叠面积图、连通散点图。"
    ),
    LogicPattern.CORRELATION: (
        "关联与对比分析：判断两个或多个变量之间是否存在同步变化规律，量化投入产出。"
        "优先图表：散点图、相关性热力矩阵、雷达图、气泡图。"
    ),
    LogicPattern.COMPARISON: (
        "排名与横向对比分析：对多个维度/对象进行并排比较，突出差距与排名。"
        "优先图表：镜像条形图、极坐标柱状图、分组条形图、雷达图。"
    ),
    LogicPattern.GEOSPATIAL: (
        "地理分布分析：将数据映射到地理坐标（省份/城市/区域），识别空间聚集。"
        "优先图表：地理热力图、省份分布条形图。"
    ),
    LogicPattern.QUALITY: (
        "工程与质量分析：识别缺陷主因、异常波动、过程稳定性，支持 QC 方法论。"
        "优先图表：帕累托图、控制图、Q-Q图、箱线图。"
    ),
    LogicPattern.PROCESS: (
        "流程与时序分析：展示任务排期、项目里程碑、工作进度的时间轴视图。"
        "优先图表：甘特图、时序折线图、瀑布图。"
    ),
}


# ─── 数据类 ───────────────────────────────────────────────────────────────────

@dataclass
class IntentResult:
    """路由分类结果"""
    primary: str                      # "CHAT" / "RAG" / "DATA"
    domain: Optional[str] = None      # Domain 枚举值，可为 None
    logic: Optional[str] = None       # LogicPattern 枚举值，可为 None
    needs_kb: bool = False            # 是否需要知识库能力
    needs_data: bool = False          # 是否需要数据分析能力
    mix_mode: Optional[str] = None    # "kb_then_data" | "data_then_kb" | "agent_decides"
    confidence: float = 0.75          # 路由置信度（轻量估计）
    route_reason: str = "model_primary_only"

    @property
    def domain_context(self) -> str:
        """获取领域背景知识字符串，供注入 LLM 提示词"""
        return DOMAIN_CONTEXT.get(self.domain, "")

    @property
    def logic_context(self) -> str:
        """获取分析逻辑背景知识字符串，供注入 LLM 提示词"""
        return LOGIC_CONTEXT.get(self.logic, "")

    def to_dict(self) -> dict:
        return {
            "primary": self.primary,
            "domain": self.domain,
            "logic": self.logic,
            "needs_kb": self.needs_kb,
            "needs_data": self.needs_data,
            "mix_mode": self.mix_mode,
            "confidence": self.confidence,
            "route_reason": self.route_reason,
        }


# ─── 核心分类函数 ──────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = """你是一个企业智能运营助手的意图识别专家，负责对用户查询进行三维分类。

【分类维度 1 — primary（必填）】
- CHAT   : 问候、闲聊、解释概念、润色改写、头脑风暴、方案讨论、轻咨询、情境建议等，不需要知识库或数据文件也能直接回答
- RAG    : 查询制度/流程/文档/规则/政策/话术等知识性问题
- DATA   : 统计数据/分析表格/生成图表/对比数值/趋势分析等数据处理类任务
- SCHEMA : 询问数据空间元信息（哪些表、表名/字段名/列、表结构、能否 join、主键外键、数据空间里有什么），仅做元信息列举/查看，不涉及对数据本身做统计分析

【分类维度 2 — domain（数据分析时填写，否则 null）】
- FINANCE : 财务、收入、支出、利润、成本、预算、现金流、营收、毛利、资产负债
- GROWTH  : 用户增长、转化率、留存率、DAU/MAU、注册、激活、付费、LTV、漏斗
- HR      : 员工、人员、薪资、考勤、招聘、离职、绩效、职级、司龄、人力成本
- GOVT    : 政务、政府、行政、政策、申请、审批、办事、投诉、公共服务、区县、民政

【分类维度 3 — logic（数据分析时填写，否则 null）】
- ACHIEVING    : KPI达成、目标完成率、实际vs计划、预算执行、进度跟踪
- COMPOSITION  : 占比构成、结构分析、来源拆解、增减变化（瀑布式）
- FLOW         : 漏斗转化、流量来源、资金流向、审批路径、状态转移
- DISTRIBUTION : 分布区间、离群异常值、密度集中、薪资/客单价区间
- TREND        : 时间趋势、月度/季度变化、同比/环比、波动周期
- CORRELATION  : 变量关联、投入产出比、绩效与司龄关系、相关性热力图
- COMPARISON   : 对比比较、排名对比、差距分析、横向比较、多维雷达
- GEOSPATIAL   : 地图、省份、区域分布、城市热力、地理空间
- QUALITY      : 质量分析、缺陷分布、异常检测、控制图、帕累托、SPC
- PROCESS      : 流程图、里程碑、项目进度、任务排期、甘特图、时序

【输出格式】严格输出 JSON，不含任何注释或多余文字：
{"primary":"CHAT","domain":null,"logic":null}
"""

_CHAT_PATTERNS = [
    r"^(你好|您好|嗨|hi|hello|hey)[!！,.， ]*$",
    r"^(早上好|中午好|下午好|晚上好)[!！,.， ]*$",
    r"^(谢谢|多谢|辛苦了|thanks?)[!！,.， ]*$",
    r"^(你是谁|你能做什么|介绍一下你自己)[?？ ]*$",
    r"^(在吗|在不在|有人吗)[?？ ]*$",
]

_NON_CHAT_KEYWORDS = (
    "制度", "流程", "报销", "请假", "政策", "规范", "文档",
    "数据", "表格", "图表", "分析", "统计", "趋势", "上传文件",
    "csv", "excel", "xlsx", "数据库", "知识库",
)

# SCHEMA 触发关键词（PRD 4.29 Sub-A1）。命中即直接判 SCHEMA，
# 跳过 LLM 自由分类，避免 "询问元信息" 被误路由到 CHAT 让 LLM 凭记忆编造。
# 注：刻意只覆盖"meta 元信息"语义，不覆盖动作类语义（"查看XX数据" 仍走 DATA）。
_SCHEMA_KEYWORDS = (
    "哪些表", "有哪些表", "多少张表", "几张表", "几个表", "表名", "表清单",
    "list tables", "table list", "show tables",
    "哪些字段", "有哪些字段", "字段名", "字段清单", "列名", "列清单",
    "表结构", "表的结构", "字段类型", "schema", "结构是什么", "表的schema",
    "能否 join", "能 join 吗", "能不能 join", "能关联吗", "能否关联",
    "join 路径", "外键", "主键", "primary key", "foreign key",
    "数据空间里有什么", "数据空间有什么", "数据有哪些", "都有什么数据",
    "describe table", "desc table",
)

_KB_SIGNAL_KEYWORDS = (
    "制度", "流程", "规则", "政策", "规范", "文档", "知识库",
    "口径", "阈值", "标准", "要求", "报销", "请假", "考勤", "审批",
)

_DATA_SIGNAL_KEYWORDS = (
    "数据", "表格", "图表", "分析", "统计", "趋势", "对比", "检查",
    "识别", "筛选", "异常", "波动", "超标", "明细", "csv", "excel", "xlsx",
)

_KB_THEN_DATA_HINTS = (
    "按照", "按", "根据", "结合", "参照", "对照", "依照", "口径",
)

_DATA_THEN_KB_HINTS = (
    "是否符合", "是否合规", "哪些异常", "哪些不符合", "哪些违规",
)


def _strip_context_prefix(query: str) -> str:
    return re.sub(r"^\[上下文:[^\]]+\]\s*", "", query).strip()


def looks_like_simple_chat_query(query: str) -> bool:
    """快速识别显而易见的纯聊天请求，避免所有请求都走模型分类。"""
    normalized = _strip_context_prefix(query).strip().lower()
    if not normalized:
        return False
    if any(keyword in normalized for keyword in _NON_CHAT_KEYWORDS):
        return False
    return any(re.match(pattern, normalized, re.IGNORECASE) for pattern in _CHAT_PATTERNS)


def looks_like_schema_query(query: str) -> bool:
    """启发式识别"询问数据空间元信息"类查询（PRD 4.29 Sub-A1）。

    命中时调用方应直接走 SCHEMA 路径，绕开 LLM 自由发挥，
    防止 LLM 凭训练先验编造表名/字段名（B5 实测复现的 fact_order 幻觉）。
    """
    normalized = _strip_context_prefix(query).strip().lower()
    if not normalized:
        return False
    return any(keyword in normalized for keyword in _SCHEMA_KEYWORDS)


def _infer_capability_signals(
    query: str,
    primary: str,
    domain: Optional[str] = None,
    logic: Optional[str] = None,
    fast_path_chat: bool = False,
) -> dict:
    """
    为主意图补充能力信号。

    这里刻意保持为轻量启发式，不引入第二次模型调用：
    - primary 仍是系统的一级标签
    - needs_kb / needs_data 用于表达能力组合
    - mix_mode 只在明显混合问题时给出建议顺序
    """
    normalized = _strip_context_prefix(query).lower()
    has_kb_signal = any(keyword in normalized for keyword in _KB_SIGNAL_KEYWORDS)
    has_data_signal = any(keyword in normalized for keyword in _DATA_SIGNAL_KEYWORDS)

    if primary == "CHAT":
        return {
            "needs_kb": False,
            "needs_data": False,
            "mix_mode": None,
            "confidence": 0.98 if fast_path_chat else 0.78,
            "route_reason": "simple_chat_fast_path" if fast_path_chat else "model_primary_chat",
        }

    if primary == "SCHEMA":
        # SCHEMA 类专走 db_list_tables / kb_search_tables，不进知识库 RAG，
        # 也不需要 needs_data 触发 DataAnalysisEngine。
        return {
            "needs_kb": False,
            "needs_data": False,
            "mix_mode": None,
            "confidence": 0.97,
            "route_reason": "schema_keyword_fast_path",
        }

    needs_kb = primary == "RAG"
    needs_data = primary == "DATA"
    route_reason = "model_primary_rag" if primary == "RAG" else "model_primary_data"
    confidence = 0.84 if primary == "RAG" else 0.82
    mix_mode: Optional[str] = None

    # 明显同时提到了制度/规则与分析/检查/异常等数据任务，提升为混合能力。
    if has_kb_signal and has_data_signal:
        needs_kb = True
        needs_data = True
        confidence = max(confidence, 0.9)
        if any(hint in normalized for hint in _DATA_THEN_KB_HINTS):
            mix_mode = "data_then_kb"
            route_reason = "query_requests_data_first_then_policy_check"
        elif any(hint in normalized for hint in _KB_THEN_DATA_HINTS):
            mix_mode = "kb_then_data"
            route_reason = "query_requests_policy_guided_analysis"
        else:
            mix_mode = "agent_decides"
            route_reason = "query_has_policy_and_data_signals"
    elif primary == "RAG" and has_data_signal:
        # 模型给了 RAG，但 query 中存在明确数据执行词，保留知识库主路由，同时暴露数据能力。
        needs_data = True
        mix_mode = "kb_then_data"
        confidence = max(confidence, 0.76)
        route_reason = "rag_primary_with_data_followup_signal"
    elif primary == "DATA" and has_kb_signal:
        # 模型给了 DATA，但 query 中同时带规则/制度词，按混合场景处理更稳。
        needs_kb = True
        mix_mode = "kb_then_data"
        confidence = max(confidence, 0.76)
        route_reason = "data_primary_with_policy_signal"

    # domain / logic 本身也增强数据能力判断。
    if primary == "DATA" or domain or logic:
        needs_data = True

    return {
        "needs_kb": needs_kb,
        "needs_data": needs_data,
        "mix_mode": mix_mode,
        "confidence": confidence,
        "route_reason": route_reason,
    }


def classify_query(user_query: str) -> IntentResult:
    """
    对用户查询进行三维意图分类。

    Args:
        user_query: 用户输入的查询问题

    Returns:
        IntentResult 包含 primary / domain / logic 三个维度

    Raises:
        Exception: API 调用失败时抛出
    """
    try:
        if looks_like_schema_query(user_query):
            result = IntentResult(
                primary="SCHEMA",
                domain=None,
                logic=None,
                **_infer_capability_signals(
                    user_query,
                    primary="SCHEMA",
                ),
            )
            logger.info("[Router] 命中 SCHEMA 元信息快速路径")
            return result

        if looks_like_simple_chat_query(user_query):
            result = IntentResult(
                primary="CHAT",
                domain=None,
                logic=None,
                **_infer_capability_signals(
                    user_query,
                    primary="CHAT",
                    fast_path_chat=True,
                ),
            )
            logger.info("[Router] 命中纯聊天快速路径")
            return result

        client = _get_client()
        response = client.chat.completions.create(
            model=get_model(ModelRole.ROUTE),
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_query},
            ],
            temperature=0.1,
            max_tokens=200,
            timeout=get_timeout(ModelRole.ROUTE),
            response_format={"type": "json_object"},
        )

        raw = response.choices[0].message.content.strip()
        logger.debug(f"[Router] 原始响应: {raw}")

        # 提取 JSON（防止模型在 JSON 外附加说明文字）
        match = re.search(r"\{.*?\}", raw, re.DOTALL)
        if not match:
            raise ValueError(f"响应中未找到 JSON: {raw}")

        data = json.loads(match.group())

        primary = data.get("primary", "DATA").upper()
        if primary not in ("CHAT", "RAG", "DATA", "SCHEMA"):
            logger.warning(f"[Router] 无效的 primary 值 '{primary}'，回退到 DATA")
            primary = "DATA"

        raw_domain = data.get("domain")
        domain = None
        if raw_domain and primary == "DATA":
            raw_domain = raw_domain.upper()
            if raw_domain in Domain._value2member_map_:
                domain = raw_domain

        raw_logic = data.get("logic")
        logic = None
        if raw_logic and primary == "DATA":
            raw_logic = raw_logic.upper()
            if raw_logic in LogicPattern._value2member_map_:
                logic = raw_logic

        result = IntentResult(
            primary=primary,
            domain=domain,
            logic=logic,
            **_infer_capability_signals(
                user_query,
                primary=primary,
                domain=domain,
                logic=logic,
            ),
        )
        logger.info(f"[Router] 分类结果: primary={primary}, domain={domain}, logic={logic}")
        return result

    except Exception as e:
        logger.error(f"[Router] 分类失败，回退到 DATA: {e}")
        # 降级：保证系统不崩溃
        return IntentResult(
            primary="DATA",
            domain=None,
            logic=None,
            **_infer_capability_signals(
                user_query,
                primary="DATA",
                domain=None,
                logic=None,
            ),
        )


# ─── 向后兼容包装 ──────────────────────────────────────────────────────────────

def get_intent(user_query: str) -> str:
    """
    向后兼容接口，仅返回主意图。

    新代码请改用 classify_query()。
    """
    return classify_query(user_query).primary


def route_query(user_query: str) -> dict:
    """
    完整路由函数，返回三维分类结果字典。

    Returns::

        {
            "query"  : str,
            "primary": "CHAT" | "RAG" | "DATA",
            "domain" : str | None,
            "logic"  : str | None,
            "needs_kb": bool,
            "needs_data": bool,
            "mix_mode": str | None,
            "confidence": float,
            "route_reason": str,
            "handler": str,
            "domain_context": str,
            "logic_context" : str,
        }
    """
    result = classify_query(user_query)

    return {
        "query":          user_query,
        "primary":        result.primary,
        "domain":         result.domain,
        "logic":          result.logic,
        "needs_kb":       result.needs_kb,
        "needs_data":     result.needs_data,
        "mix_mode":       result.mix_mode,
        "confidence":     result.confidence,
        "route_reason":   result.route_reason,
        "handler":        (
            "CHAT Handler" if result.primary == "CHAT"
            else "RAG Handler" if result.primary == "RAG"
            else "SCHEMA Handler" if result.primary == "SCHEMA"
            else "DATA Handler"
        ),
        "domain_context": result.domain_context,
        "logic_context":  result.logic_context,
    }


# ─── 快速测试 ──────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    test_cases = [
        # RAG
        ("公司的请假流程是怎样的？",            "RAG", None,      None),
        ("查阅加班补偿制度",                    "RAG", None,      None),
        # DATA - FINANCE
        ("分析本季度各产品线的毛利率构成",       "DATA", "FINANCE", "COMPOSITION"),
        ("今年预算执行率对比去年完成情况",        "DATA", "FINANCE", "ACHIEVING"),
        # DATA - GROWTH
        ("查看新用户注册到首次付费的转化漏斗",    "DATA", "GROWTH",  "FLOW"),
        ("过去12个月用户留存率趋势",             "DATA", "GROWTH",  "TREND"),
        # DATA - HR
        ("各部门薪资分布和离群值分析",            "DATA", "HR",     "DISTRIBUTION"),
        ("分析员工职级与绩效的相关性",            "DATA", "HR",     "CORRELATION"),
        # DATA - GOVT
        ("各区县政务办件完成率与目标值对比",      "DATA", "GOVT",   "ACHIEVING"),
    ]

    print("=" * 72)
    print("意图识别路由器 — 二维分类测试")
    print("=" * 72)
    passed = failed = 0
    for query, exp_primary, exp_domain, exp_logic in test_cases:
        r = classify_query(query)
        ok_p = r.primary == exp_primary
        ok_d = (r.domain == exp_domain) or exp_domain is None
        ok_l = (r.logic == exp_logic) or exp_logic is None
        ok = ok_p and ok_d and ok_l
        status = "✓" if ok else "✗"
        if ok:
            passed += 1
        else:
            failed += 1
        print(
            f"  {status} [{r.primary:4s}|{str(r.domain):8s}|{str(r.logic):14s}]  "
            f"{'期望='+exp_primary+'|'+str(exp_domain)+'|'+str(exp_logic) if not ok else ''}  "
            f"{query[:40]}"
        )
    print(f"\n通过: {passed}/{len(test_cases)}")
