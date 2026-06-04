'use client'

import { useEffect, useState } from 'react'
import { useRouter } from 'next/navigation'
import { motion } from 'framer-motion'
import { isAuthenticated } from '@/lib/auth'
import LandingEChart, { AXIS_STYLE } from '@/components/landing/LandingEChart'

// ── Hero chart ─────────────────────────────────────────────────

const HERO_CHART = {
  grid: { top: 8, right: 12, bottom: 24, left: 8, containLabel: true },
  tooltip: {
    trigger: 'axis',
    backgroundColor: 'rgba(12,12,14,0.97)',
    borderColor: 'rgba(255,255,255,0.06)',
    textStyle: { color: '#d4d4d8', fontSize: 11 },
    formatter: (params: unknown[]) =>
      (params as { marker: string; seriesName: string; value: number }[])
        .map(p => `${p.marker}${p.seriesName}：<b>¥${p.value.toLocaleString()}</b>`)
        .join('<br/>'),
  },
  xAxis: { type: 'category', data: ['门店A','门店B','门店C','门店D','门店E','门店F','门店G'], ...AXIS_STYLE },
  yAxis: { type: 'value', ...AXIS_STYLE, axisLabel: { ...AXIS_STYLE.axisLabel, formatter: (v: number) => `¥${(v/1000).toFixed(0)}k` } },
  series: [
    {
      name: '真实毛利', type: 'line', smooth: true,
      data: [8400,6800,7200,5500,4100,3800,3200],
      lineStyle: { color: '#60a5fa', width: 2 }, itemStyle: { color: '#60a5fa' }, showSymbol: false,
      areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1,
        colorStops: [{ offset: 0, color: 'rgba(96,165,250,0.2)' },{ offset: 1, color: 'rgba(96,165,250,0)' }] } },
    },
    {
      name: '剔除补贴后', type: 'line', smooth: true,
      data: [6100,5200,5400,3900,3100,2600,2200],
      lineStyle: { color: '#34d399', width: 1.5 }, itemStyle: { color: '#34d399' }, showSymbol: false,
      areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1,
        colorStops: [{ offset: 0, color: 'rgba(52,211,153,0.12)' },{ offset: 1, color: 'rgba(52,211,153,0)' }] } },
    },
  ],
}

// ── Typewriter component ───────────────────────────────────────

const QUERIES = [
  '把销售、退货、补贴三张表关联，算真实毛利',
  '这个数仓里哪个门店连续 3 个月下滑？',
  '用 Q3 的口径，重算今年各渠道同比',
]

function TypewriterBubble() {
  const [qi, setQi] = useState(0)
  const [len, setLen] = useState(0)
  const [erasing, setErasing] = useState(false)

  useEffect(() => {
    const q = QUERIES[qi]
    if (!erasing) {
      if (len < q.length) {
        const t = setTimeout(() => setLen(l => l + 1), 46)
        return () => clearTimeout(t)
      }
      const t = setTimeout(() => setErasing(true), 2000)
      return () => clearTimeout(t)
    } else {
      if (len > 0) {
        const t = setTimeout(() => setLen(l => l - 1), 18)
        return () => clearTimeout(t)
      }
      setErasing(false)
      setQi(i => (i + 1) % QUERIES.length)
    }
  }, [len, erasing, qi])

  const text = QUERIES[qi].slice(0, len)
  const complete = !erasing && len === QUERIES[qi].length

  return (
    // 固定高度预留：避免气泡换行 / 状态行显隐导致整页高度跳动
    <div className="flex flex-col gap-2 mt-2 h-[92px]">
      <div className="flex justify-end">
        <div className="inline-block max-w-[90%] rounded-2xl rounded-tr-sm border border-blue-400/15 bg-blue-950/25 px-4 py-2.5 text-sm text-zinc-100 min-h-[42px]">
          {text}
          <span className="inline-block ml-0.5 h-[0.85em] w-0.5 bg-blue-300/80 align-middle" style={{ animation: 'blink 0.9s step-end infinite' }} />
        </div>
      </div>
      {/* 始终渲染并占位，仅用 opacity 切换显隐 */}
      <div className="flex items-center gap-2 transition-opacity duration-200" style={{ opacity: complete ? 1 : 0 }}>
        <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 shadow-[0_0_5px_rgba(52,211,153,0.9)]" />
        <span className="text-[11px] text-zinc-500">Agent 正在拆解任务…</span>
        {[0,1,2].map(i => (
          <span key={i} className="h-1 w-1 rounded-full bg-zinc-600" style={{ animation: `dot-pulse 1.2s ${i*0.2}s ease-in-out infinite` }} />
        ))}
      </div>
    </div>
  )
}

// ── Chart gallery thumbnails ───────────────────────────────────

