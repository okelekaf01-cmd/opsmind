"""生成多领域测试数据文件，用于 OpsMind 功能验收测试。"""

import os
import numpy as np
import pandas as pd
from datetime import date, timedelta

rng = np.random.default_rng(42)
OUT = "data/testdata"
os.makedirs(OUT, exist_ok=True)

# ── 1. 零售销售明细 ────────────────────────────────────────────────
regions  = ["华东", "华南", "华北", "西南", "东北"]
channels = ["线上", "线下门店", "分销商"]
products = ["手机壳", "充电宝", "耳机", "数据线", "支架", "鼠标垫", "键盘膜"]
n = 500
start = date(2024, 1, 1)
dates = [start + timedelta(days=int(d)) for d in rng.integers(0, 365, n)]
df1 = pd.DataFrame({
    "日期":    dates,
    "区域":    rng.choice(regions, n),
    "渠道":    rng.choice(channels, n),
    "产品":    rng.choice(products, n),
    "销售数量": rng.integers(10, 200, n),
    "单价":    rng.choice([29.9, 49.9, 99, 129, 19.9, 9.9, 39.9], n),
    "折扣率":  rng.uniform(0.7, 1.0, n).round(2),
    "销售员":  ["销售" + str(i) for i in rng.integers(1, 16, n)],
})
df1["销售额"] = (df1["销售数量"] * df1["单价"] * df1["折扣率"]).round(2)
df1["利润额"] = (df1["销售额"] * rng.uniform(0.15, 0.45, n)).round(2)
df1.to_csv(f"{OUT}/sales_retail_detail_2024.csv", index=False, encoding="utf-8-sig")
print(f"sales_retail_detail_2024.csv  {df1.shape}")

# ── 2. 高中成绩单 ──────────────────────────────────────────────────
classes  = ["高三1班", "高三2班", "高三3班", "高三4班"]
subjects = ["语文", "数学", "英语", "物理", "化学", "生物", "历史", "地理"]
n = 180
df2 = pd.DataFrame({
    "姓名": ["同学" + str(i).zfill(3) for i in range(1, n + 1)],
    "班级": rng.choice(classes, n),
    "性别": rng.choice(["男", "女"], n),
})
for s in subjects:
    base = rng.normal(78, 14, n).clip(30, 150)
    if s == "数学":  base *= 0.92
    if s == "物理":  base *= 0.88
    df2[s] = base.round(1)
df2["总分"] = df2[subjects].sum(axis=1).round(1)
df2["排名"] = df2["总分"].rank(ascending=False, method="min").astype(int)
for s in ["物理", "化学"]:              # 缺考模拟
    df2.loc[rng.choice(n, 9, replace=False), s] = np.nan
df2.to_csv(f"{OUT}/education_highschool_scores.csv", index=False, encoding="utf-8-sig")
print(f"education_highschool_scores.csv  {df2.shape}")

# ── 3. 月度利润表（3年）─────────────────────────────────────────
months = pd.date_range("2022-01", periods=36, freq="MS")
base_rev = 1_200_000
growth = np.cumprod(rng.uniform(0.97, 1.06, 36))
df3 = pd.DataFrame({"月份": months.strftime("%Y-%m")})
df3["营业收入"] = (base_rev * growth + rng.normal(0, 30000, 36)).round(0)
df3["营业成本"] = (df3["营业收入"] * rng.uniform(0.52, 0.62, 36)).round(0)
df3["毛利润"]   = df3["营业收入"] - df3["营业成本"]
df3["销售费用"] = (df3["营业收入"] * rng.uniform(0.08, 0.13, 36)).round(0)
df3["管理费用"] = (df3["营业收入"] * rng.uniform(0.04, 0.07, 36)).round(0)
df3["研发费用"] = (df3["营业收入"] * rng.uniform(0.02, 0.05, 36)).round(0)
df3["营业利润"] = df3["毛利润"] - df3["销售费用"] - df3["管理费用"] - df3["研发费用"]
df3["净利润"]   = (df3["营业利润"] * rng.uniform(0.72, 0.82, 36)).round(0)
df3["毛利率%"]  = (df3["毛利润"] / df3["营业收入"] * 100).round(2)
df3["净利率%"]  = (df3["净利润"] / df3["营业收入"] * 100).round(2)
df3.to_excel(f"{OUT}/finance_income_statement_2022_2024.xlsx", index=False)
print(f"finance_income_statement_2022_2024.xlsx  {df3.shape}")

