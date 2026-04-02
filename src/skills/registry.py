"""
Skill 注册表（OpenAI function calling 兼容格式）

每个 Skill 定义：
  name          slug，唯一标识（同时作为 tool function name，可含连字符）
  display_name  UI 显示名称
  description   简短描述（同时作为 tool description）
  icon          Lucide 图标名（前端）
  category      分类标签
  requires_file 是否需要已上传的数据文件
  auto_trigger  是否在文件上传成功后自动触发
  parameters    JSON Schema（OpenAI function calling 标准格式）
                properties 中每个字段可携带扩展元数据：
                  x-label           UI 标签（前端 SkillPicker 显示）
                  x-placeholder     输入提示（前端 SkillPicker 显示）
                  x-clause-key      可选从句 key（注入 args 供 prompt_template 使用）
                  x-clause-template 从句模板，{value} 替换为实际值；值为空时从句为空字符串
  prompt_template  发送给 Agent 的 prompt，{arg_name} 和 {clause_key} 为占位符
"""

from typing import Any, Dict, List

SKILLS: List[Dict[str, Any]] = [
    {
        "name": "data-profiler",
        "display_name": "数据速览",
        "description": (
            "生成数据画像：行列概况、每列数据类型与非空率、数值列统计摘要、"
            "分类列 Top 5，并推荐 2-3 个可直接分析的问题"
        ),
        "icon": "scan-eye",
        "category": "数据准备",
        "requires_file": True,
        "auto_trigger": False,
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
        },
        "prompt_template": (
            "请对当前数据文件生成一份数据画像，包含：\n"
            "1. 数据概况（行数、列数、文件大小、时间跨度如有）\n"
            "2. 每列的数据类型、非空率、唯一值数量\n"
            "3. 数值列的统计摘要（均值、中位数、最大/最小值）\n"
            "4. 分类列的 Top 5 值及占比\n"
            "5. 用一段大白话告诉我这份数据最显著的特征，以及最适合做哪类分析\n"
            "最后推荐 2-3 个可以直接分析的问题。"
        ),
    },
    {
        "name": "dimension-slicer",
        "display_name": "维度对比",
        "description": (
            "按指定维度切分数据，计算各组指标差异与排名，"
            "生成对比图表并给出最大差距的关键结论"
        ),
        "icon": "bar-chart-2",
        "category": "数据分析",
        "requires_file": True,
        "auto_trigger": False,
        "parameters": {
            "type": "object",
            "properties": {
                "dimension": {
                    "type": "string",
                    "description": "对比维度（分组字段），如：班级、部门、地区、销售员",
                    "x-label": "对比维度",
                    "x-placeholder": "例如：班级、部门、地区、销售员",
                },
                "metric": {
                    "type": "string",
                    "description": "分析指标（数值字段），如：销售额、平均分、出勤率、利润",
                    "x-label": "分析指标",
                    "x-placeholder": "例如：销售额、平均分、出勤率、利润",
                },
                "period": {
                    "type": "string",
                    "description": "时间周期过滤（可选），如：2026年Q1、上个月、近30天",
                    "x-label": "时间周期（可选）",
                    "x-placeholder": "例如：2026年Q1、上个月、近30天",
                    "x-clause-key": "period_clause",
                    "x-clause-template": "（{value}期间）",
                },
            },
            "required": ["dimension", "metric"],
        },
        "prompt_template": (
            "请按「{dimension}」维度，对比分析各组的「{metric}」差异{period_clause}。\n"
            "要求：\n"
            "1. 生成对比图表（分组柱状图或折线图）\n"
            "2. 计算各组均值、排名，标出最高组和最低组\n"
            "3. 给出一句关键结论，说明差距最大的是哪两组、差距有多大"
        ),
    },
    {
        "name": "anomaly-detective",
        "display_name": "异常排查",
        "description": (
            "找出偏离正常范围的数据点：列出前5条异常记录、偏差幅度，"
            "并生成排序图或分布图"
        ),
        "icon": "search-x",
        "category": "数据分析",
        "requires_file": True,
        "auto_trigger": False,
        "parameters": {
            "type": "object",
            "properties": {
                "target": {
                    "type": "string",
                    "description": "排查目标，描述要找的异常，如：哪个学生退步最严重、哪个部门超支最多",
                    "x-label": "排查目标",
                    "x-placeholder": "例如：哪个学生退步最严重、哪个部门超支最多",
                },
                "reference": {
                    "type": "string",
                    "description": "参考基准（可选），如：上个月、平均值、80分及格线",
                    "x-label": "参考基准（可选）",
                    "x-placeholder": "例如：上个月、平均值、80分及格线",
                    "x-clause-key": "reference_clause",
                    "x-clause-template": "，参考基准为{value}",
                },
            },
            "required": ["target"],
        },
        "prompt_template": (
            "请帮我排查：{target}{reference_clause}。\n"
            "要求：\n"
            "1. 找出排名最差的前5条记录，列出具体数值\n"
            "2. 说明偏差幅度（与均值或基准的差距）\n"
            "3. 如果能看出原因，指出最可能的问题所在\n"
            "4. 生成直观的排序图或分布图"
        ),
    },
]

# 按 name 建立快速索引
SKILL_INDEX: Dict[str, Dict[str, Any]] = {s["name"]: s for s in SKILLS}


def render_prompt(skill_name: str, args: Dict[str, str]) -> str:
    """
    将用户填入的参数渲染为最终 prompt。

    从 parameters.properties 中读取 x-clause-key / x-clause-template，
    自动处理可选参数的从句占位符，无需硬编码每个 Skill 的特殊逻辑。
    """
    skill = SKILL_INDEX.get(skill_name)
    if not skill:
        raise ValueError(f"未知 skill: {skill_name}")

    template: str = skill["prompt_template"]
    args = dict(args)  # 浅拷贝，不修改调用方的 dict

    # 遍历所有属性，处理带 x-clause-key 的可选从句
    for prop_name, prop_def in skill["parameters"]["properties"].items():
        clause_key = prop_def.get("x-clause-key")
        clause_tmpl = prop_def.get("x-clause-template")
        if clause_key and clause_tmpl:
            val = args.get(prop_name, "").strip()
            args[clause_key] = clause_tmpl.replace("{value}", val) if val else ""

    # 替换所有占位符
    for key, val in args.items():
        template = template.replace("{" + key + "}", val)

    return template


def to_tool_schema(skill: Dict[str, Any]) -> Dict[str, Any]:
    """
    将 Skill 定义转为 OpenAI function calling tool schema。

    x-* 扩展字段保留在 properties 中（JSON Schema 标准扩展机制），
    供前端读取 UI 元数据（label / placeholder）。
    兼容 OpenAI、Anthropic、LangChain、MCP 等所有支持 function calling 的框架。
    """
    return {
        "type": "function",
        "function": {
            "name": skill["name"],
            "description": skill["description"],
            "parameters": skill["parameters"],
        },
    }
