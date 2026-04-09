'use client'

import { useEffect, useState } from 'react'
import { useRouter } from 'next/navigation'
import { motion, AnimatePresence } from 'framer-motion'
import { isAuthenticated } from '@/lib/auth'

// ── 常量 ──────────────────────────────────────────────────────

const DEMO_QUERY = '帮我算一下昨天各渠道的投流 ROI，扣掉退货'

const EXCEL_ROWS = [
  ['SKU',   '渠道',   '曝光量',    '点击数',   '花费(¥)',  '净利(¥)',   '退货率', '备注'],
  ['A-001', 'TikTok', '234,512',  '8,923',   '12,440',  '#VALUE!',  '12.3%', '待复核'],
  ['A-001', '直通车', '189,234',  '12,445',  '9,320',   '3,892',    '8.1%',  ''],
  ['B-003', 'TikTok', '445,221',  '#REF!',   '#VALUE!', '#VALUE!',  '–',     '数据缺失'],
  ['B-003', '直通车', '312,009',  '9,114',   '8,880',   '2,210',    '11.7%', ''],
  ['C-022', 'TikTok', '98,774',   '2,334',   '3,100',   '=F6-E6',   '14.2%', '公式错误'],
  ['C-022', '搜索词', '553,100',  '18,992',  '21,003',  '7,445',    '9.9%',  ''],
  ['D-117', 'TikTok', '=SUM(C2)','#VALUE!', '#VALUE!', '#VALUE!',  '#N/A',  '循环引用'],
  ['D-117', '直通车', '77,234',   '4,001',   '5,600',   '1,992',    '16.0%', ''],
  ['E-009', '聚划算', '1,234,009','44,203',  '38,991',  '12,334',   '7.4%',  ''],
  ['E-009', 'TikTok', '334,220',  '9,002',   '10,100',  '=VLOOKUP', '#REF!', ''],
  ['F-043', '直通车', '88,123',   '3,221',   '4,012',   '1,102',    '22.1%', '高退货'],
]

const TABS = [
  {
    id: 'ecom',
    emoji: '🛒',
    label: '电商 / 跨境老板',
    headline: '每天早晨，3 秒看透真实利润',
    body: '不用再等财务汇总。把昨天的直通车、TikTok 投流数据、退货率 CSV 拖进来，AI 自动清洗对账，直接给你生成今天的净利润 Stat Card。',
    query: '帮我算昨天各渠道投流的真实 ROI，扣掉退货',
    metrics: [
      { label: 'TikTok ROI', value: '3.2×', color: '#34d399' },
      { label: '直通车 ROI', value: '1.8×', color: '#60a5fa' },
      { label: '净利润', value: '¥24,441', color: '#f7cc8f' },
    ],
  },
  {
    id: 'media',
    emoji: '📊',
    label: '新媒体 / 内容团队',
    headline: '告别丑陋默认图表，PPT 秒杀全场',
    body: '小红书互动数据、公众号阅读趋势太乱？一键生成带高级暗黑特效的交互式图表，直接截图贴进周报，老板会以为你雇了专业数据分析师。',
    query: '把上周各平台互动率画成对比柱状图',
    metrics: [
      { label: '小红书互动率', value: '4.7%', color: '#f43f5e' },
      { label: '公众号打开率', value: '12.3%', color: '#a78bfa' },
      { label: '同比增长', value: '+28%', color: '#34d399' },
    ],
  },
  {
    id: 'hr',
    emoji: '👔',
    label: '行政 / HR / 销售',
    headline: '用说话，代替复杂 Excel 公式',
    body: '不会写 VLOOKUP？不需要。直接问"帮我把上个月迟到超过 3 次、业绩倒数后 20% 的员工名单提取出来"，结果立刻呈现。',
    query: '迟到超 3 次 且 业绩后 20% 的员工列表',
    metrics: [
      { label: '筛选结果', value: '7 人', color: '#f87171' },
      { label: '平均迟到', value: '4.3 次', color: '#fbbf24' },
      { label: '团队达标率', value: '93.2%', color: '#34d399' },
    ],
  },
]

// ── 组件 ──────────────────────────────────────────────────────