function ChartThumb({ type }: { type: string }) {
  const p = { viewBox: '0 0 64 40', width: '100%', height: '100%', fill: 'none' as const }
  switch (type) {
    case 'line':
      return (<svg {...p}><polyline points="4,28 15,20 25,24 35,12 45,16 60,6" stroke="#60a5fa" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>)
    case 'area':
      return (<svg {...p}><path d="M4,28 L15,21 L25,24 L35,13 L45,17 L60,8 L60,34 L4,34 Z" fill="rgba(52,211,153,0.18)" /><path d="M4,28 L15,21 L25,24 L35,13 L45,17 L60,8" stroke="#34d399" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" /></svg>)
    case 'bar':
      return (<svg {...p}>{[14,22,12,28,18].map((h,i)=><rect key={i} x={7+i*11} y={34-h} width="7" height={h} rx="1.2" fill="#60a5fa" fillOpacity={i===3?0.95:0.45} />)}</svg>)
    case 'grouped':
      return (<svg {...p}>{[16,10,20].map((h,i)=><rect key={`a${i}`} x={9+i*18} y={34-h} width="6" height={h} rx="1" fill="#60a5fa" fillOpacity="0.75" />)}{[22,14,12].map((h,i)=><rect key={`b${i}`} x={16+i*18} y={34-h} width="6" height={h} rx="1" fill="#34d399" fillOpacity="0.7" />)}</svg>)
    case 'pie':
      return (<svg {...p}><g transform="translate(32,20)"><circle r="14" fill="none" stroke="rgba(148,163,184,0.25)" strokeWidth="1" /><path d="M0,0 L0,-14 A14,14 0 0,1 13,-5 Z" fill="#60a5fa" fillOpacity="0.75" /><path d="M0,0 L13,-5 A14,14 0 0,1 2,14 Z" fill="#34d399" fillOpacity="0.7" /><path d="M0,0 L2,14 A14,14 0 0,1 0,-14 Z" fill="#a78bfa" fillOpacity="0.6" /></g></svg>)
    case 'treemap':
      return (<svg {...p}><rect x="4" y="6" width="32" height="17" rx="1.5" fill="#60a5fa" fillOpacity="0.7" /><rect x="4" y="25" width="32" height="9" rx="1.5" fill="#60a5fa" fillOpacity="0.4" /><rect x="39" y="6" width="21" height="11" rx="1.5" fill="#34d399" fillOpacity="0.6" /><rect x="39" y="19" width="21" height="15" rx="1.5" fill="#a78bfa" fillOpacity="0.55" /></svg>)
    case 'waterfall':
      return (<svg {...p}><rect x="5" y="20" width="8" height="14" rx="1" fill="#34d399" fillOpacity="0.7" /><rect x="17" y="14" width="8" height="7" rx="1" fill="#60a5fa" fillOpacity="0.7" /><rect x="29" y="9" width="8" height="6" rx="1" fill="#60a5fa" fillOpacity="0.7" /><rect x="41" y="15" width="8" height="6" rx="1" fill="#f87171" fillOpacity="0.7" /><rect x="53" y="9" width="8" height="25" rx="1" fill="#34d399" fillOpacity="0.5" /></svg>)
    case 'scatter':
      return (<svg {...p}>{[[10,26],[20,14],[28,22],[38,10],[30,30],[46,18],[52,27],[44,32]].map(([x,y],i)=><circle key={i} cx={x} cy={y} r="2.4" fill="#60a5fa" fillOpacity={i%2?0.5:0.85} />)}</svg>)
    case 'bubble':
      return (<svg {...p}>{[[14,24,5],[31,16,7],[44,26,4],[50,13,6],[24,31,3]].map(([x,y,r],i)=><circle key={i} cx={x} cy={y} r={r} fill="#a78bfa" fillOpacity="0.4" stroke="#a78bfa" strokeOpacity="0.6" />)}</svg>)
    case 'radar':
      return (<svg {...p}><g transform="translate(32,20)"><polygon points="0,-15 13,-7 9,12 -9,12 -13,-7" fill="none" stroke="rgba(148,163,184,0.25)" strokeWidth="1" /><polygon points="0,-11 9,-2 5,9 -7,7 -8,-4" fill="rgba(96,165,250,0.25)" stroke="#60a5fa" strokeWidth="1.4" /></g></svg>)
    case 'heatmap':
      return (<svg {...p}>{[0.2,0.55,0.85,0.35,0.6,0.25,0.9,0.45,0.3,0.7,0.4,0.8].map((o,i)=><rect key={i} x={10+(i%4)*12} y={8+Math.floor(i/4)*9} width="10" height="7" rx="1" fill="#f7cc8f" fillOpacity={o} />)}</svg>)
    case 'boxplot':
      return (<svg {...p}><line x1="18" y1="9" x2="18" y2="31" stroke="#60a5fa" strokeWidth="1.2" /><rect x="12" y="15" width="12" height="11" rx="1" fill="rgba(96,165,250,0.25)" stroke="#60a5fa" strokeWidth="1.2" /><line x1="12" y1="20" x2="24" y2="20" stroke="#60a5fa" strokeWidth="1.4" /><line x1="44" y1="11" x2="44" y2="33" stroke="#34d399" strokeWidth="1.2" /><rect x="38" y="17" width="12" height="10" rx="1" fill="rgba(52,211,153,0.22)" stroke="#34d399" strokeWidth="1.2" /><line x1="38" y1="22" x2="50" y2="22" stroke="#34d399" strokeWidth="1.4" /></svg>)
    case 'sankey':
      return (<svg {...p}><path d="M7,11 C26,11 26,14 59,14" stroke="#60a5fa" strokeWidth="6" strokeOpacity="0.32" /><path d="M7,23 C26,23 26,27 59,25" stroke="#34d399" strokeWidth="5" strokeOpacity="0.32" /><path d="M7,32 C26,32 26,31 59,32" stroke="#a78bfa" strokeWidth="4" strokeOpacity="0.32" /><rect x="4" y="7" width="3" height="29" rx="1" fill="#94a3b8" fillOpacity="0.5" /><rect x="59" y="10" width="3" height="26" rx="1" fill="#94a3b8" fillOpacity="0.5" /></svg>)
    case 'funnel':
      return (<svg {...p}>{[[40,6],[30,13],[20,20],[12,27]].map(([w,y],i)=><rect key={i} x={32-w/2} y={y} width={w} height="5" rx="1" fill="#60a5fa" fillOpacity={0.85-i*0.16} />)}</svg>)
    case 'gauge':
      return (<svg {...p}><path d="M10,33 A18,18 0 0,1 54,33" fill="none" stroke="rgba(148,163,184,0.25)" strokeWidth="4" strokeLinecap="round" /><path d="M10,33 A18,18 0 0,1 36,16" fill="none" stroke="#34d399" strokeWidth="4" strokeLinecap="round" /><line x1="32" y1="33" x2="40" y2="21" stroke="#fff" strokeWidth="1.6" strokeLinecap="round" /><circle cx="32" cy="33" r="2" fill="#fff" /></svg>)
    case 'pareto':
      return (<svg {...p}>{[20,15,10,7,5].map((h,i)=><rect key={i} x={7+i*11} y={34-h} width="7" height={h} rx="1" fill="#60a5fa" fillOpacity="0.45" />)}<polyline points="10,20 21,12 32,8 43,6 54,5" stroke="#f7cc8f" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" /></svg>)
    case 'gantt':
      return (<svg {...p}>{[[6,28],[16,22],[12,30],[26,24]].map(([x,w],i)=><rect key={i} x={x} y={8+i*7} width={w} height="4" rx="2" fill="#a78bfa" fillOpacity="0.65" />)}</svg>)
    case 'map':
      return (<svg {...p}><path d="M8,14 L24,10 L30,18 L22,28 L10,26 Z" fill="#60a5fa" fillOpacity="0.55" stroke="rgba(255,255,255,0.1)" /><path d="M30,18 L24,10 L40,8 L46,18 L36,24 Z" fill="#34d399" fillOpacity="0.5" stroke="rgba(255,255,255,0.1)" /><path d="M46,18 L40,8 L56,12 L54,26 L40,28 L36,24 Z" fill="#a78bfa" fillOpacity="0.5" stroke="rgba(255,255,255,0.1)" /><path d="M22,28 L36,24 L40,28 L34,34 L20,32 Z" fill="#f7cc8f" fillOpacity="0.5" stroke="rgba(255,255,255,0.1)" /></svg>)
    default:
      return null
  }
}

const GALLERY = [
  { key: 'line',      name: '折线图',   dim: '趋势' },
  { key: 'area',      name: '面积图',   dim: '趋势' },
  { key: 'bar',       name: '柱状图',   dim: '对比' },
  { key: 'grouped',   name: '分组柱',   dim: '对比' },
  { key: 'pie',       name: '饼图',     dim: '构成' },
  { key: 'treemap',   name: '矩形树图', dim: '构成' },
  { key: 'waterfall', name: '瀑布图',   dim: '构成' },
  { key: 'scatter',   name: '散点图',   dim: '相关' },
  { key: 'bubble',    name: '气泡图',   dim: '相关' },
  { key: 'radar',     name: '雷达图',   dim: '相关' },
  { key: 'heatmap',   name: '热力图',   dim: '相关' },
  { key: 'boxplot',   name: '箱线图',   dim: '分布' },
  { key: 'sankey',    name: '桑基图',   dim: '流向' },
  { key: 'funnel',    name: '漏斗图',   dim: '流向' },
  { key: 'gauge',     name: '仪表盘',   dim: '达成' },
  { key: 'pareto',    name: '帕累托',   dim: '质量' },
  { key: 'gantt',     name: '甘特图',   dim: '流程' },
  { key: 'map',       name: '地图',     dim: '地理' },
]

// ── Static data ────────────────────────────────────────────────

// 范式平移：工程师在代码仓库 → AI 在数据仓库
const PARADIGM = [
  { k: '探查', repo: '读代码 / grep',   ds: 'inspect_data 探查字段', tool: 'inspect_data' },
  { k: '写码', repo: '写脚本',          ds: '沙箱里写 Python',       tool: 'run_python' },
  { k: '执行', repo: '跑 bash',         ds: '隔离环境里跑分析',       tool: 'sandbox' },
  { k: '记忆', repo: '项目上下文',       ds: '数据空间复用·挂多对话',  tool: 'dataspace' },
]

const DATASPACES = [
  { name: 'Q3 销售数仓',   tables: 3, status: '就绪',  c: 'text-emerald-400 border-emerald-400/20', mounts: 2, active: true },
  { name: '门店运营明细',   tables: 5, status: '就绪',  c: 'text-emerald-400 border-emerald-400/20', mounts: 1, active: false },
  { name: '投流 ROI 库',   tables: 2, status: '处理中', c: 'text-amber-400 border-amber-400/20',     mounts: 0, active: false },
]

const SANDBOX_CODE = [
  { t: 'sales  = pd.read_parquet("sales.parquet")',  c: 'text-zinc-400' },
  { t: 'refund = pd.read_parquet("refund.parquet")', c: 'text-zinc-400' },
  { t: 'df = sales.merge(refund, on="order_id")',    c: 'text-zinc-300' },
  { t: 'df["net"] = df.amount - df.refund.fillna(0)', c: 'text-zinc-300' },
  { t: 'df.groupby("store").net.sum()', c: 'text-blue-300' },
]

const CLEAN_STEPS = [
  { label: '发现 3 行重复数据', tag: '已删除', c: 'text-emerald-400 border-emerald-400/20' },
  { label: '12 个缺失值补全', tag: '已填补', c: 'text-emerald-400 border-emerald-400/20' },
  { label: '2 个异常值截断', tag: '已截断', c: 'text-amber-400 border-amber-400/20' },
  { label: '生成数据质量报告', tag: '完成', c: 'text-blue-400 border-blue-400/20' },
]

const AGENT_STEPS = [
  { fn: 'inspect_data', detail: '3 张表 · 探查字段类型与主键' },
  { fn: 'run_python', detail: '沙箱内跨表关联 · 真实毛利计算' },
  { fn: 'declare_chart', detail: '门店毛利对比 · KPI 卡片已输出' },
]

// 自动语义层 + ER：导入时自动推断的实体与关系
const ER_ENTITIES = [
  { name: 'sales', label: '订单事实表', fields: [
    { c: 'order_id', tag: 'PK' }, { c: 'store_id', tag: '' }, { c: 'amount', tag: '' }, { c: 'ds', tag: '' },
  ] },
  { name: 'refund', label: '退货表', fields: [
    { c: 'refund_id', tag: 'PK' }, { c: 'order_id', tag: 'FK' }, { c: 'refund_amt', tag: '' },
  ] },
  { name: 'subsidy', label: '补贴表', fields: [
    { c: 'subsidy_id', tag: 'PK' }, { c: 'store_id', tag: 'FK' }, { c: 'amount', tag: '' },
  ] },
]

const ER_EDGES = [
  { from: 'refund.order_id', to: 'sales.order_id', card: 'N:1', conf: 96 },
  { from: 'subsidy.store_id', to: 'sales.store_id', card: 'N:1', conf: 88 },
]

const MANUAL_STEPS = [
  '人肉读每张表，猜字段含义',
  '手写数据字典',
  '逐对定义主键 / 外键 / JOIN',
  '标注口径、枚举值',
  '反复试错验证 JOIN 不膨胀',
]

const AUTO_STEPS = [
  { t: '上传 CSV / ZIP', d: '多表一次导入' },
  { t: '自动 profile + LLM 推断语义', d: '表义 · 粒度 · 主键 · 字段口径 · 枚举' },
  { t: 'FK 候选 overlap 检测', d: '主外键 · 业务键 · 置信度' },
  { t: 'ER 图 + 语义层就绪', d: '带 cardinality 与风险标注' },
]

// 可信凭证 Evidence Pack
const EVIDENCE_CHAIN = [
  { fn: 'db_list_tables', ms: '190ms' },
  { fn: 'db_describe_table', ms: '160ms' },
  { fn: 'db_execute_sql', ms: '3.1s' },
  { fn: 'execute_analysis', ms: '3.6s' },
]

const LINEAGE = [
  { k: '结论', v: '华东区利润 ¥1.2M 居首', accent: '#fff' },
  { k: '执行', v: 'execute_analysis · declare_chart', accent: '#60a5fa' },
  { k: 'SQL', v: 'SELECT region_name, SUM(mj_profit) … JOIN dim_region', accent: '#a78bfa' },
  { k: '数据源', v: 'dw_trd_ord_di ⋈ dim_region', accent: '#34d399' },
  { k: '数据指纹', v: 'sql:sha256:pqr678', accent: '#f7cc8f' },
]

const GUARDRAILS = ['SQL 只读 · 非 SELECT 拦截', 'JOIN 膨胀基数检测', '沙箱禁止网络出口']

// ── Spring animation variant ───────────────────────────────────

const slideUp = (delay = 0) => ({
  initial: { opacity: 0, y: 28 },
  whileInView: { opacity: 1, y: 0 },
  viewport: { once: true, amount: 0.12 },
  transition: { type: 'spring' as const, stiffness: 72, damping: 18, delay },
})

// ── Page ──────────────────────────────────────────────────────

export default function LandingPage() {
  const router = useRouter()
  const [authed, setAuthed] = useState(false)
  useEffect(() => { setAuthed(isAuthenticated()) }, [])
  const go = () => router.push(authed ? '/' : '/login')

  return (
    <main className="relative min-h-screen overflow-x-hidden text-white" style={{ background: '#080808' }}>

      {/* Grain */}
      <div className="pointer-events-none fixed inset-0 z-[1] opacity-[0.025]" style={{
        backgroundImage: `url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='256' height='256'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='4' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='256' height='256' filter='url(%23n)'/%3E%3C/svg%3E")`,
        backgroundSize: '256px',
      }} />

      {/* Radial glow */}
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_80%_32%_at_50%_0%,rgba(37,99,235,0.09),transparent)]" />

      {/* ── Nav ── */}
      <nav className="relative z-10 mx-auto flex max-w-[1480px] items-center justify-between px-5 py-5 md:px-8">
        {/* Logo */}
        <div className="flex items-center gap-2.5">
          <svg width="28" height="28" viewBox="0 0 28 28" fill="none" xmlns="http://www.w3.org/2000/svg">
            <rect width="28" height="28" rx="7" fill="url(#lg)" />
            <rect x="6" y="14" width="4" height="8" rx="1" fill="white" fillOpacity="0.9" />
            <rect x="12" y="10" width="4" height="12" rx="1" fill="white" fillOpacity="0.9" />
            <rect x="18" y="6" width="4" height="16" rx="1" fill="white" fillOpacity="0.9" />
            <defs>
              <linearGradient id="lg" x1="0" y1="0" x2="28" y2="28" gradientUnits="userSpaceOnUse">
                <stop stopColor="#3b82f6" />
                <stop offset="1" stopColor="#1d4ed8" />
              </linearGradient>
            </defs>
          </svg>
          <span className="text-base font-bold tracking-tight [font-family:var(--font-red-hat-display)]">OpsMind</span>
        </div>

        {/* Nav links */}
        <div className="hidden md:flex items-center gap-1">
          {['范式', '功能', '定价', '文档'].map(label => (
            <a key={label} href={`#${label}`} className="px-3.5 py-2 text-[13px] text-zinc-500 transition hover:text-zinc-200 rounded-lg hover:bg-white/[0.04]">
              {label}
            </a>
          ))}
        </div>

        {/* CTA */}
        <button onClick={go} className="rounded-full border border-white/[0.09] bg-white/[0.04] px-4 py-2 text-sm font-medium text-zinc-300 backdrop-blur-md transition hover:bg-white/[0.08] hover:text-white">
          进入工作台 →
        </button>
      </nav>

      {/* ── Hero ── */}
      <section className="relative z-10 mx-auto max-w-3xl px-6 pt-8 pb-12 text-center md:pt-12">
        <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.55, ease: [0.16,1,0.3,1] }}>
          {/* Eyebrow */}
          <div className="mb-5 inline-flex items-center gap-2 rounded-full border border-white/[0.08] bg-white/[0.03] px-3.5 py-1.5 text-[12px] text-zinc-400 backdrop-blur-md">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 shadow-[0_0_6px_rgba(52,211,153,0.9)]" />
            像 agent 一样工作 · 就在你的数据仓库里
          </div>
          <h1 className="text-[40px] font-extrabold leading-[1.08] tracking-[-0.05em] text-white md:text-[64px] [font-family:var(--font-red-hat-display)]">
            不是又一个问答框
            <br />
            <span className="bg-gradient-to-r from-blue-300 via-blue-400 to-emerald-300 bg-clip-text text-transparent">
              是住进你数仓的 AI 分析师
            </span>
          </h1>
          <p className="mx-auto mt-5 max-w-xl text-[17px] leading-relaxed text-zinc-500">
            把数据建成一个空间——AI 在里面探查字段、写代码清洗、跨表计算、出结论。
            <span className="text-zinc-400">记得住、能复用、每一步可追溯。</span>
          </p>
          <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
            <button onClick={go} className="rounded-xl bg-white px-7 py-3.5 text-sm font-bold text-black shadow-[0_0_28px_rgba(255,255,255,0.1)] transition hover:scale-[1.02]">
              免费开始使用
            </button>
            <a href="#paradigm" className="px-5 py-3.5 text-sm text-zinc-600 transition hover:text-zinc-300">
              看它怎么工作 ↓
            </a>
          </div>
        </motion.div>
      </section>

      {/* ── Product Window ── */}
      <section className="relative z-10 w-full px-5 md:px-8">
        <div className="mx-auto" style={{ maxWidth: 1480 }}>

          {/* Deep glow behind window */}
          <div
            className="pointer-events-none absolute -inset-x-[4%] -bottom-[100px] top-[10%]"
            style={{ background: 'radial-gradient(ellipse 80% 60% at 50% 85%, rgba(37,99,235,0.22), transparent 70%)' }}
          />

          <motion.div
            initial={{ opacity: 0, y: 32 }} animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.75, delay: 0.22, ease: [0.16,1,0.3,1] }}
            className="relative overflow-hidden rounded-2xl border border-white/[0.07]"
            style={{
              background: '#0f0f0f',
              boxShadow: '0 0 0 1px rgba(255,255,255,0.055), 0 24px 48px rgba(0,0,0,0.9), 0 48px 100px rgba(0,0,0,0.55), 0 8px 16px rgba(0,0,0,0.7)',
            }}
          >
            {/* Window chrome */}
            <div className="flex items-center gap-1.5 border-b border-white/[0.05] px-4 py-2.5" style={{ background: '#161616' }}>
              <span className="h-3 w-3 rounded-full" style={{ background: '#ff5f56' }} />
              <span className="h-3 w-3 rounded-full" style={{ background: '#febc2e' }} />
              <span className="h-3 w-3 rounded-full" style={{ background: '#28c840' }} />
              <span className="mx-auto text-[10px] font-medium tracking-[0.35em] text-white/[0.14]">OPSMIND</span>
            </div>

            <div className="flex" style={{ minHeight: 480 }}>

              {/* Sidebar */}
              <div className="hidden lg:flex w-[230px] shrink-0 flex-col border-r border-white/[0.045]" style={{ background: '#0b0b0b' }}>
                {/* Brand */}
                <div className="flex items-center gap-2.5 border-b border-white/[0.04] px-4 py-3.5">
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl text-sm font-bold text-white/80" style={{ background: 'linear-gradient(135deg,rgba(59,130,246,0.5),rgba(37,99,235,0.2))' }}>O</div>
                  <div>
                    <div className="text-[13px] font-semibold text-white/75">OpsMind</div>
                    <div className="text-[10px] text-white/28">AI 数据工作台</div>
                  </div>
                </div>
                {/* Nav */}
                <div className="flex flex-col gap-0.5 p-2">
                  {[
                    { label: '数据空间', active: false },
                    { label: '聊天工作台', active: true },
                    { label: '知识库', active: false },
                    { label: '系统设置', active: false },
                  ].map(item => (
                    <div key={item.label} className={`flex items-center gap-2.5 rounded-lg px-3 py-2 text-[12.5px] cursor-pointer transition-colors ${item.active ? 'text-white/85' : 'text-white/28 hover:bg-white/[0.04] hover:text-white/55'}`}
                      style={item.active ? { background: 'rgba(255,255,255,0.065)' } : {}}>
                      <span className={`h-1.5 w-1.5 rounded-sm shrink-0 ${item.active ? 'bg-blue-400' : 'bg-white/20'}`} />
                      {item.label}
                    </div>
                  ))}
                </div>
                {/* Mounted dataspace */}
                <div className="mt-3 px-2">
                  <div className="px-2 py-1 mb-1">
                    <span className="text-[9px] font-semibold uppercase tracking-[0.12em] text-white/[0.2]">已挂载数据空间</span>
                  </div>
                  <div className="rounded-lg border border-blue-400/15 px-2.5 py-2" style={{ background: 'rgba(59,130,246,0.06)' }}>
                    <div className="flex items-center gap-2">
                      <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400/80" />
                      <span className="flex-1 truncate text-[11px] text-white/75">Q3 销售数仓</span>
                      <span className="rounded border border-white/[0.08] px-1.5 py-0.5 text-[9px] text-white/40">3 表</span>
                    </div>
                    <div className="mt-1 pl-3.5 text-[10px] text-white/30">sales · refund · subsidy</div>
                  </div>
                </div>
                {/* Sessions */}
                <div className="mt-3 px-2">
                  <div className="flex items-center justify-between px-2 py-1 mb-1">
                    <span className="text-[9px] font-semibold uppercase tracking-[0.12em] text-white/[0.2]">对话列表</span>
                    <div className="flex gap-1">
                      <span className="flex h-4 w-4 items-center justify-center rounded bg-blue-500/20 text-[9px] text-blue-300">1</span>
                      <span className="flex h-4 w-4 cursor-pointer items-center justify-center rounded border border-white/[0.07] text-[11px] text-white/25 hover:text-white/55 transition-colors">+</span>
                    </div>
                  </div>
                  <div className="group flex items-center gap-2 rounded-lg px-2.5 py-2 cursor-pointer hover:bg-white/[0.03] transition-colors" style={{ background: 'rgba(255,255,255,0.048)' }}>
                    <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400/80" />
                    <span className="flex-1 truncate text-[11px] text-white/70">门店真实毛利</span>
                    <span className="hidden text-[10px] text-white/22 group-hover:block">✎</span>
                  </div>
                </div>
              </div>

              {/* Main */}
              <div className="flex flex-1 flex-col min-w-0">

                {/* Status bar */}
                <div className="flex flex-wrap items-center gap-1.5 border-b border-white/[0.04] px-4 py-2" style={{ background: '#111' }}>
                  {[
                    { text: '模型 DeepSeek', dot: 'bg-blue-400/80' },
                    { text: '数据空间 Q3销售 · 3 表', dot: 'bg-emerald-400/70' },
                    { text: '知识库 近库', dot: 'bg-amber-400/70' },
                  ].map(c => (
                    <span key={c.text} className="flex items-center gap-1.5 rounded-full border border-white/[0.055] px-2.5 py-[3px] text-[10px] text-zinc-500">
                      <span className={`h-1.5 w-1.5 rounded-full shrink-0 ${c.dot}`} />{c.text}
                    </span>
                  ))}
                  <div className="ml-auto flex gap-1.5">
                    <button className="rounded border border-white/[0.055] px-2.5 py-[3px] text-[10px] text-zinc-600 hover:text-zinc-400 transition-colors">工具 展开</button>
                    <button className="rounded border border-white/[0.055] px-2.5 py-[3px] text-[10px] text-zinc-600 hover:text-zinc-400 transition-colors">状态 展开</button>
                  </div>
                </div>

                {/* Messages */}
                <div className="flex-1 overflow-hidden px-5 py-5 flex flex-col gap-4">
                  {/* User */}
                  <div className="flex justify-end">
                    <div className="max-w-[78%] rounded-2xl rounded-tr-sm border border-blue-400/14 bg-blue-950/25 px-4 py-2.5 text-sm text-zinc-100">
                      把销售、退货、补贴三张表关联，算每个门店的真实毛利
                    </div>
                  </div>
                  {/* AI */}
                  <div className="flex flex-col gap-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400 shadow-[0_0_5px_rgba(52,211,153,0.9)]" />
                      <span className="text-[11px] text-zinc-500">Agent 完成 · 3 项工具调用</span>
                      <span className="rounded border border-white/[0.055] px-1.5 py-0.5 text-[10px] text-zinc-600 font-mono">inspect_data</span>
                      <span className="hidden sm:inline rounded border border-white/[0.055] px-1.5 py-0.5 text-[10px] text-zinc-600 font-mono">run_python</span>
                      <span className="hidden md:inline rounded border border-white/[0.055] px-1.5 py-0.5 text-[10px] text-zinc-600 font-mono">declare_chart</span>
                    </div>
                    <p className="text-sm leading-relaxed text-zinc-300">
                      <span className="font-semibold text-white/80">三张表已在沙箱内按 order_id 关联，剔除退货与促销补贴后，</span>门店 A 真实毛利 ¥8.4k 居首；门店 G 名义销售不低，但补贴占比过高，真实毛利垫底，建议复核投放口径。
                    </p>
                    {/* Chart card */}
                    <div className="rounded-xl border border-white/[0.055] overflow-hidden" style={{ background: 'rgba(0,0,0,0.3)' }}>
                      <div className="flex items-center gap-2 border-b border-white/[0.04] px-3 py-1.5" style={{ background: 'rgba(255,255,255,0.018)' }}>
                        <button className="rounded border border-white/[0.055] px-2 py-0.5 text-[10px] text-zinc-600 hover:text-zinc-400 transition-colors">↓ 下载</button>
                        <span className="text-[10px] text-zinc-700">各门店真实毛利（已剔除补贴）</span>
                        <button className="ml-auto rounded border border-white/[0.055] px-2 py-0.5 text-[10px] text-zinc-600 hover:text-zinc-400 transition-colors">⛶ 全屏</button>
                      </div>
                      <div className="p-4">
                        <div className="mb-3 grid grid-cols-3 gap-2">
                          {[
                            { label: '真实毛利合计', value: '¥38.9k', color: '#34d399' },
                            { label: '补贴侵蚀', value: '-27%', color: '#f7cc8f' },
                            { label: '最优门店', value: '门店 A', color: '#60a5fa' },
                          ].map(m => (
                            <div key={m.label} className="rounded-lg border border-white/[0.045] p-2.5 text-center" style={{ background: 'rgba(255,255,255,0.02)' }}>
                              <div className="text-[10px] text-zinc-500">{m.label}</div>
                              <div className="mt-0.5 text-base font-bold tabular-nums" style={{ color: m.color }}>{m.value}</div>
                            </div>
                          ))}
                        </div>
                        <div className="overflow-hidden rounded-lg border border-white/[0.04]">
                          <LandingEChart option={HERO_CHART} height={140} active={true} />
                        </div>
                        <div className="mt-2 flex items-center gap-4 text-[10px] text-zinc-600">
                          <span className="flex items-center gap-1.5"><span className="h-1.5 w-1.5 rounded-full bg-blue-300" />真实毛利</span>
                          <span className="flex items-center gap-1.5"><span className="h-1.5 w-1.5 rounded-full bg-emerald-300" />剔除补贴后</span>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>

                {/* Input */}
                <div className="border-t border-white/[0.04] px-4 py-3">
                  <div className="rounded-xl border border-white/[0.06] px-4 py-3" style={{ background: 'rgba(255,255,255,0.022)' }}>
                    <div className="text-sm text-zinc-700 mb-2.5">追问这个数仓里的任何问题…</div>
                    <div className="flex items-center justify-between">
                      <button className="text-lg leading-none text-white/20 hover:text-white/50 transition-colors">+</button>
                      <button className="rounded-lg border border-white/[0.07] px-3 py-1 text-[11px] text-zinc-600 hover:text-zinc-300 transition-colors">快速 ↓</button>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </motion.div>
        </div>
      </section>

      {/* ── Paradigm: repo → warehouse ── */}
      <section id="paradigm" className="relative z-10 mx-auto mt-28 w-full px-5 md:px-8" style={{ maxWidth: 1100 }}>
        <motion.div {...slideUp()} className="text-center">
          <div className="mb-4 inline-block font-mono text-[11px] uppercase tracking-[0.2em] text-blue-400/60">The paradigm</div>
          <h2 className="text-[30px] font-extrabold tracking-[-0.04em] text-white md:text-[40px] [font-family:var(--font-red-hat-display)]">
            工程师怎么在代码仓库里工作，<br className="hidden md:block" />
            OpsMind 就怎么在你的数仓里工作
          </h2>
          <p className="mx-auto mt-4 max-w-xl text-sm leading-relaxed text-zinc-500">
            通用模型是对话框里的助手——你得反复喂数据、它记不住、搞不定多张表。
            把同一套「agent 在仓库里干活」的范式平移到数据上，就是 OpsMind。
          </p>
        </motion.div>

        <motion.div {...slideUp(0.1)} className="mt-12 grid grid-cols-2 gap-3 md:grid-cols-4">
          {PARADIGM.map(p => (
            <div key={p.k} className="rounded-2xl border border-white/[0.055] p-5 transition-colors hover:border-white/[0.12]" style={{ background: 'rgba(255,255,255,0.018)' }}>
              <div className="text-[15px] font-bold text-white [font-family:var(--font-red-hat-display)]">{p.k}</div>
              <div className="mt-4 flex items-center gap-2 text-[12px] text-zinc-600">
                <span className="rounded border border-white/[0.06] px-1.5 py-0.5 font-mono text-[10px]">代码</span>
                {p.repo}
              </div>
              <div className="my-2 h-px w-full" style={{ background: 'linear-gradient(90deg,rgba(96,165,250,0.25),transparent)' }} />
              <div className="flex items-center gap-2 text-[12px] text-zinc-300">
                <span className="rounded border border-blue-400/20 bg-blue-400/5 px-1.5 py-0.5 font-mono text-[10px] text-blue-300">数据</span>
                {p.ds}
              </div>
              <div className="mt-3 font-mono text-[10px] text-white/25">{p.tool}</div>
            </div>
          ))}
        </motion.div>
      </section>

      {/* ── Bento Features ── */}
      <section id="功能" className="relative z-10 mx-auto mt-28 w-full px-5 pb-20 md:px-8" style={{ maxWidth: 1480 }}>

        <motion.div {...slideUp()} className="mb-14 text-center">
          <h2 className="text-[32px] font-extrabold tracking-[-0.04em] text-white md:text-[42px] [font-family:var(--font-red-hat-display)]">
            会动手干活的 AI 分析师
          </h2>
          <p className="mt-3 text-sm text-zinc-600">不是套模板出图——是有数仓、会写码、能追溯的完整分析链路</p>
        </motion.div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-12">

          {/* Card 1 — 数据空间（大卡） */}
          <motion.div {...slideUp(0)}
            className="group md:col-span-7 flex flex-col gap-5 rounded-2xl border border-white/[0.055] p-6 transition-all duration-500 hover:border-blue-500/[0.2] hover:shadow-[0_0_0_1px_rgba(59,130,246,0.08),0_16px_48px_rgba(0,0,0,0.5)]"
            style={{ background: 'rgba(255,255,255,0.018)', minHeight: 320 }}
          >
            <div>
              <span className="font-mono text-[10px] text-white/[0.18]">01</span>
              <h3 className="mt-2 text-xl font-bold text-white [font-family:var(--font-red-hat-display)]">数据空间 · 你的私有数仓</h3>
              <p className="mt-1 text-sm text-zinc-500">建一次、反复问。多张表自动入仓，挂到任意对话复用，AI 永远记得住你的数据。</p>
            </div>
            <div className="flex flex-col gap-2">
              {DATASPACES.map(s => (
                <div key={s.name} className={`flex items-center gap-3 rounded-xl border px-3.5 py-2.5 transition-colors ${s.active ? 'border-blue-400/25' : 'border-white/[0.05] hover:border-white/[0.1]'}`}
                  style={{ background: s.active ? 'rgba(96,165,250,0.06)' : 'rgba(255,255,255,0.02)' }}>
                  <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-[11px] text-blue-300" style={{ background: 'rgba(59,130,246,0.12)' }}>▦</div>
                  <span className="flex-1 truncate text-[13px] font-medium text-zinc-200">{s.name}</span>
                  <span className="shrink-0 text-[11px] text-zinc-500">{s.tables} 张表</span>
                  {s.mounts > 0 && <span className="shrink-0 rounded-full border border-white/[0.08] px-2 py-0.5 text-[10px] text-zinc-500">挂载 {s.mounts} 对话</span>}
                  <span className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] ${s.c}`}>{s.status}</span>
                </div>
              ))}
            </div>
            <TypewriterBubble />
          </motion.div>

          {/* Card 2 — 沙箱写代码 */}
          <motion.div {...slideUp(0.08)}
            className="group md:col-span-5 flex flex-col gap-5 rounded-2xl border border-white/[0.055] p-6 transition-all duration-500 hover:border-violet-500/[0.2] hover:shadow-[0_0_0_1px_rgba(139,92,246,0.08),0_16px_48px_rgba(0,0,0,0.5)]"
            style={{ background: 'rgba(255,255,255,0.018)', minHeight: 320 }}
          >
            <div>
              <span className="font-mono text-[10px] text-white/[0.18]">02</span>
              <h3 className="mt-2 text-xl font-bold text-white [font-family:var(--font-red-hat-display)]">沙箱里真的会写代码</h3>
              <p className="mt-1 text-sm text-zinc-500">遇到模板搞不定的，AI 直接写 Python——任意预处理、跨表关联、自定义图表。</p>
            </div>
            <div className="flex-1 rounded-xl border border-white/[0.06] p-4 font-mono text-[11.5px] leading-relaxed" style={{ background: 'rgba(0,0,0,0.35)' }}>
              <div className="mb-2.5 flex items-center gap-1.5 text-[10px] text-zinc-600">
                <span className="h-2 w-2 rounded-full" style={{ background: '#ff5f56' }} />
                <span className="h-2 w-2 rounded-full" style={{ background: '#febc2e' }} />
                <span className="h-2 w-2 rounded-full" style={{ background: '#28c840' }} />
                <span className="ml-1.5">run_python · sandbox</span>
              </div>
              {SANDBOX_CODE.map((l, i) => (
                <div key={i} className={l.c}>
                  <span className="mr-2 select-none text-white/15">{i + 1}</span>{l.t}
                </div>
              ))}
            </div>
            <div className="flex items-center gap-2 text-[11px]">
              <span className="flex items-center gap-1.5 rounded-full border border-emerald-400/20 px-2.5 py-1 text-emerald-400" style={{ background: 'rgba(52,211,153,0.06)' }}>
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />在隔离沙箱中执行
              </span>
              <span className="text-zinc-600">退出码 0 · 0.8s</span>
            </div>
          </motion.div>

          {/* Card 3 — 多表入仓 */}
          <motion.div {...slideUp(0.16)}
            className="group md:col-span-4 flex flex-col gap-5 rounded-2xl border border-white/[0.055] p-6 transition-all duration-500 hover:border-emerald-500/[0.18] hover:shadow-[0_0_0_1px_rgba(52,211,153,0.07),0_16px_48px_rgba(0,0,0,0.5)]"
            style={{ background: 'rgba(255,255,255,0.018)' }}
          >
            <div>
              <span className="font-mono text-[10px] text-white/[0.18]">03</span>
              <h3 className="mt-2 text-xl font-bold text-white [font-family:var(--font-red-hat-display)]">多表自动入仓 · 跨表关联</h3>
              <p className="mt-1 text-sm text-zinc-500">CSV / Excel / ZIP 一传，自动建 DuckDB，跨表跑真 SQL</p>
            </div>
            <div className="flex flex-col items-center gap-2 py-1">
              <div className="flex gap-2">
                {['sales', 'refund', 'subsidy'].map(t => (
                  <span key={t} className="rounded-lg border border-white/[0.07] px-2.5 py-1.5 font-mono text-[10px] text-zinc-400" style={{ background: 'rgba(255,255,255,0.02)' }}>{t}</span>
                ))}
              </div>
              <span className="text-white/20">↓</span>
              <div className="flex items-center gap-2 rounded-lg border border-emerald-400/20 px-3 py-1.5 text-[12px] text-emerald-300" style={{ background: 'rgba(52,211,153,0.06)' }}>
                <span>▦</span> DuckDB 数仓
              </div>
              <span className="text-white/20">↓</span>
              <div className="w-full rounded-lg border border-white/[0.05] px-3 py-2 font-mono text-[10.5px] text-blue-300" style={{ background: 'rgba(0,0,0,0.3)' }}>
                SELECT store, SUM(net)<br />FROM sales JOIN refund …
              </div>
            </div>
          </motion.div>

          {/* Card 4 — 智能数据清洗 */}
          <motion.div {...slideUp(0.24)}
            className="group md:col-span-4 flex flex-col gap-5 rounded-2xl border border-white/[0.055] p-6 transition-all duration-500 hover:border-amber-500/[0.18] hover:shadow-[0_0_0_1px_rgba(251,191,36,0.07),0_16px_48px_rgba(0,0,0,0.5)]"
            style={{ background: 'rgba(255,255,255,0.018)' }}
          >
            <div>
              <span className="font-mono text-[10px] text-white/[0.18]">04</span>
              <h3 className="mt-2 text-xl font-bold text-white [font-family:var(--font-red-hat-display)]">智能数据清洗</h3>
              <p className="mt-1 text-sm text-zinc-500">脏数据自动修复，有结论才给你看</p>
            </div>
            <div className="flex flex-col gap-2.5">
              {CLEAN_STEPS.map(s => (
                <div key={s.label} className="flex items-center gap-3">
                  <div className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[10px] text-emerald-400" style={{ background: 'rgba(52,211,153,0.08)' }}>✓</div>
                  <span className="flex-1 text-[13px] text-zinc-300">{s.label}</span>
                  <span className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] ${s.c}`}>{s.tag}</span>
                </div>
              ))}
            </div>
            <div className="mt-auto">
              <div className="flex items-center justify-between mb-1.5 text-[11px]">
                <span className="text-zinc-500">数据质量</span>
                <span className="font-semibold text-emerald-400">98.5%</span>
              </div>
              <div className="h-1.5 overflow-hidden rounded-full" style={{ background: 'rgba(255,255,255,0.05)' }}>
                <div className="h-full rounded-full" style={{ width: '98.5%', background: 'linear-gradient(90deg,#10b981,#34d399)' }} />
              </div>
            </div>
          </motion.div>

          {/* Card 5 — Agent 链路 */}
          <motion.div {...slideUp(0.32)}
            className="group md:col-span-4 flex flex-col gap-5 rounded-2xl border border-white/[0.055] p-6 transition-all duration-500 hover:border-blue-500/[0.2] hover:shadow-[0_0_0_1px_rgba(59,130,246,0.08),0_16px_48px_rgba(0,0,0,0.5)]"
            style={{ background: 'rgba(255,255,255,0.018)' }}
          >
            <div>
              <span className="font-mono text-[10px] text-white/[0.18]">05</span>
              <h3 className="mt-2 text-xl font-bold text-white [font-family:var(--font-red-hat-display)]">Agent 推理链路</h3>
              <p className="mt-1 text-sm text-zinc-500">每一步工具调用都看得见、可追溯</p>
            </div>
            <div className="flex flex-col">
              {AGENT_STEPS.map((step, i) => (
                <div key={step.fn} className="flex gap-3">
                  <div className="flex flex-col items-center">
                    <div className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[10px] text-emerald-400" style={{ background: 'rgba(52,211,153,0.08)' }}>✓</div>
                    {i < AGENT_STEPS.length - 1 && <div className="mx-auto w-px flex-1 my-1.5" style={{ background: 'rgba(255,255,255,0.05)' }} />}
                  </div>
                  <div className="pb-4">
                    <div className="text-[12px] font-medium text-zinc-300 font-mono">{step.fn}</div>
                    <div className="mt-0.5 text-[11px] text-zinc-600">{step.detail}</div>
                  </div>
                </div>
              ))}
            </div>
          </motion.div>

        </div>
      </section>

      {/* ── Visualization gallery ── */}
      <section id="gallery" className="relative z-10 mx-auto mt-28 w-full px-5 md:px-8" style={{ maxWidth: 1480 }}>
        <motion.div {...slideUp()} className="mb-12 text-center">
          <div className="mb-4 inline-block font-mono text-[11px] uppercase tracking-[0.2em] text-violet-400/60">Visualization</div>
          <h2 className="text-[28px] font-extrabold tracking-[-0.04em] text-white md:text-[40px] [font-family:var(--font-red-hat-display)]">
            什么分析维度，都有对的图
          </h2>
          <p className="mx-auto mt-4 max-w-2xl text-sm leading-relaxed text-zinc-500">
            AI 按分析意图自动选型——<span className="text-zinc-300">38 种交互图表 + 8 种分析表格</span>，覆盖趋势 / 分布 / 构成 / 流向 / 相关 / 对比 / 达成 / 质量 / 流程 / 地理十大维度。你不用懂可视化。
          </p>
        </motion.div>

        <motion.div {...slideUp(0.08)} className="grid grid-cols-3 gap-2.5 sm:grid-cols-4 md:grid-cols-6">
          {GALLERY.map(g => (
            <div key={g.key} className="group/tile flex flex-col items-center gap-2 rounded-xl border border-white/[0.055] p-3 transition-all duration-300 hover:border-violet-400/25 hover:bg-white/[0.025] hover:-translate-y-0.5" style={{ background: 'rgba(255,255,255,0.012)' }}>
              <div className="flex h-12 w-full items-center justify-center px-2 opacity-75 transition-opacity duration-300 group-hover/tile:opacity-100">
                <ChartThumb type={g.key} />
              </div>
              <div className="text-[11.5px] text-zinc-300">{g.name}</div>
              <span className="rounded-full border border-white/[0.07] px-1.5 py-0.5 text-[9px] text-zinc-600">{g.dim}</span>
            </div>
          ))}
        </motion.div>

        <motion.p {...slideUp(0.16)} className="mt-7 text-center text-[12px] text-zinc-600">
          …以及瀑布、桑基、人口金字塔、控制图、Q-Q 图等共 38 种，全部按意图自动匹配、可下载
        </motion.p>
      </section>

      {/* ── Semantic layer + ER ── */}
      <section id="semantic" className="relative z-10 mx-auto mt-8 w-full px-5 pb-4 md:px-8" style={{ maxWidth: 1100 }}>
        <motion.div {...slideUp()} className="text-center">
          <div className="mb-4 inline-block font-mono text-[11px] uppercase tracking-[0.2em] text-emerald-400/60">Semantic layer</div>
          <h2 className="text-[28px] font-extrabold tracking-[-0.04em] text-white md:text-[38px] [font-family:var(--font-red-hat-display)]">
            上传表的那一刻，<br className="md:hidden" />语义层和 ER 关系已经建好了
          </h2>
          <p className="mx-auto mt-4 max-w-xl text-sm leading-relaxed text-zinc-500">
            别人要数据工程师花几天写数据字典、人肉连主外键。OpsMind 在导入时自动 profile + LLM 推断——
            <span className="text-zinc-400">表义、字段口径、主外键、JOIN 关系，全部带置信度。</span>
          </p>
        </motion.div>

        {/* ER diagram */}
        <motion.div {...slideUp(0.08)} className="mt-12 rounded-2xl border border-white/[0.055] p-6 md:p-8" style={{ background: 'rgba(255,255,255,0.018)' }}>
          <div className="mb-5 flex items-center gap-2 text-[12px] text-zinc-500">
            <span className="flex h-5 w-5 items-center justify-center rounded-md text-[11px] text-emerald-300" style={{ background: 'rgba(52,211,153,0.12)' }}>▦</span>
            自动生成的 ER 图 · Q3 销售数仓
            <span className="ml-auto rounded-full border border-emerald-400/20 px-2.5 py-0.5 text-[10px] text-emerald-400" style={{ background: 'rgba(52,211,153,0.06)' }}>无需人工标注</span>
          </div>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            {ER_ENTITIES.map((e, idx) => (
              <div key={e.name} className={`rounded-xl border p-0 overflow-hidden ${idx === 0 ? 'border-blue-400/25' : 'border-white/[0.07]'}`} style={{ background: 'rgba(0,0,0,0.3)' }}>
                <div className="flex items-center justify-between border-b border-white/[0.06] px-3.5 py-2" style={{ background: idx === 0 ? 'rgba(96,165,250,0.08)' : 'rgba(255,255,255,0.02)' }}>
                  <span className="font-mono text-[12px] font-semibold text-zinc-200">{e.name}</span>
                  <span className="text-[10px] text-zinc-500">{e.label}</span>
                </div>
                <div className="flex flex-col">
                  {e.fields.map(f => (
                    <div key={f.c} className="flex items-center gap-2 border-b border-white/[0.03] px-3.5 py-1.5 last:border-0">
                      <span className="flex-1 font-mono text-[11.5px] text-zinc-400">{f.c}</span>
                      {f.tag === 'PK' && <span className="rounded border border-amber-400/25 px-1.5 py-0.5 text-[9px] text-amber-300">🔑 PK</span>}
                      {f.tag === 'FK' && <span className="rounded border border-blue-400/25 px-1.5 py-0.5 text-[9px] text-blue-300">🔗 FK</span>}
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
          {/* inferred edges */}
          <div className="mt-5 flex flex-col gap-2">
            {ER_EDGES.map(edge => (
              <div key={edge.from} className="flex flex-wrap items-center gap-2 rounded-lg border border-white/[0.05] px-3.5 py-2 text-[11.5px]" style={{ background: 'rgba(255,255,255,0.015)' }}>
                <span className="font-mono text-zinc-400">{edge.from}</span>
                <span className="text-white/25">──</span>
                <span className="rounded border border-emerald-400/20 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">{edge.card}</span>
                <span className="text-white/25">──▶</span>
                <span className="font-mono text-zinc-400">{edge.to}</span>
                <span className="ml-auto flex items-center gap-1.5 text-[10px] text-zinc-500">
                  置信度
                  <span className="font-semibold text-emerald-400">{edge.conf}%</span>
                </span>
              </div>
            ))}
          </div>
        </motion.div>

        {/* manual vs auto */}
        <motion.div {...slideUp(0.16)} className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2">
          {/* manual */}
          <div className="rounded-2xl border border-white/[0.05] p-6" style={{ background: 'rgba(255,255,255,0.012)' }}>
            <div className="mb-4 flex items-center justify-between">
              <span className="text-[13px] font-semibold text-zinc-400">传统方式 · 人工</span>
              <span className="rounded-full border border-red-400/20 px-2.5 py-0.5 text-[10px] text-red-400/80" style={{ background: 'rgba(248,113,113,0.06)' }}>约 3 天 · 易错</span>
            </div>
            <div className="flex flex-col gap-2.5">
              {MANUAL_STEPS.map((s, i) => (
                <div key={s} className="flex items-center gap-3 text-[12.5px] text-zinc-500">
                  <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[10px] text-zinc-600" style={{ background: 'rgba(255,255,255,0.04)' }}>{i + 1}</span>
                  {s}
                </div>
              ))}
            </div>
          </div>
          {/* auto */}
          <div className="rounded-2xl border border-emerald-400/15 p-6" style={{ background: 'rgba(52,211,153,0.04)' }}>
            <div className="mb-4 flex items-center justify-between">
              <span className="text-[13px] font-semibold text-emerald-300">OpsMind · 自动</span>
              <span className="rounded-full border border-emerald-400/25 px-2.5 py-0.5 text-[10px] text-emerald-400" style={{ background: 'rgba(52,211,153,0.08)' }}>导入即就绪 · 带置信度</span>
            </div>
            <div className="flex flex-col gap-2.5">
              {AUTO_STEPS.map(s => (
                <div key={s.t} className="flex items-start gap-3">
                  <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[10px] text-emerald-400" style={{ background: 'rgba(52,211,153,0.1)' }}>✓</span>
                  <div>
                    <div className="text-[12.5px] text-zinc-200">{s.t}</div>
                    <div className="text-[11px] text-zinc-600">{s.d}</div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </motion.div>
      </section>

      {/* ── Trust / Evidence Pack ── */}
      <section id="trust" className="relative z-10 mx-auto mt-28 w-full px-5 pb-8 md:px-8" style={{ maxWidth: 1100 }}>
        <motion.div {...slideUp()} className="text-center">
          <div className="mb-4 inline-block font-mono text-[11px] uppercase tracking-[0.2em] text-blue-400/60">Trust by evidence</div>
          <h2 className="text-[28px] font-extrabold tracking-[-0.04em] text-white md:text-[38px] [font-family:var(--font-red-hat-display)]">
            AI 说的每个数字，都查得到出处
          </h2>
          <p className="mx-auto mt-4 max-w-xl text-sm leading-relaxed text-zinc-500">
            不是张口就来。每次回答自动生成一份<span className="text-zinc-300">可信凭证</span>——
            执行了什么、用了哪张表、数字从哪算的、是否通过校验，全程可追溯、可重现。
          </p>
        </motion.div>

        <div className="mt-12 grid grid-cols-1 gap-3 md:grid-cols-2">
          {/* Evidence Pack card */}
          <motion.div {...slideUp(0.08)} className="rounded-2xl border border-white/[0.06] p-6" style={{ background: 'rgba(255,255,255,0.018)' }}>
            <div className="mb-4 flex items-center justify-between">
              <span className="text-[13px] font-semibold text-zinc-300">可信凭证 · Evidence Pack</span>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/25 px-2.5 py-1 text-[11px] font-semibold text-emerald-400" style={{ background: 'rgba(52,211,153,0.08)' }}>
                ✓ Verified
              </span>
            </div>
            <div className="flex flex-col gap-1.5 text-[12px]">
              <div className="flex justify-between"><span className="text-zinc-500">执行方式</span><span className="text-zinc-300">数仓查询 · db_query</span></div>
              <div className="flex justify-between"><span className="text-zinc-500">模型</span><span className="font-mono text-zinc-400">deepseek-chat</span></div>
            </div>
            <div className="my-4 h-px w-full bg-white/[0.06]" />
            <div className="mb-1.5 text-[11px] text-zinc-600">工具调用 · {EVIDENCE_CHAIN.length} 步</div>
            <div className="flex flex-col gap-1.5">
              {EVIDENCE_CHAIN.map(s => (
                <div key={s.fn} className="flex items-center gap-2.5">
                  <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[9px] text-emerald-400" style={{ background: 'rgba(52,211,153,0.1)' }}>✓</span>
                  <span className="flex-1 font-mono text-[11.5px] text-zinc-400">{s.fn}</span>
                  <span className="text-[10.5px] text-zinc-600">{s.ms}</span>
                </div>
              ))}
            </div>
            <div className="my-4 h-px w-full bg-white/[0.06]" />
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11px]">
              <span className="text-zinc-500">数据指纹</span>
              <span className="font-mono text-[10.5px] text-amber-300/80">sql:sha256:pqr678</span>
              <span className="ml-auto inline-flex items-center gap-1.5 text-emerald-400">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />Grounding 3/3 数字已回查
              </span>
            </div>
          </motion.div>

          {/* Lineage trace */}
          <motion.div {...slideUp(0.16)} className="rounded-2xl border border-white/[0.06] p-6" style={{ background: 'rgba(255,255,255,0.018)' }}>
            <div className="mb-5 text-[13px] font-semibold text-zinc-300">数据血缘 · 从结论回溯到源</div>
            <div className="flex flex-col">
              {LINEAGE.map((step, i) => (
                <div key={step.k} className="flex gap-3">
                  <div className="flex flex-col items-center">
                    <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: step.accent, boxShadow: `0 0 6px ${step.accent}66` }} />
                    {i < LINEAGE.length - 1 && <div className="my-1 w-px flex-1" style={{ background: 'rgba(255,255,255,0.08)' }} />}
                  </div>
                  <div className="pb-3.5 min-w-0">
                    <div className="text-[10.5px] uppercase tracking-wide text-zinc-600">{step.k}</div>
                    <div className="mt-0.5 truncate font-mono text-[11.5px] text-zinc-300">{step.v}</div>
                  </div>
                </div>
              ))}
            </div>
            <div className="mt-1 flex flex-wrap gap-2">
              {GUARDRAILS.map(g => (
                <span key={g} className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.08] px-2.5 py-1 text-[10.5px] text-zinc-500" style={{ background: 'rgba(255,255,255,0.02)' }}>
                  <span className="h-1.5 w-1.5 rounded-full bg-blue-400/70" />{g}
                </span>
              ))}
            </div>
          </motion.div>
        </div>
      </section>

      {/* ── CTA ── */}
      <section className="relative z-10 border-t border-white/[0.045] py-20 text-center">
        <p className="mb-2 text-sm text-zinc-600">准备好了吗？</p>
        <p className="mb-7 text-[15px] font-medium text-zinc-400">建一个数据空间，让 AI 住进去——从今天开始不依赖任何人。</p>
        <button onClick={go} className="rounded-xl bg-white px-8 py-4 font-bold text-black shadow-[0_0_40px_rgba(255,255,255,0.07)] transition hover:scale-[1.02]">
          免费开始使用 →
        </button>
      </section>

      <style>{`
        @keyframes blink { 0%,100%{opacity:1} 50%{opacity:0} }
        @keyframes dot-pulse { 0%,100%{opacity:0.25} 50%{opacity:1} }
      `}</style>

    </main>
  )
}
