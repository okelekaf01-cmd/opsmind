"""
意图识别路由器 — 二维分类版

纵向（业务领域 Domain）× 横向（分析逻辑 Logic）双维度识别，
为 chart_recommender 和 LLM 提示词注入精准的业务上下文。

分类结构：
    primary  : "RAG" | "DATA"          —— 一级路由（不变）
    domain   : FINANCE | GROWTH | HR | GOVT | null  —— 四大业务领域
    logic    : ACHIEVING | COMPOSITION | FLOW | DISTRIBUTION | TREND | CORRELATION
             | COMPARISON | GEOSPATIAL | QUALITY | PROCESS | null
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

load_dotenv()
logger = logging.getLogger(__name__)

# ─── 客户端 ────────────────────────────────────────────────────────────────────
client = OpenAI(
    api_key=os.getenv("DEEPSEEK_API_KEY"),
    base_url=os.getenv("DEEPSEEK_API_BASE"),
)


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
    primary: str                      # "RAG" 或 "DATA"
    domain: Optional[str] = None      # Domain 枚举值，可为 None
    logic: Optional[str] = None       # LogicPattern 枚举值，可为 None
    confidence: float = 1.0           # 分类置信度 0~1（domain/logic 维度）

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
            "confidence": self.confidence,
        }


# ─── 核心分类函数 ──────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = """你是一个企业智能运营助手的意图识别专家，负责对用户查询进行三维分类。

【分类维度 1 — primary（必填）】
- RAG  : 查询制度/流程/文档/规则/政策/话术等知识性问题
- DATA : 统计数据/分析表格/生成图表/对比数值/趋势分析等数据处理类任务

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
{"primary":"DATA","domain":"HR","logic":"DISTRIBUTION","confidence":0.9}

【confidence 说明】
- 取值 0.0~1.0，表示你对 domain 和 logic 判断的把握程度
- 查询中明确出现领域关键词（如"薪资""转化率""审批"）→ 0.85~1.0
- 查询较通用、可跨领域（如"帮我分析数据"）→ 0.4~0.6
- 完全无法判断 domain/logic 时填 null，confidence 填 0.3 以下
"""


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
        response = client.chat.completions.create(
            model="deepseek-chat",
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_query},
            ],
            temperature=0.1,
            max_tokens=80,
        )

        raw = response.choices[0].message.content.strip()
        logger.debug(f"[Router] 原始响应: {raw}")

        # 提取 JSON（防止模型在 JSON 外附加说明文字）
        match = re.search(r"\{.*?\}", raw, re.DOTALL)
        if not match:
            raise ValueError(f"响应中未找到 JSON: {raw}")

        data = json.loads(match.group())

        primary = data.get("primary", "DATA").upper()
        if primary not in ("RAG", "DATA"):
            logger.warning(f"[Router] 无效的 primary 值 '{primary}'，回退到 DATA")
            primary = "DATA"

        raw_domain = data.get("domain")
        domain = None
        if raw_domain:
            raw_domain = raw_domain.upper()
            if raw_domain in Domain._value2member_map_:
                domain = raw_domain

        raw_logic = data.get("logic")
        logic = None
        if raw_logic:
            raw_logic = raw_logic.upper()
            if raw_logic in LogicPattern._value2member_map_:
                logic = raw_logic

        raw_conf = data.get("confidence")
        try:
            confidence = float(raw_conf) if raw_conf is not None else 1.0
            confidence = max(0.0, min(1.0, confidence))
        except (TypeError, ValueError):
            confidence = 1.0

        result = IntentResult(primary=primary, domain=domain, logic=logic, confidence=confidence)
        logger.info(
            f"[Router] 分类结果: primary={primary}, domain={domain}, "
            f"logic={logic}, confidence={confidence:.2f}"
        )
        return result

    except Exception as e:
        logger.error(f"[Router] 分类失败，回退到 DATA: {e}")
        # 降级：保证系统不崩溃
        return IntentResult(primary="DATA", domain=None, logic=None)


# ─── 向后兼容包装 ──────────────────────────────────────────────────────────────

def get_intent(user_query: str) -> str:
    """
    向后兼容接口，仅返回 'RAG' 或 'DATA'。

    新代码请改用 classify_query()。
    """
    return classify_query(user_query).primary


def route_query(user_query: str) -> dict:
    """
    完整路由函数，返回三维分类结果字典。

    Returns::

        {
            "query"  : str,
            "primary": "RAG" | "DATA",
            "domain" : str | None,
            "logic"  : str | None,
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
        "handler":        "RAG Handler" if result.primary == "RAG" else "DATA Handler",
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