export default function LandingPage() {
  const router = useRouter()
  const [authed, setAuthed] = useState(false)
  const [activeTab, setActiveTab] = useState(0)

  // demo 动画状态
  const [typedQuery, setTypedQuery] = useState('')
  const [phase, setPhase] = useState<'idle' | 'typing' | 'thinking' | 'chart'>('idle')

  useEffect(() => {
    setAuthed(isAuthenticated())
  }, [])

  // 打字机
  useEffect(() => {
    if (phase !== 'typing') return
    let i = 0
    const id = setInterval(() => {
      i++
      setTypedQuery(DEMO_QUERY.slice(0, i))
      if (i >= DEMO_QUERY.length) clearInterval(id)
    }, 52)
    return () => clearInterval(id)
  }, [phase])

  // 阶段推进
  useEffect(() => {
    const t1 = setTimeout(() => setPhase('typing'), 900)
    return () => clearTimeout(t1)
  }, [])

  useEffect(() => {
    if (phase === 'typing' && typedQuery.length === DEMO_QUERY.length) {
      const t = setTimeout(() => setPhase('thinking'), 420)
      return () => clearTimeout(t)
    }
    if (phase === 'thinking') {
      const t = setTimeout(() => setPhase('chart'), 1600)
      return () => clearTimeout(t)
    }
  }, [phase, typedQuery])

  const enterProduct = () => router.push(authed ? '/' : '/login')

  return (
    <main className="relative min-h-screen overflow-x-hidden bg-zinc-950 text-white">

      {/* 背景光晕 */}
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_80%_40%_at_50%_0%,rgba(37,99,235,0.14),transparent)]" />

      {/* ── Nav ──────────────────────────────────────────── */}
      <nav className="relative mx-auto flex max-w-7xl items-center justify-between px-6 py-5 md:px-10">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-amber-400/30 to-amber-600/15 text-amber-300 text-sm">
            ✦
          </div>
          <span className="text-base font-bold tracking-tight text-white [font-family:var(--font-red-hat-display)]">
            OpsMind
          </span>
        </div>
        <button
          onClick={enterProduct}
          className="rounded-full border border-white/10 bg-white/5 px-4 py-2 text-sm font-semibold text-zinc-300 backdrop-blur-md transition hover:bg-white/10 hover:text-white"
        >
          进入工作台 →
        </button>
      </nav>

      {/* ── Hero 文案 ─────────────────────────────────────── */}
      <section className="relative mx-auto max-w-3xl px-6 pt-10 pb-6 text-center md:pt-14">
        <motion.div
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.55, ease: [0.16, 1, 0.3, 1] }}
        >
          <span className="inline-block rounded-full border border-amber-400/20 bg-amber-400/8 px-3.5 py-1 text-xs font-bold tracking-[0.14em] text-amber-300 uppercase">
            不要再把生命浪费在透视表上
          </span>
          <h1 className="mt-5 text-5xl font-extrabold leading-[1.08] tracking-[-0.055em] text-white md:text-[68px] [font-family:var(--font-red-hat-display)]">
            丢进流水账
            <br />
            <span className="bg-gradient-to-r from-blue-300 via-blue-400 to-emerald-300 bg-clip-text text-transparent">
              3 秒出利润图
            </span>
          </h1>
          <p className="mx-auto mt-5 max-w-xl text-lg leading-relaxed text-zinc-400">
            无需 SQL，无需公式。大白话提问，AI 自动规划分析路径，生成交互式图表与结论。
          </p>
          <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
            <button
              onClick={enterProduct}
              className="rounded-xl bg-white px-7 py-3.5 text-sm font-bold text-black shadow-[0_0_32px_rgba(255,255,255,0.1)] transition hover:scale-[1.03]"
            >
              免费开始使用
            </button>
            <a href="#usecases" className="px-5 py-3.5 text-sm text-zinc-400 transition hover:text-white">
              查看使用场景 ↓
            </a>
          </div>
        </motion.div>
      </section>

      {/* ── Before / After ────────────────────────────────── */}
      <section className="mx-auto mt-8 max-w-7xl px-4 md:px-8">
        <div className="grid gap-3 lg:grid-cols-2">

          {/* BEFORE — Excel 地狱 */}
          <motion.div
            initial={{ opacity: 0, x: -18 }}
            animate={{ opacity: 1, x: 0 }}
            transition={{ duration: 0.55, delay: 0.15 }}
            className="relative overflow-hidden rounded-2xl border border-white/8"
          >
            {/* 标签 */}
            <div className="absolute left-3 top-[52px] z-10">
              <span className="rounded-full border border-red-400/25 bg-red-950/70 px-2.5 py-0.5 text-[10px] font-bold tracking-widest text-red-400 uppercase backdrop-blur-sm">
                Before
              </span>
            </div>

            {/* Excel 标题栏 */}
            <div className="flex items-center gap-1.5 border-b border-white/8 bg-[#1a5c38]/50 px-4 py-2.5">
              <span className="h-2.5 w-2.5 rounded-full bg-red-400/80" />
              <span className="h-2.5 w-2.5 rounded-full bg-amber-300/80" />
              <span className="h-2.5 w-2.5 rounded-full bg-green-400/80" />
              <span className="ml-3 font-mono text-[11px] text-white/35 truncate">
                投流ROI汇总_0312_最终版_v3_改.xlsx
              </span>
              <span className="ml-auto shrink-0 rounded border border-red-400/30 bg-red-400/10 px-2 py-0.5 text-[10px] font-semibold text-red-300">
                未保存
              </span>
            </div>

            {/* 公式栏 */}
            <div className="flex items-center gap-2 border-b border-white/6 bg-[#0d3320]/40 px-3 py-1.5">
              <span className="font-mono text-[12px] text-green-500/50">fx</span>
              <span className="font-mono text-[11px] text-red-400 truncate">
                =VLOOKUP(A8,数据源!$A:$F,4,FALSE)
              </span>
            </div>

            {/* 表格 */}
            <div className="overflow-x-auto bg-[#091a11]/70 backdrop-blur-sm">
              <table className="w-full min-w-[560px] border-collapse font-mono text-[11px]">
                <thead>
                  <tr className="bg-[#1a5c38]/20">
                    <th className="w-7 border border-white/6 px-1 py-1 text-center text-zinc-600 font-normal" />
                    {['A','B','C','D','E','F','G','H'].map(c => (
                      <th key={c} className="border border-white/6 px-2 py-1 text-center text-zinc-500 font-normal">{c}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {EXCEL_ROWS.map((row, ri) => (
                    <tr key={ri} className={ri === 0 ? 'bg-[#1a5c38]/25' : 'hover:bg-white/[0.015]'}>
                      <td className="border border-white/5 px-1.5 py-1 text-center text-zinc-600">{ri}</td>
                      {row.map((cell, ci) => {
                        const isError = cell.startsWith('#') || (cell.startsWith('=') && ri > 0)
                        const isHeader = ri === 0
                        return (
                          <td
                            key={ci}
                            className={`border border-white/5 px-2 py-1 whitespace-nowrap ${
                              isError   ? 'bg-red-900/25 text-red-400' :
                              isHeader  ? 'bg-[#1a5c38]/15 font-semibold text-zinc-300' :
                                          'text-zinc-400'
                            }`}
                          >
                            {cell}
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* 错误弹窗 */}
            <motion.div
              initial={{ opacity: 0, scale: 0.88, y: 12 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              transition={{ delay: 1.0, duration: 0.32, ease: [0.16, 1, 0.3, 1] }}
              className="absolute bottom-5 left-1/2 w-[272px] -translate-x-1/2"
            >
              <div className="overflow-hidden rounded-xl border border-red-400/20 bg-zinc-900/96 shadow-[0_12px_48px_rgba(0,0,0,0.7)] backdrop-blur-md">
                <div className="flex items-center gap-2 border-b border-red-400/12 bg-red-950/40 px-3 py-2">
                  <span className="text-[15px]">⚠️</span>
                  <span className="text-[12px] font-semibold text-red-300">Microsoft Excel</span>
                  <span className="ml-auto cursor-pointer text-[11px] text-zinc-500 hover:text-white">✕</span>
                </div>
                <div className="px-4 py-3">
                  <p className="text-[12px] leading-5 text-zinc-300">
                    <span className="font-bold text-red-400">#VALUE!</span> 工作表包含循环引用，无法完成计算。
                  </p>
                  <p className="mt-1 text-[11px] text-zinc-500">已有 4 个单元格返回错误值。</p>
                  <div className="mt-3 flex justify-end gap-2">
                    <button className="rounded border border-white/8 bg-white/4 px-3 py-1 text-[11px] text-zinc-400 hover:bg-white/8">
                      忽略
                    </button>
                    <button className="rounded border border-blue-500/25 bg-blue-600/18 px-3 py-1 text-[11px] text-blue-300 hover:bg-blue-600/28">
                      确定
                    </button>
                  </div>
                </div>
              </div>
            </motion.div>
          </motion.div>

          {/* AFTER — OpsMind */}
          <motion.div
            initial={{ opacity: 0, x: 18 }}
            animate={{ opacity: 1, x: 0 }}
            transition={{ duration: 0.55, delay: 0.28 }}
            className="relative overflow-hidden rounded-2xl border border-blue-400/12 bg-zinc-900/50 backdrop-blur-sm"
          >
            {/* 标签 */}
            <div className="absolute right-3 top-[52px] z-10">
              <span className="rounded-full border border-emerald-400/25 bg-emerald-950/70 px-2.5 py-0.5 text-[10px] font-bold tracking-widest text-emerald-400 uppercase backdrop-blur-sm">
                After
              </span>
            </div>

            {/* 窗口标题栏 */}
            <div className="flex items-center gap-1.5 border-b border-white/8 bg-zinc-900/80 px-4 py-2.5">
              <span className="h-2.5 w-2.5 rounded-full bg-red-400/55" />
              <span className="h-2.5 w-2.5 rounded-full bg-amber-300/55" />
              <span className="h-2.5 w-2.5 rounded-full bg-green-400/55" />
              <span className="mx-auto text-[11px] tracking-[0.22em] text-zinc-500">OPSMIND</span>
            </div>

            {/* 对话区 */}
            <div className="flex flex-col gap-4 p-5">

              {/* 用户气泡 */}
              <div className="flex justify-end">
                <div className="max-w-[88%] rounded-2xl rounded-tr-sm border border-blue-400/18 bg-blue-900/18 px-4 py-3 text-sm text-zinc-100">
                  {typedQuery}
                  {phase === 'typing' && typedQuery.length < DEMO_QUERY.length && (
                    <span className="ml-0.5 inline-block h-[1em] w-0.5 animate-[cursor-blink_0.9s_step-end_infinite] bg-blue-300 align-middle" />
                  )}
                </div>
              </div>

              {/* 思考 / 结果 */}
              <AnimatePresence>
                {(phase === 'thinking' || phase === 'chart') && (
                  <motion.div
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.3 }}
                    className="flex flex-col gap-3"
                  >
                    {/* 状态行 */}
                    <div className="flex items-center gap-2">
                      <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.8)]" />
                      <span className="text-[11px] text-zinc-500">
                        {phase === 'thinking'
                          ? '正在清洗数据，对齐净利润口径…'
                          : 'Agent 完成 · 3 项工具调用'}
                      </span>
                      {phase === 'thinking' && (
                        <span className="flex gap-1">
                          {[0, 1, 2].map(i => (
                            <span
                              key={i}
                              className="h-1 w-1 rounded-full bg-zinc-500 animate-[pulse-dot_1.2s_ease-in-out_infinite]"
                              style={{ animationDelay: `${i * 0.2}s` }}
                            />
                          ))}
                        </span>
                      )}
                    </div>

                    {/* 图表卡片 */}
                    {phase === 'chart' && (
                      <motion.div
                        initial={{ opacity: 0, y: 14 }}
                        animate={{ opacity: 1, y: 0 }}
                        transition={{ duration: 0.48, ease: [0.16, 1, 0.3, 1] }}
                        className="rounded-2xl border border-white/8 bg-black/30 p-4"
                      >
                        {/* KPI cards */}
                        <div className="grid grid-cols-3 gap-2 mb-4">
                          {[
                            { label: 'TikTok ROI', value: '3.2×',    color: '#34d399' },
                            { label: '直通车 ROI', value: '1.8×',    color: '#60a5fa' },
                            { label: '净利润',     value: '¥24,441', color: '#f7cc8f' },
                          ].map((m, i) => (
                            <motion.div
                              key={m.label}
                              initial={{ opacity: 0, scale: 0.88 }}
                              animate={{ opacity: 1, scale: 1 }}
                              transition={{ delay: i * 0.08 + 0.05, duration: 0.28 }}
                              className="rounded-xl border border-white/6 bg-white/[0.03] p-3 text-center"
                            >
                              <div className="text-[10px] text-zinc-500 leading-tight">{m.label}</div>
                              <div className="mt-1 text-xl font-bold" style={{ color: m.color }}>
                                {m.value}
                              </div>
                            </motion.div>
                          ))}
                        </div>

                        {/* SVG 折线图 */}
                        <div className="relative overflow-hidden rounded-xl border border-white/6 bg-black/20 px-3 pt-4 pb-3">
                          <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_28%_50%,rgba(37,99,235,0.11),transparent_48%),radial-gradient(circle_at_72%_50%,rgba(52,211,153,0.08),transparent_48%)]" />
                          <svg viewBox="0 0 400 150" className="w-full h-[130px]">
                            <defs>
                              <linearGradient id="lp-blue" x1="0%" y1="0%" x2="100%" y2="0%">
                                <stop offset="0%" stopColor="#93c5fd" />
                                <stop offset="100%" stopColor="#3b82f6" />
                              </linearGradient>
                              <linearGradient id="lp-green" x1="0%" y1="0%" x2="100%" y2="0%">
                                <stop offset="0%" stopColor="#6ee7b7" />
                                <stop offset="100%" stopColor="#10b981" />
                              </linearGradient>
                              <filter id="lp-glow">
                                <feGaussianBlur stdDeviation="4" result="b" />
                                <feMerge>
                                  <feMergeNode in="b" />
                                  <feMergeNode in="SourceGraphic" />
                                </feMerge>
                              </filter>
                            </defs>

                            {/* 网格线 */}
                            <g stroke="rgba(255,255,255,0.045)" strokeWidth="1">
                              {[35, 75, 115].map(y => (
                                <line key={y} x1="18" y1={y} x2="382" y2={y} />
                              ))}
                            </g>

                            {/* 蓝线 */}
                            <motion.path
                              d="M18 128 C65 108 108 68 158 72 C208 76 248 98 288 58 C318 28 352 46 382 36"
                              fill="none"
                              stroke="url(#lp-blue)"
                              strokeWidth="2.5"
                              strokeLinecap="round"
                              filter="url(#lp-glow)"
                              initial={{ pathLength: 0, opacity: 0 }}
                              animate={{ pathLength: 1, opacity: 1 }}
                              transition={{ duration: 1.1, delay: 0.1, ease: 'easeOut' }}
                            />

                            {/* 绿线 */}
                            <motion.path
                              d="M18 136 C62 130 112 112 162 115 C212 118 252 88 298 92 C332 95 358 78 382 68"
                              fill="none"
                              stroke="url(#lp-green)"
                              strokeWidth="2"
                              strokeLinecap="round"
                              initial={{ pathLength: 0, opacity: 0 }}
                              animate={{ pathLength: 1, opacity: 0.88 }}
                              transition={{ duration: 1.1, delay: 0.3, ease: 'easeOut' }}
                            />

                            {/* 端点光点 */}
                            <motion.circle
                              cx="382" cy="36" r="4"
                              fill="#60a5fa"
                              filter="url(#lp-glow)"
                              initial={{ scale: 0 }}
                              animate={{ scale: 1 }}
                              transition={{ delay: 1.1 }}
                            />
                            <motion.circle
                              cx="382" cy="68" r="3.5"
                              fill="#34d399"
                              initial={{ scale: 0 }}
                              animate={{ scale: 1 }}
                              transition={{ delay: 1.3 }}
                            />
                          </svg>
                        </div>

                        {/* 图例 */}
                        <div className="mt-3 flex items-center gap-4 text-[11px] text-zinc-500">
                          <span className="flex items-center gap-1.5">
                            <span className="h-1.5 w-1.5 rounded-full bg-blue-300 shadow-[0_0_6px_rgba(96,165,250,0.7)]" />
                            TikTok 净利润
                          </span>
                          <span className="flex items-center gap-1.5">
                            <span className="h-1.5 w-1.5 rounded-full bg-emerald-300 shadow-[0_0_6px_rgba(52,211,153,0.7)]" />
                            直通车净利润
                          </span>
                        </div>
                      </motion.div>
                    )}
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          </motion.div>

        </div>
      </section>

      {/* ── Use Cases ─────────────────────────────────────── */}
      <section id="usecases" className="mx-auto mt-24 max-w-5xl px-6 pb-20 md:px-10">

        <div className="mb-10 text-center">
          <h2 className="text-3xl font-extrabold tracking-tight text-white md:text-4xl [font-family:var(--font-red-hat-display)]">
            你的团队，你的专属场景
          </h2>
          <p className="mt-3 text-zinc-500">不同角色，同一工具——说你们行业的黑话</p>
        </div>

        {/* Tab 切换 */}
        <div className="mb-8 flex flex-wrap justify-center gap-2">
          {TABS.map((tab, i) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(i)}
              className={`rounded-full px-4 py-2 text-sm font-semibold transition-all ${
                activeTab === i
                  ? 'bg-white text-black shadow-[0_0_24px_rgba(255,255,255,0.14)]'
                  : 'border border-white/10 text-zinc-400 hover:border-white/20 hover:text-white'
              }`}
            >
              {tab.emoji} {tab.label}
            </button>
          ))}
        </div>

        {/* Tab 内容 */}
        <AnimatePresence mode="wait">
          <motion.div
            key={activeTab}
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.24 }}
            className="rounded-2xl border border-white/8 bg-zinc-900/50 p-6 backdrop-blur-sm md:p-8"
          >
            <div className="grid gap-6 md:grid-cols-[1fr_auto] md:gap-8">

              {/* 左侧：文案 */}
              <div>
                <h3 className="text-xl font-bold text-white md:text-2xl [font-family:var(--font-red-hat-display)]">
                  {TABS[activeTab].headline}
                </h3>
                <p className="mt-3 leading-7 text-zinc-400">
                  {TABS[activeTab].body}
                </p>

                {/* 提问样式 */}
                <div className="mt-5 flex items-start gap-3 rounded-xl border border-blue-400/14 bg-blue-900/10 px-4 py-3">
                  <span className="mt-0.5 shrink-0 text-[11px] font-semibold text-zinc-500">用户</span>
                  <span className="text-sm text-zinc-200">
                    "{TABS[activeTab].query}"
                  </span>
                </div>
              </div>

              {/* 右侧：指标卡 */}
              <div className="flex flex-row gap-3 md:flex-col md:justify-center">
                {TABS[activeTab].metrics.map(m => (
                  <div
                    key={m.label}
                    className="min-w-[82px] rounded-xl border border-white/8 bg-white/[0.03] px-4 py-3 text-center"
                  >
                    <div className="whitespace-nowrap text-[10px] text-zinc-500">{m.label}</div>
                    <div className="mt-1 text-xl font-bold" style={{ color: m.color }}>
                      {m.value}
                    </div>
                  </div>
                ))}
              </div>

            </div>
          </motion.div>
        </AnimatePresence>
      </section>

      {/* ── Bottom CTA ────────────────────────────────────── */}
      <section className="border-t border-white/5 py-16 text-center">
        <p className="mb-5 text-sm text-zinc-500">准备好了吗？</p>
        <button
          onClick={enterProduct}
          className="rounded-xl bg-white px-8 py-4 font-bold text-black shadow-[0_0_40px_rgba(255,255,255,0.1)] transition hover:scale-[1.03]"
        >
          免费开始使用 →
        </button>
      </section>

    </main>
  )
}