# ── 4. HR 员工档案 ────────────────────────────────────────────────
depts  = ["技术部", "产品部", "销售部", "市场部", "运营部", "财务部", "人力资源部"]
levels = ["P3", "P4", "P5", "P6", "P7", "M1", "M2"]
n = 200
hire_dates = [date(2018, 1, 1) + timedelta(days=int(d)) for d in rng.integers(0, 2557, n)]
df4 = pd.DataFrame({
    "员工ID":   ["EMP" + str(i).zfill(4) for i in range(1, n + 1)],
    "部门":     rng.choice(depts, n),
    "职级":     rng.choice(levels, n, p=[0.20, 0.25, 0.20, 0.15, 0.10, 0.07, 0.03]),
    "性别":     rng.choice(["男", "女"], n, p=[0.58, 0.42]),
    "年龄":     rng.integers(22, 48, n),
    "入职日期": hire_dates,
    "月薪":     rng.integers(8000, 45000, n),
    "绩效评级": rng.choice(["A", "B+", "B", "C", "D"], n, p=[0.10, 0.20, 0.45, 0.20, 0.05]),
    "是否离职": rng.choice([0, 1], n, p=[0.82, 0.18]),
    "学历":     rng.choice(["专科", "本科", "硕士", "博士"], n, p=[0.10, 0.55, 0.30, 0.05]),
})
df4["司龄(年)"] = [(date(2025, 6, 1) - d).days // 365 for d in hire_dates]
df4.to_excel(f"{OUT}/hr_employee_profile.xlsx", index=False)
print(f"hr_employee_profile.xlsx  {df4.shape}")

# ── 5. 电商用户行为漏斗 ───────────────────────────────────────────
n = 300
order_amounts = [0] * 186 + list(rng.integers(30, 800, 114).tolist())
rng.shuffle(order_amounts)
df5 = pd.DataFrame({
    "用户ID":    ["U" + str(i).zfill(5) for i in range(1, n + 1)],
    "来源渠道":  rng.choice(["搜索引擎", "社交媒体", "直播带货", "品牌广告", "老客推荐"], n,
                             p=[0.30, 0.25, 0.20, 0.15, 0.10]),
    "设备类型":  rng.choice(["iOS", "Android", "PC"], n, p=[0.38, 0.42, 0.20]),
    "城市等级":  rng.choice(["一线", "新一线", "二线", "三线及以下"], n, p=[0.20, 0.25, 0.30, 0.25]),
    "访问页面数": rng.integers(1, 30, n),
    "停留时长(分)": rng.exponential(8, n).clip(0.5, 60).round(1),
    "加购件数":  rng.choice([0, 0, 0, 1, 1, 2, 3, 4, 5], n),
    "是否下单":  rng.choice([0, 1], n, p=[0.62, 0.38]),
    "订单金额":  order_amounts,
    "是否复购":  rng.choice([0, 1], n, p=[0.75, 0.25]),
    "用户评分":  rng.choice([np.nan, 1, 2, 3, 4, 5], n, p=[0.50, 0.02, 0.03, 0.10, 0.20, 0.15]),
})
df5.to_csv(f"{OUT}/ecommerce_user_funnel.csv", index=False, encoding="utf-8-sig")
print(f"ecommerce_user_funnel.csv  {df5.shape}")

# ── 6. 供应链库存（含异常值）────────────────────────────────────
n = 120
df6 = pd.DataFrame({
    "SKU编号":      ["SKU-" + str(i).zfill(4) for i in range(1, n + 1)],
    "品类":         rng.choice(["3C配件", "服装", "食品", "家居", "美妆"], n),
    "仓库":         rng.choice(["华东仓", "华南仓", "华北仓", "西部仓"], n),
    "期初库存":     rng.integers(50, 1000, n),
    "本期入库":     rng.integers(0, 500, n),
    "本期出库":     rng.integers(0, 600, n),
    "库存成本(元/件)": rng.uniform(5, 200, n).round(2),
    "滞销天数":     rng.integers(0, 180, n),
    "过期风险":     rng.choice(["无", "低", "中", "高"], n, p=[0.50, 0.25, 0.15, 0.10]),
})
df6["期末库存"] = (df6["期初库存"] + df6["本期入库"] - df6["本期出库"]).clip(0)
df6.loc[rng.choice(n, 5, replace=False), "期末库存"] = rng.integers(2000, 5000, 5)
df6.loc[rng.choice(n, 3, replace=False), "库存成本(元/件)"] = rng.uniform(800, 2000, 3).round(2)
df6.to_excel(f"{OUT}/supply_chain_inventory.xlsx", index=False)
print(f"supply_chain_inventory.xlsx  {df6.shape}")

# ── 7. IT 运维指标时序（含毛刺）─────────────────────────────────
n = 720
ts = pd.date_range("2025-01-01", periods=n, freq="h")
df7 = pd.DataFrame({"时间戳": ts})
df7["服务器"]    = rng.choice(["web-01", "web-02", "db-01", "cache-01"], n)
df7["CPU使用率%"] = rng.normal(42, 18, n).clip(2, 100).round(1)
df7["内存使用率%"] = rng.normal(61, 12, n).clip(10, 100).round(1)
df7["磁盘使用率%"] = rng.normal(54, 8,  n).clip(10, 100).round(1)
df7["每秒请求数"]  = rng.integers(80, 1200, n)
df7["错误率%"]    = rng.exponential(0.8, n).clip(0, 20).round(2)
df7["响应延迟ms"]  = rng.lognormal(5.5, 0.6, n).clip(10, 3000).round(1)
spike_idx = rng.choice(n, 15, replace=False)
df7.loc[spike_idx, "CPU使用率%"] = rng.uniform(88, 100, 15).round(1)
df7.loc[spike_idx, "响应延迟ms"] = rng.uniform(1500, 3000, 15).round(1)
df7.to_csv(f"{OUT}/ops_server_metrics.csv", index=False, encoding="utf-8-sig")
print(f"ops_server_metrics.csv  {df7.shape}")

# ── 8. 项目进度甘特（PROCESS 场景）───────────────────────────────
project_tasks = [
    ("需求调研", "需求阶段", "2025-03-01", "2025-03-10", "张伟", "完成"),
    ("原型设计", "设计阶段", "2025-03-08", "2025-03-20", "李娜", "完成"),
    ("UI视觉稿", "设计阶段", "2025-03-15", "2025-03-28", "王芳", "完成"),
    ("前端开发", "开发阶段", "2025-03-25", "2025-04-20", "赵磊", "进行中"),
    ("后端API", "开发阶段", "2025-03-20", "2025-04-18", "陈浩", "进行中"),
    ("数据库设计", "开发阶段", "2025-03-18", "2025-03-30", "刘洋", "完成"),
    ("单元测试", "测试阶段", "2025-04-15", "2025-04-28", "周静", "未开始"),
    ("集成测试", "测试阶段", "2025-04-25", "2025-05-05", "吴超", "未开始"),
    ("UAT验收", "验收阶段", "2025-05-05", "2025-05-12", "郑明", "未开始"),
    ("上线部署", "发布阶段", "2025-05-12", "2025-05-15", "张伟", "未开始"),
    ("文档整理", "收尾阶段", "2025-05-10", "2025-05-20", "李娜", "未开始"),
    ("培训推广", "收尾阶段", "2025-05-18", "2025-05-25", "王芳", "未开始"),
]
df8 = pd.DataFrame(project_tasks, columns=["任务名称", "阶段", "开始日期", "结束日期", "负责人", "状态"])
df8["计划天数"] = (pd.to_datetime(df8["结束日期"]) - pd.to_datetime(df8["开始日期"])).dt.days
df8.to_csv(f"{OUT}/project_gantt_schedule.csv", index=False, encoding="utf-8-sig")
print(f"project_gantt_schedule.csv  {df8.shape}")

print()
print("全部生成完毕 ->", os.path.abspath(OUT))
for f in sorted(os.listdir(OUT)):
    size = os.path.getsize(f"{OUT}/{f}")
    print(f"  {f:<45} {size // 1024:>4} KB")
