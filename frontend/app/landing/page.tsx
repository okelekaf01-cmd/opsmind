'use client'

import { useEffect, useState } from 'react'
import { motion, MotionConfig, useReducedMotion } from 'framer-motion'
import { isAuthenticated } from '@/lib/auth'
import AnalysisPreview from '@/components/landing/AnalysisPreview'

// ── Typewriter component ───────────────────────────────────────

const QUERIES = [
  '先确认退款归属，再比较两期净收入',
  '收入下降，主要来自哪些渠道？',
  '把这次分析保存，下个期间再跑一次',
]

function TypewriterBubble() {
  const reducedMotion = useReducedMotion()
  const [qi, setQi] = useState(0)
  const [len, setLen] = useState(0)
  const [erasing, setErasing] = useState(false)

  useEffect(() => {
    if (reducedMotion) return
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
  }, [len, erasing, qi, reducedMotion])

  const text = reducedMotion ? QUERIES[0] : QUERIES[qi].slice(0, len)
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
        <span className="text-[11px] text-zinc-400">示例问题 · 从项目上下文继续</span>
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

const WORKFLOW = [
  { title: '确认怎么算', body: '订单状态、统计日期、退款归属，先形成你确认的指标版本。', detail: '口径变更留版本' },
  { title: '看清哪里变', body: '在同一口径下比较期间，展开渠道贡献和数据质量检查。', detail: '快照与上次结果保留' },
  { title: '沿证据调查', body: '从变化进入调查，查看 SQL 与结果，区分已支持与证据不足。', detail: '区分影响与原因' },
  { title: '留给下次用', body: '保存分析方法，换期间重新取数与判定，减少重复准备。', detail: '每次重跑生成新结果' },
]

const DATASPACES = [
  { name: 'Q3 销售项目',   tables: 3, status: '就绪', c: 'text-emerald-400 border-emerald-400/20', mounts: 2, active: true },
  { name: '门店收入复盘',   tables: 5, status: '就绪', c: 'text-emerald-400 border-emerald-400/20', mounts: 1, active: false },
  { name: '渠道收入分析',   tables: 2, status: '就绪', c: 'text-emerald-400 border-emerald-400/20', mounts: 0, active: false },
]

const SANDBOX_CODE = [
  { t: 'refund_total = refund.groupby("order_id").refund.sum()', c: 'text-zinc-400' },
  { t: `paid = orders.query("status == 'paid'")`, c: 'text-zinc-400' },
  { t: 'df = paid.join(refund_total, on="order_id")', c: 'text-zinc-300' },
  { t: 'df["net"] = df.amount - df.refund.fillna(0)', c: 'text-zinc-300' },
  { t: 'df.groupby("channel").net.sum()', c: 'text-blue-300' },
]

const CLEAN_STEPS = [
  { label: '订单键唯一性', tag: '已检查', c: 'text-emerald-400 border-emerald-400/20' },
  { label: '金额类型与有效范围', tag: '已检查', c: 'text-emerald-400 border-emerald-400/20' },
  { label: '日期有效性与退款关联', tag: '已检查', c: 'text-emerald-400 border-emerald-400/20' },
  { label: '数据完整截至日期', tag: '由你确认', c: 'text-blue-300 border-blue-400/20' },
]

const AGENT_STEPS = [
  { fn: '读取结构', detail: '确认当前项目的数据源与可用字段' },
  { fn: '只读查询', detail: '执行调查，并核对结果与证据引用' },
  { fn: '返回判定', detail: '有证据的结论与未解假设分开展示' },
]

// 示例关系用于说明上下文，不代表自动确认业务口径。
const ER_ENTITIES = [
  { name: 'sales', label: '订单事实表', fields: [
    { c: 'order_id', tag: 'PK' }, { c: 'channel_id', tag: 'FK' }, { c: 'amount', tag: '' }, { c: 'ds', tag: '' },
  ] },
  { name: 'refund', label: '退货表', fields: [
    { c: 'refund_id', tag: 'PK' }, { c: 'order_id', tag: 'FK' }, { c: 'refund_amt', tag: '' },
  ] },
  { name: 'channels', label: '渠道维度表', fields: [
    { c: 'channel_id', tag: 'PK' }, { c: 'channel_name', tag: '' }, { c: 'source', tag: '' },
  ] },
]

const ER_EDGES = [
  { from: 'refund.order_id', to: 'sales.order_id', card: 'N:1', note: '关联键候选' },
  { from: 'sales.channel_id', to: 'channels.channel_id', card: 'N:1', note: '关联键候选' },
]

const CONTEXT_STEPS = [
  { t: '结构与字段', d: '读取表、字段类型与可用关系，减少反复描述。' },
  { t: '业务含义', d: '保留表义与关系候选，关键业务定义仍由你核对。' },
  { t: '质量与历史', d: '在项目中查看质量信息、分析结果与已保存方法。' },
]

const LINEAGE = [
  { k: '指标', v: '本期净收入 ¥105,600', accent: '#fff' },
  { k: '确认口径', v: 'v3 · 退款按发生期归属', accent: '#60a5fa' },
  { k: '计算结果', v: '¥118,000 − ¥12,400 = ¥105,600', accent: '#34d399' },
  { k: '查询与来源', v: '只读 SQL · orders / refunds', accent: '#a1a1aa' },
  { k: '分析快照', v: '9 月 15–28 日 · 版本与结果保留', accent: '#f7cc8f' },
]

const GUARDRAILS = ['只读 SQL 安全链', '计算与质量检查', '证据不足明确标注']

const FAQ = [
  { q: '我需要先学会写 SQL 吗？', a: '你可以通过字段选择和口径确认建立收入看板，再从变化发起调查。Agent 可以协助查询和分析；你仍可以展开 SQL、计算结果与证据，核对数字的含义。' },
  { q: '现在可以分析什么数据？', a: '一个数据项目目前绑定一个外部数据库或一个数据空间，数据空间中可以有多张表。已落地的指标流程从订单与退款的收入分析开始，也保留对话式数据探索；多个独立来源统一建仓仍在规划中。' },
  { q: '我的数据会发送给模型吗？', a: '本地运行时，项目数据与分析状态保存在本机。使用远程模型时，完成任务所需的提示、结构或查询结果可能发送给你配置的模型服务；具体范围取决于分析路径。本地运行不等于模型调用完全离线。' },
  { q: 'AI 给出的结果都可信吗？', a: '确认口径的收入分析会执行计算、质量检查与贡献对账，调查保留 SQL 和证据。校验通过有具体范围，不能自动证明业务因果；缺少投放、活动等依据时，相关原因会保留为证据不足。重要判断仍需要你审核。' },
  { q: '看板会自动刷新和预警吗？', a: '目前支持保存、再次打开与手动刷新，旧快照保留。定时刷新、持续监控和主动通知尚未开放，查看最新数据需要手动刷新。' },
  { q: '现在能下载独立桌面安装包吗？', a: '无需开发环境的独立桌面安装包仍在准备中。目前可以通过工作台体验入口使用，正式下载就绪后会在这里开放。' },
]

// ── Spring animation variant ───────────────────────────────────

const slideUp = (delay = 0) => ({
  initial: { opacity: 0, y: 28 },
  whileInView: { opacity: 1, y: 0 },
  viewport: { once: true, amount: 0.12 },
  transition: { type: 'spring' as const, stiffness: 72, damping: 18, delay },
})

// ── Page ──────────────────────────────────────────────────────

export default function LandingPage() {
  const [authed, setAuthed] = useState(false)
  useEffect(() => { setAuthed(isAuthenticated()) }, [])
  const workbenchHref = authed ? '/' : '/login'

  return (
    <MotionConfig reducedMotion="user">
    <main className="landing-page relative min-h-svh overflow-x-clip text-white" style={{ background: '#080808' }}>
      <noscript><style>{`.landing-page [style*="opacity"] { opacity: 1 !important; transform: none !important; }`}</style></noscript>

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
          {[{ label: '分析流程', id: 'workflow' }, { label: '产品能力', id: 'features' }, { label: '可信分析', id: 'trust' }, { label: '常见问题', id: 'faq' }].map(({ label, id }) => (
            <a key={label} href={`#${id}`} className="px-3.5 py-2 text-[13px] text-zinc-400 transition hover:text-zinc-200 rounded-lg hover:bg-white/[0.04]">
              {label}
            </a>
          ))}
        </div>

        {/* CTA */}
        <a href={workbenchHref} className="inline-flex min-h-11 items-center rounded-full border border-white/[0.09] bg-white/[0.04] px-4 py-2 text-sm font-medium text-zinc-300 transition hover:bg-white/[0.08] hover:text-white">
          进入工作台
        </a>
      </nav>

      {/* ── Hero ── */}
      <section className="relative z-10 mx-auto max-w-3xl px-6 pt-8 pb-12 text-center md:pt-12">
        <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.55, ease: [0.16,1,0.3,1] }}>
          <h1 className="text-[36px] font-extrabold leading-[1.18] tracking-[-0.045em] text-white sm:text-[52px] md:text-[64px] [font-family:var(--font-red-hat-display)]">
            把数据变化<br />变成有依据的判断
          </h1>
          <p className="mx-auto mt-6 max-w-2xl text-base leading-8 text-zinc-300 md:text-lg">
            AI 数据分析工作台，把指标口径、看板、证据调查和可重跑的方法，留在同一个数据项目。
          </p>
          <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
            <a href={workbenchHref} className="inline-flex min-h-12 items-center rounded-xl bg-white px-7 py-3.5 text-sm font-bold text-black shadow-[0_0_28px_rgba(255,255,255,0.1)] transition hover:scale-[1.02]">
              进入工作台
            </a>
            <a href="#product-demo" className="px-5 py-3.5 text-sm text-zinc-400 transition hover:text-zinc-300">
              体验分析流程 ↓
            </a>
          </div>
          <p className="mt-5 text-xs leading-6 text-zinc-400">确认一次口径 · 保留每次结果 · 下一次继续分析</p>
        </motion.div>
      </section>

      <section id="product-demo" aria-label="交互式产品流程演示" className="relative z-10 mx-auto w-full max-w-[1320px] scroll-mt-6 px-4 md:px-8">
        <AnalysisPreview workbenchHref={workbenchHref} />
      </section>

      <section id="workflow" className="relative z-10 mx-auto mt-24 w-full max-w-[1200px] scroll-mt-8 px-5 md:mt-32 md:px-8">
        <motion.div {...slideUp()} className="max-w-2xl">
          <h2 className="text-[28px] font-bold tracking-tight text-white md:text-[38px]">从“数变了”到“为什么”</h2>
          <p className="mt-4 text-base leading-8 text-zinc-400">一次分析的价值，应该延续到下一次。把确认过的定义、查过的证据和有效的方法，变成项目里的积累。</p>
        </motion.div>
        <div className="mt-10 grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
          {WORKFLOW.map((step, index) => <motion.div key={step.title} {...slideUp(index * 0.05)} className="rounded-2xl bg-white/[0.025] p-6">
            <h3 className="text-lg font-semibold text-white">{step.title}</h3>
            <p className="mt-4 text-sm leading-7 text-zinc-300">{step.body}</p>
            <p className="mt-6 text-xs leading-6 text-blue-300">{step.detail}</p>
          </motion.div>)}
        </div>
      </section>

      {/* ── Bento Features ── */}
      <section id="features" className="relative z-10 mx-auto mt-28 w-full px-5 pb-20 md:px-8" style={{ maxWidth: 1480 }}>

        <motion.div {...slideUp()} className="mb-14 text-center">
          <h2 className="text-[32px] font-extrabold tracking-[-0.04em] text-white md:text-[42px] [font-family:var(--font-red-hat-display)]">
            让每次分析都有积累
          </h2>
          <p className="mt-3 text-sm text-zinc-400">数据、定义、查询与结果，各有位置，也能在一起工作</p>
        </motion.div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-12">

          {/* Card 1 — 数据空间（大卡） */}
          <motion.div {...slideUp(0)}
            className="group md:col-span-7 flex flex-col gap-5 rounded-2xl border border-white/[0.055] p-6 transition-all duration-500 hover:border-blue-500/[0.2] hover:shadow-[0_0_0_1px_rgba(59,130,246,0.08),0_16px_48px_rgba(0,0,0,0.5)]"
            style={{ background: 'rgba(255,255,255,0.018)', minHeight: 320 }}
          >
            <div>

              <h3 className="mt-2 text-xl font-bold text-white [font-family:var(--font-red-hat-display)]">数据项目 · 分析有自己的主场</h3>
              <p className="mt-1 text-sm text-zinc-400">为数据源建立项目，把会话、看板、口径版本与分析方法放在一起。再次打开，从已有上下文继续。</p>
            </div>
            <div className="flex flex-col gap-2" data-ui>
              <p className="mb-1 text-xs text-zinc-400">项目列表示意</p>
              {DATASPACES.map(s => (
                <div key={s.name} className={`flex items-center gap-3 rounded-xl border px-3.5 py-2.5 transition-colors ${s.active ? 'border-blue-400/25' : 'border-white/[0.05] hover:border-white/[0.1]'}`}
                  style={{ background: s.active ? 'rgba(96,165,250,0.06)' : 'rgba(255,255,255,0.02)' }}>
                  <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-[11px] text-blue-300" style={{ background: 'rgba(59,130,246,0.12)' }}>▦</div>
                  <span className="flex-1 truncate text-[13px] font-medium text-zinc-200">{s.name}</span>
                  <span className="shrink-0 text-[11px] text-zinc-400">{s.tables} 张表</span>
                  {s.mounts > 0 && <span className="hidden shrink-0 rounded-full border border-white/[0.08] px-2 py-0.5 text-[11px] text-zinc-400 sm:inline">{s.mounts} 个会话</span>}
                  <span className={`shrink-0 rounded-full border px-2 py-0.5 text-[11px] ${s.c}`}>{s.status}</span>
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

              <h3 className="mt-2 text-xl font-bold text-white [font-family:var(--font-red-hat-display)]">SQL 之外，也能用 Python</h3>
              <p className="mt-1 text-sm text-zinc-400">需要进一步探索时，让 Agent 在隔离沙箱里处理数据、做计算，过程与工具输出可以查看。</p>
            </div>
            <div className="min-w-0 flex-1 overflow-x-auto rounded-xl border border-white/[0.06] p-4 font-mono text-[11.5px] leading-relaxed" style={{ background: 'rgba(0,0,0,0.35)' }}>
              <div className="mb-2.5 flex items-center gap-1.5 text-[11px] text-zinc-400">
                <span className="h-2 w-2 rounded-full" style={{ background: '#ff5f56' }} />
                <span className="h-2 w-2 rounded-full" style={{ background: '#febc2e' }} />
                <span className="h-2 w-2 rounded-full" style={{ background: '#28c840' }} />
                <span className="ml-1.5">run_python · sandbox</span>
              </div>
              {SANDBOX_CODE.map((l, i) => (
                <div key={i} className={`${l.c} whitespace-nowrap`}>
                  <span className="mr-2 select-none text-white/15">{i + 1}</span>{l.t}
                </div>
              ))}
            </div>
            <div className="flex items-center gap-2 text-[11px]">
              <span className="flex items-center gap-1.5 rounded-full border border-emerald-400/20 px-2.5 py-1 text-emerald-400" style={{ background: 'rgba(52,211,153,0.06)' }}>
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />在隔离沙箱中执行
              </span>
              <span className="text-zinc-400">Python 分析示例</span>
            </div>
          </motion.div>

          {/* Card 3 — 多表入仓 */}
          <motion.div {...slideUp(0.16)}
            className="group md:col-span-4 flex flex-col gap-5 rounded-2xl border border-white/[0.055] p-6 transition-all duration-500 hover:border-emerald-500/[0.18] hover:shadow-[0_0_0_1px_rgba(52,211,153,0.07),0_16px_48px_rgba(0,0,0,0.5)]"
            style={{ background: 'rgba(255,255,255,0.018)' }}
          >
            <div>

              <h3 className="mt-2 text-xl font-bold text-white [font-family:var(--font-red-hat-display)]">把表整理成可查询的数据</h3>
              <p className="mt-1 text-sm text-zinc-400">数据空间把导入的 CSV 表整理进 DuckDB，支持同一空间内的多表查询。</p>
            </div>
            <div className="flex flex-col items-center gap-2 py-1">
              <div className="flex gap-2">
                {['orders', 'refunds', 'channels'].map(t => (
                  <span key={t} className="rounded-lg border border-white/[0.07] px-2.5 py-1.5 font-mono text-[11px] text-zinc-400" style={{ background: 'rgba(255,255,255,0.02)' }}>{t}</span>
                ))}
              </div>
              <span className="text-white/20">↓</span>
              <div className="flex items-center gap-2 rounded-lg border border-emerald-400/20 px-3 py-1.5 text-[12px] text-emerald-300" style={{ background: 'rgba(52,211,153,0.06)' }}>
                <span>▦</span> DuckDB 数仓
              </div>
              <span className="text-white/20">↓</span>
              <div className="w-full rounded-lg border border-white/[0.05] px-3 py-2 font-mono text-[10.5px] text-blue-300" style={{ background: 'rgba(0,0,0,0.3)' }}>
                SELECT channel, SUM(net)<br />FROM revenue_by_order …
              </div>
            </div>
          </motion.div>

          {/* Card 4 — 先检查质量，再发布结果 */}
          <motion.div {...slideUp(0.24)}
            className="group md:col-span-4 flex flex-col gap-5 rounded-2xl border border-white/[0.055] p-6 transition-all duration-500 hover:border-amber-500/[0.18] hover:shadow-[0_0_0_1px_rgba(251,191,36,0.07),0_16px_48px_rgba(0,0,0,0.5)]"
            style={{ background: 'rgba(255,255,255,0.018)' }}
          >
            <div>

              <h3 className="mt-2 text-xl font-bold text-white [font-family:var(--font-red-hat-display)]">先检查质量，再发布结果</h3>
              <p className="mt-1 text-sm text-zinc-400">固定收入分析检查重复键、金额和日期；检查失败，不覆盖上次成功快照。</p>
            </div>
            <div className="flex flex-col gap-2.5">
              {CLEAN_STEPS.map(s => (
                <div key={s.label} className="flex items-center gap-3">
                  <div className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] text-emerald-400" style={{ background: 'rgba(52,211,153,0.08)' }}>✓</div>
                  <span className="flex-1 text-[13px] text-zinc-300">{s.label}</span>
                  <span className={`shrink-0 rounded-full border px-2 py-0.5 text-[11px] ${s.c}`}>{s.tag}</span>
                </div>
              ))}
            </div>
            <p className="mt-auto rounded-lg bg-amber-300/[0.06] px-3 py-3 text-xs leading-6 text-amber-200/90">遇到问题先停下来核对，保留原结果，不静默修改源数据。</p>
          </motion.div>

          {/* Card 5 — Agent 链路 */}
          <motion.div {...slideUp(0.32)}
            className="group md:col-span-4 flex flex-col gap-5 rounded-2xl border border-white/[0.055] p-6 transition-all duration-500 hover:border-blue-500/[0.2] hover:shadow-[0_0_0_1px_rgba(59,130,246,0.08),0_16px_48px_rgba(0,0,0,0.5)]"
            style={{ background: 'rgba(255,255,255,0.018)' }}
          >
            <div>

              <h3 className="mt-2 text-xl font-bold text-white [font-family:var(--font-red-hat-display)]">调查过程，有迹可循</h3>
              <p className="mt-1 text-sm text-zinc-400">查看执行步骤与结果，重要判断由你复核。</p>
            </div>
            <div className="flex flex-col">
              {AGENT_STEPS.map((step, i) => (
                <div key={step.fn} className="flex gap-3">
                  <div className="flex flex-col items-center">
                    <div className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] text-emerald-400" style={{ background: 'rgba(52,211,153,0.08)' }}>✓</div>
                    {i < AGENT_STEPS.length - 1 && <div className="mx-auto w-px flex-1 my-1.5" style={{ background: 'rgba(255,255,255,0.05)' }} />}
                  </div>
                  <div className="pb-4">
                    <div className="text-[12px] font-medium text-zinc-300 font-mono">{step.fn}</div>
                    <div className="mt-0.5 text-[11px] text-zinc-400">{step.detail}</div>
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

          <h2 className="text-[28px] font-extrabold tracking-[-0.04em] text-white md:text-[40px] [font-family:var(--font-red-hat-display)]">
            把结果变成看得懂的图
          </h2>
          <p className="mx-auto mt-4 max-w-2xl text-sm leading-relaxed text-zinc-400">
            用趋势看时间变化，用对比找差异，用构成解释分布。<span className="text-zinc-300">交互图表与分析表格</span>帮助你读懂结果，再回到数据与口径核对。
          </p>
        </motion.div>

        <motion.div {...slideUp(0.08)} className="grid grid-cols-3 gap-2.5 sm:grid-cols-4 md:grid-cols-6">
          {GALLERY.map(g => (
            <div key={g.key} className="group/tile flex flex-col items-center gap-2 rounded-xl border border-white/[0.055] p-3 transition-all duration-300 hover:border-violet-400/25 hover:bg-white/[0.025] hover:-translate-y-0.5" style={{ background: 'rgba(255,255,255,0.012)' }}>
              <div className="flex h-12 w-full items-center justify-center px-2 opacity-75 transition-opacity duration-300 group-hover/tile:opacity-100">
                <ChartThumb type={g.key} />
              </div>
              <div className="text-[11.5px] text-zinc-300">{g.name}</div>
              <span className="rounded-full border border-white/[0.07] px-1.5 py-0.5 text-[11px] text-zinc-400">{g.dim}</span>
            </div>
          ))}
        </motion.div>

        <motion.p {...slideUp(0.16)} className="mt-7 text-center text-[12px] text-zinc-400">
          图表类型示意 · 可视化用于解释结果，业务判断仍需结合口径与证据
        </motion.p>
      </section>

      {/* ── Semantic layer + ER ── */}
      <section id="semantic" className="relative z-10 mx-auto mt-24 w-full px-5 pb-4 md:px-8" style={{ maxWidth: 1100 }}>
        <motion.div {...slideUp()} className="text-center">

          <h2 className="text-[28px] font-extrabold tracking-[-0.04em] text-white md:text-[38px] [font-family:var(--font-red-hat-display)]">
            让分析从数据上下文开始
          </h2>
          <p className="mx-auto mt-4 max-w-xl text-sm leading-relaxed text-zinc-400">
            数据空间支持结构画像、表义与关系候选。<span className="text-zinc-300">AI 有上下文可参考，你也有明确的业务口径可确认。</span>候选关系是调查线索，不能替代正式定义。
          </p>
        </motion.div>

        {/* ER diagram */}
        <motion.div {...slideUp(0.08)} className="mt-12 rounded-2xl border border-white/[0.055] p-6 md:p-8" style={{ background: 'rgba(255,255,255,0.018)' }}>
          <div className="mb-5 flex flex-wrap items-center gap-2 text-[12px] text-zinc-400">
            <span className="flex h-5 w-5 items-center justify-center rounded-md text-[11px] text-emerald-300" style={{ background: 'rgba(52,211,153,0.12)' }}>▦</span>
            数据空间关系示意 · 销售数据
            <span className="ml-auto rounded-full border border-emerald-400/20 px-2.5 py-0.5 text-[11px] text-emerald-400" style={{ background: 'rgba(52,211,153,0.06)' }}>关系候选待核对</span>
          </div>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            {ER_ENTITIES.map((e, idx) => (
              <div key={e.name} className={`rounded-xl border p-0 overflow-hidden ${idx === 0 ? 'border-blue-400/25' : 'border-white/[0.07]'}`} style={{ background: 'rgba(0,0,0,0.3)' }}>
                <div className="flex items-center justify-between border-b border-white/[0.06] px-3.5 py-2" style={{ background: idx === 0 ? 'rgba(96,165,250,0.08)' : 'rgba(255,255,255,0.02)' }}>
                  <span className="font-mono text-[12px] font-semibold text-zinc-200">{e.name}</span>
                  <span className="text-[11px] text-zinc-400">{e.label}</span>
                </div>
                <div className="flex flex-col">
                  {e.fields.map(f => (
                    <div key={f.c} className="flex items-center gap-2 border-b border-white/[0.03] px-3.5 py-1.5 last:border-0">
                      <span className="flex-1 font-mono text-[11.5px] text-zinc-400">{f.c}</span>
                      {f.tag === 'PK' && <span className="rounded border border-amber-400/25 px-1.5 py-0.5 text-[11px] text-amber-300">PK</span>}
                      {f.tag === 'FK' && <span className="rounded border border-blue-400/25 px-1.5 py-0.5 text-[11px] text-blue-300">FK</span>}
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
                <span className="text-zinc-400">──</span>
                <span className="rounded border border-emerald-400/20 px-1.5 py-0.5 font-mono text-[11px] text-emerald-300">{edge.card}</span>
                <span className="text-zinc-400">──▶</span>
                <span className="font-mono text-zinc-400">{edge.to}</span>
                <span className="ml-auto flex items-center gap-1.5 text-[11px] text-zinc-400">
                  <span className="font-medium text-emerald-300">{edge.note}</span>
                </span>
              </div>
            ))}
          </div>
        </motion.div>

        <div className="mt-5 grid gap-5 md:grid-cols-3">
          {CONTEXT_STEPS.map(step => <motion.div key={step.t} {...slideUp(0.1)} className="p-4"><h3 className="text-base font-medium text-zinc-200">{step.t}</h3><p className="mt-3 text-sm leading-7 text-zinc-400">{step.d}</p></motion.div>)}
        </div>
      </section>

      {/* ── Trust / Evidence Pack ── */}
      <section id="trust" className="relative z-10 mx-auto mt-28 w-full px-5 pb-8 md:px-8" style={{ maxWidth: 1100 }}>
        <motion.div {...slideUp()} className="text-center">

          <h2 className="text-[28px] font-extrabold tracking-[-0.04em] text-white md:text-[38px] [font-family:var(--font-red-hat-display)]">
            结论可以追问，依据可以展开
          </h2>
          <p className="mx-auto mt-4 max-w-xl text-sm leading-relaxed text-zinc-400">
            确认口径的分析，保留版本、SQL、计算结果与快照。<span className="text-zinc-300">看到一个数字，也能知道它是怎样算出来的。</span>缺少支持的原因，明确留下不确定性。
          </p>
        </motion.div>

        <div className="mt-12 grid grid-cols-1 gap-3 md:grid-cols-2">
          <motion.div {...slideUp(0.08)} data-ui className="rounded-2xl border border-white/[0.06] p-6" style={{ background: 'rgba(255,255,255,0.018)' }}>
            <h3 className="text-base font-semibold text-zinc-200">让判断停在证据支持的地方</h3>
            <div className="mt-6 space-y-4">
              <div className="rounded-xl bg-emerald-400/[0.06] p-4"><p className="text-sm font-medium text-emerald-300">计算已核对</p><p className="mt-2 text-sm leading-7 text-zinc-300">净收入下降 ¥14,400；已支付减少与退款增加的合计一致。</p></div>
              <div className="rounded-xl bg-blue-400/[0.06] p-4"><p className="text-sm font-medium text-blue-300">贡献已拆解</p><p className="mt-2 text-sm leading-7 text-zinc-300">搜索渠道贡献下降额的 50%，提示你优先查看相关订单。</p></div>
              <div className="rounded-xl bg-amber-400/[0.06] p-4"><p className="text-sm font-medium text-amber-200">原因待补证据</p><p className="mt-2 text-sm leading-7 text-zinc-300">缺少活动与投放数据，不能直接归因于营销策略。</p></div>
            </div>
            <p className="mt-5 text-xs leading-6 text-zinc-400">合成案例示意。数值一致、业务口径与因果判断有各自的验证范围。</p>
          </motion.div>

          {/* Lineage trace */}
          <motion.div {...slideUp(0.16)} className="rounded-2xl border border-white/[0.06] p-6" style={{ background: 'rgba(255,255,255,0.018)' }}>
            <div className="mb-5 text-[13px] font-semibold text-zinc-300">分析依据 · 从数字回到定义</div>
            <div className="flex flex-col">
              {LINEAGE.map((step, i) => (
                <div key={step.k} className="flex gap-3">
                  <div className="flex flex-col items-center">
                    <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: step.accent, boxShadow: `0 0 6px ${step.accent}66` }} />
                    {i < LINEAGE.length - 1 && <div className="my-1 w-px flex-1" style={{ background: 'rgba(255,255,255,0.08)' }} />}
                  </div>
                  <div className="pb-3.5 min-w-0">
                    <div className="text-[10.5px] uppercase tracking-wide text-zinc-400">{step.k}</div>
                    <div className="mt-0.5 truncate font-mono text-[11.5px] text-zinc-300">{step.v}</div>
                  </div>
                </div>
              ))}
            </div>
            <div className="mt-1 flex flex-wrap gap-2">
              {GUARDRAILS.map(g => (
                <span key={g} className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.08] px-2.5 py-1 text-[10.5px] text-zinc-400" style={{ background: 'rgba(255,255,255,0.02)' }}>
                  <span className="h-1.5 w-1.5 rounded-full bg-blue-400/70" />{g}
                </span>
              ))}
            </div>
          </motion.div>
        </div>
      </section>

      <section id="faq" className="relative z-10 mx-auto mt-24 max-w-[1050px] scroll-mt-8 px-5 md:px-8">
        <motion.div {...slideUp()} className="mb-8"><h2 className="text-[28px] font-bold tracking-tight text-white md:text-[38px]">开始前，你可能想知道</h2><p className="mt-4 text-base leading-7 text-zinc-400">能力、数据与使用方式，先说清楚。</p></motion.div>
        <div className="grid items-start gap-3 md:grid-cols-2">
          {FAQ.map(item => <details key={item.q} className="group rounded-xl bg-white/[0.03] p-5"><summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-4 text-sm font-medium leading-6 text-zinc-200">{item.q}<span aria-hidden="true" className="shrink-0 text-xl text-blue-300 transition-transform group-open:rotate-45">+</span></summary><p className="mt-4 text-sm leading-7 text-zinc-400">{item.a}</p></details>)}
        </div>
      </section>

      <section id="start" className="relative z-10 mx-auto my-24 max-w-[1200px] px-5 md:my-32 md:px-8">
        <motion.div {...slideUp()} className="flex flex-col items-start justify-between gap-8 rounded-2xl border border-blue-400/15 bg-blue-400/[0.045] px-6 py-10 md:flex-row md:items-center md:px-12 md:py-14">
          <div><h2 className="text-[28px] font-bold tracking-tight text-white md:text-[36px]">让下一次复盘，从这里接着做</h2><p className="mt-4 max-w-xl text-sm leading-7 text-zinc-300">从一个数据项目开始，把反复解释的数字，变成可查看、可核对、可继续的分析。</p><p className="mt-3 text-xs leading-6 text-zinc-400">当前为工作台体验入口；独立桌面安装包准备中。</p></div>
          <a href={workbenchHref} className="inline-flex min-h-12 shrink-0 items-center rounded-xl bg-white px-7 py-3.5 text-sm font-bold text-black transition hover:bg-blue-100">进入工作台</a>
        </motion.div>
      </section>
      <footer className="relative z-10 mx-auto flex max-w-[1480px] flex-wrap items-center justify-between gap-5 px-5 pb-8 text-xs leading-6 text-zinc-400 md:px-8"><span className="text-base font-semibold tracking-tight text-zinc-200">OpsMind</span><p>有依据的数据分析，留得下的分析方法。</p><a href="#faq" className="min-h-11 py-3 hover:text-white">使用与数据说明</a></footer>

      <style>{`
        .landing-page { color-scheme: dark; }
        .landing-page section { scroll-margin-top: 24px; }
        .landing-page :is(button, a, summary):focus-visible { outline: 2px solid #93c5fd; outline-offset: 5px; }
        .landing-page button, .landing-page a, .landing-page summary { -webkit-tap-highlight-color: transparent; }
        .landing-page summary::-webkit-details-marker { display: none; }
        @media (prefers-reduced-motion: reduce) {
          .landing-page *, .landing-page *::before, .landing-page *::after { animation: none !important; transition: none !important; scroll-behavior: auto !important; }
        }
        @keyframes blink { 0%,100%{opacity:1} 50%{opacity:0} }
        @keyframes dot-pulse { 0%,100%{opacity:0.25} 50%{opacity:1} }
      `}</style>

    </main>
    </MotionConfig>
  )
}
