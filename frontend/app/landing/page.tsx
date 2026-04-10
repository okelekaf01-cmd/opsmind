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
  xAxis: { type: 'category', data: ['周一','周二','周三','周四','周五','周六','周日'], ...AXIS_STYLE },
  yAxis: { type: 'value', ...AXIS_STYLE, axisLabel: { ...AXIS_STYLE.axisLabel, formatter: (v: number) => `¥${(v/1000).toFixed(0)}k` } },
  series: [
    {
      name: 'TikTok 净利润', type: 'line', smooth: true,
      data: [3200,4100,3800,5500,6800,7200,8400],
      lineStyle: { color: '#60a5fa', width: 2 }, itemStyle: { color: '#60a5fa' }, showSymbol: false,
      areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1,
        colorStops: [{ offset: 0, color: 'rgba(96,165,250,0.2)' },{ offset: 1, color: 'rgba(96,165,250,0)' }] } },
    },
    {
      name: '直通车净利润', type: 'line', smooth: true,
      data: [2100,2400,2200,2800,3100,2900,3600],
      lineStyle: { color: '#34d399', width: 1.5 }, itemStyle: { color: '#34d399' }, showSymbol: false,
      areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1,
        colorStops: [{ offset: 0, color: 'rgba(52,211,153,0.12)' },{ offset: 1, color: 'rgba(52,211,153,0)' }] } },
    },
  ],
}

// ── Bento: Typewriter component ────────────────────────────────

const QUERIES = [
  '帮我算昨天各渠道的真实 ROI，扣掉退货',
  '上周哪个 SKU 退货率最高？',
  '把 Q3 利润趋势画成折线图',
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
    <div className="flex flex-col gap-3 mt-2">
      <div className="flex justify-end">
        <div className="inline-block max-w-[90%] rounded-2xl rounded-tr-sm border border-blue-400/15 bg-blue-950/25 px-4 py-2.5 text-sm text-zinc-100 min-h-[42px]">
          {text}
          <span className="inline-block ml-0.5 h-[0.85em] w-0.5 bg-blue-300/80 align-middle" style={{ animation: 'blink 0.9s step-end infinite' }} />
        </div>
      </div>
      {complete && (
        <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex items-center gap-2">
          <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 shadow-[0_0_5px_rgba(52,211,153,0.9)]" />
          <span className="text-[11px] text-zinc-500">Agent 正在理解问题…</span>
          {[0,1,2].map(i => (
            <span key={i} className="h-1 w-1 rounded-full bg-zinc-600" style={{ animation: `dot-pulse 1.2s ${i*0.2}s ease-in-out infinite` }} />
          ))}
        </motion.div>
      )}
      <div className="rounded-xl border border-white/[0.06] px-4 py-3 text-sm text-zinc-700" style={{ background: 'rgba(255,255,255,0.02)' }}>
        有问题，尽管问
      </div>
    </div>
  )
}

// ── Bento card data ────────────────────────────────────────────

const CLEAN_STEPS = [
  { label: '发现 3 行重复数据', tag: '已删除', c: 'text-emerald-400 border-emerald-400/20' },
  { label: '12 个缺失值补全', tag: '已填补', c: 'text-emerald-400 border-emerald-400/20' },
  { label: '2 个异常值截断', tag: '已截断', c: 'text-amber-400 border-amber-400/20' },
  { label: '生成数据质量报告', tag: '完成', c: 'text-blue-400 border-blue-400/20' },
]

const CHART_TYPES = [
  { name: '折线图', active: true },
  { name: '柱状图', active: false },
  { name: '饼图', active: false },
  { name: '散点图', active: false },
]

const AGENT_STEPS = [
  { fn: 'get_data_info', detail: '45 行 × 8 列 · 3 个异常值' },
  { fn: 'analyze_data', detail: '生成 3 张图表 · ROI 计算完成' },
  { fn: 'generate_chart', detail: '折线图 · KPI 卡片已输出' },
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
          {['功能', '定价', '文档', '联系我们'].map(label => (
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
          <h1 className="text-5xl font-extrabold leading-[1.06] tracking-[-0.06em] text-white md:text-[72px] [font-family:var(--font-red-hat-display)]">
            你负责提问
            <br />
            <span className="bg-gradient-to-r from-blue-300 via-blue-400 to-emerald-300 bg-clip-text text-transparent">
              AI 负责找答案和出图
            </span>
          </h1>
          <p className="mx-auto mt-5 max-w-lg text-[17px] leading-relaxed text-zinc-500">
            把知识文档和业务数据交给 AI，直接得到清晰结论、图表和分析结果。
          </p>
          <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
            <button onClick={go} className="rounded-xl bg-white px-7 py-3.5 text-sm font-bold text-black shadow-[0_0_28px_rgba(255,255,255,0.1)] transition hover:scale-[1.02]">
              免费开始使用
            </button>
            <a href="#features" className="px-5 py-3.5 text-sm text-zinc-600 transition hover:text-zinc-300">
              查看功能 ↓
            </a>
          </div>
        </motion.div>
      </section>

      {/* ── Product Window ── */}
      <section className="relative z-10 w-full px-5 md:px-8">
        <div className="mx-auto" style={{ maxWidth: 1480 }}>

          {/* Deep glow behind window — creates the Linear "floating screen" depth */}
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
              <div className="hidden lg:flex w-[220px] shrink-0 flex-col border-r border-white/[0.045]" style={{ background: '#0b0b0b' }}>
                {/* Brand */}
                <div className="flex items-center gap-2.5 border-b border-white/[0.04] px-4 py-3.5">
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl text-sm font-bold text-white/80" style={{ background: 'linear-gradient(135deg,rgba(59,130,246,0.5),rgba(37,99,235,0.2))' }}>O</div>
                  <div>
                    <div className="text-[13px] font-semibold text-white/75">OpsMind</div>
                    <div className="text-[10px] text-white/28">智能工作台</div>
                  </div>
                </div>
                {/* Nav */}
                <div className="flex flex-col gap-0.5 p-2">
                  {[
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
                    <span className="flex-1 truncate text-[11px] text-white/70">分析这份数据</span>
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
                    { text: '知识库 近库', dot: 'bg-emerald-400/70' },
                    { text: '数据 mock_scores.csv', dot: 'bg-amber-400/70' },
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
                    <div className="max-w-[70%] rounded-2xl rounded-tr-sm border border-blue-400/14 bg-blue-950/25 px-4 py-2.5 text-sm text-zinc-100">
                      帮我算昨天各渠道的投流 ROI，扣掉退货
                    </div>
                  </div>
                  {/* AI */}
                  <div className="flex flex-col gap-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400 shadow-[0_0_5px_rgba(52,211,153,0.9)]" />
                      <span className="text-[11px] text-zinc-500">Agent 完成 · 3 项工具调用</span>
                      <span className="rounded border border-white/[0.055] px-1.5 py-0.5 text-[10px] text-zinc-600 font-mono">get_data_info</span>
                      <span className="hidden sm:inline rounded border border-white/[0.055] px-1.5 py-0.5 text-[10px] text-zinc-600 font-mono">analyze_data</span>
                    </div>
                    <p className="text-sm leading-relaxed text-zinc-300">
                      <span className="font-semibold text-white/80">TikTok 渠道 ROI 显著优于直通车，</span>但退货率 12.3% 偏高，净利润受压。直通车 ROI 1.8× 低于 2× 盈亏线，建议优化出价策略。
                    </p>
                    {/* Chart card */}
                    <div className="rounded-xl border border-white/[0.055] overflow-hidden" style={{ background: 'rgba(0,0,0,0.3)' }}>
                      <div className="flex items-center gap-2 border-b border-white/[0.04] px-3 py-1.5" style={{ background: 'rgba(255,255,255,0.018)' }}>
                        <button className="rounded border border-white/[0.055] px-2 py-0.5 text-[10px] text-zinc-600 hover:text-zinc-400 transition-colors">↓ 下载</button>
                        <span className="text-[10px] text-zinc-700">投流净利润趋势（7天）</span>
                        <button className="ml-auto rounded border border-white/[0.055] px-2 py-0.5 text-[10px] text-zinc-600 hover:text-zinc-400 transition-colors">⛶ 全屏</button>
                      </div>
                      <div className="p-4">
                        <div className="mb-3 grid grid-cols-3 gap-2">
                          {[
                            { label: 'TikTok ROI', value: '3.2×', color: '#34d399' },
                            { label: '直通车 ROI', value: '1.8×', color: '#60a5fa' },
                            { label: '净利润', value: '¥24,441', color: '#f7cc8f' },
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
                          <span className="flex items-center gap-1.5"><span className="h-1.5 w-1.5 rounded-full bg-blue-300" />TikTok 净利润</span>
                          <span className="flex items-center gap-1.5"><span className="h-1.5 w-1.5 rounded-full bg-emerald-300" />直通车净利润</span>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>

                {/* Input */}
                <div className="border-t border-white/[0.04] px-4 py-3">
                  <div className="rounded-xl border border-white/[0.06] px-4 py-3" style={{ background: 'rgba(255,255,255,0.022)' }}>
                    <div className="text-sm text-zinc-700 mb-2.5">有问题，尽管问</div>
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

      {/* ── Bento Features ── */}
      <section id="features" className="relative z-10 mx-auto mt-24 w-full px-5 pb-20 md:px-8" style={{ maxWidth: 1480 }}>

        <motion.div {...slideUp()} className="mb-14 text-center">
          <h2 className="text-[32px] font-extrabold tracking-[-0.04em] text-white md:text-[42px] [font-family:var(--font-red-hat-display)]">
            每个功能，都是一次提效
          </h2>
          <p className="mt-3 text-sm text-zinc-600">专为不懂技术的业务人员设计——把数据分析的门槛降到零</p>
        </motion.div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-12">

          {/* Card 1 — 自然语言提问 (large) */}
          <motion.div {...slideUp(0)}
            className="group md:col-span-7 flex flex-col gap-5 rounded-2xl border border-white/[0.055] p-6 transition-all duration-500 hover:border-blue-500/[0.2] hover:shadow-[0_0_0_1px_rgba(59,130,246,0.08),0_16px_48px_rgba(0,0,0,0.5)]"
            style={{ background: 'rgba(255,255,255,0.018)', minHeight: 300 }}
          >
            <div>
              <span className="font-mono text-[10px] text-white/[0.18]">01</span>
              <h3 className="mt-2 text-xl font-bold text-white [font-family:var(--font-red-hat-display)]">自然语言提问</h3>
              <p className="mt-1 text-sm text-zinc-500">说人话就行，不需要会写公式或 SQL</p>
            </div>
            <TypewriterBubble />
          </motion.div>

          {/* Card 2 — 智能数据清洗 */}
          <motion.div {...slideUp(0.08)}
            className="group md:col-span-5 flex flex-col gap-5 rounded-2xl border border-white/[0.055] p-6 transition-all duration-500 hover:border-emerald-500/[0.18] hover:shadow-[0_0_0_1px_rgba(52,211,153,0.07),0_16px_48px_rgba(0,0,0,0.5)]"
            style={{ background: 'rgba(255,255,255,0.018)', minHeight: 300 }}
          >
            <div>
              <span className="font-mono text-[10px] text-white/[0.18]">02</span>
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

          {/* Card 3 — 图表推荐 */}
          <motion.div {...slideUp(0.16)}
            className="group md:col-span-4 flex flex-col gap-5 rounded-2xl border border-white/[0.055] p-6 transition-all duration-500 hover:border-violet-500/[0.18] hover:shadow-[0_0_0_1px_rgba(139,92,246,0.07),0_16px_48px_rgba(0,0,0,0.5)]"
            style={{ background: 'rgba(255,255,255,0.018)' }}
          >
            <div>
              <span className="font-mono text-[10px] text-white/[0.18]">03</span>
              <h3 className="mt-2 text-xl font-bold text-white [font-family:var(--font-red-hat-display)]">智能图表推荐</h3>
              <p className="mt-1 text-sm text-zinc-500">AI 自动判断最适合的可视化类型</p>
            </div>
            <div className="grid grid-cols-2 gap-2">
              {CHART_TYPES.map((c, i) => (
                <div key={c.name} className={`flex flex-col items-center gap-2.5 rounded-xl border p-3 cursor-pointer transition-all ${c.active ? 'border-blue-400/25 shadow-[0_0_12px_rgba(96,165,250,0.1)]' : 'border-white/[0.05] hover:border-white/[0.1]'}`}
                  style={{ background: c.active ? 'rgba(96,165,250,0.06)' : 'rgba(255,255,255,0.02)' }}>
                  <div className="h-10 w-full flex items-end justify-center">
                    {i === 0 && (
                      <svg viewBox="0 0 56 28" width="56" height="28" fill="none">
                        <path d="M2,24 C8,20 14,22 20,14 C26,6 32,10 38,6 C44,2 50,4 54,3" stroke="#60a5fa" strokeWidth="1.8" fill="none" strokeLinejoin="round" />
                        <path d="M2,24 C8,20 14,22 20,14 C26,6 32,10 38,6 C44,2 50,4 54,3 V28 H2 Z" fill="rgba(96,165,250,0.12)" />
                      </svg>
                    )}
                    {i === 1 && (
                      <svg viewBox="0 0 56 28" width="56" height="28">
                        {[4,9,6,11,8].map((h, j) => (
                          <rect key={j} x={j*11+2} y={28-h*2.2} width="8" height={h*2.2} rx="1.5" fill={j===1?'rgba(52,211,153,0.8)':'rgba(100,116,139,0.5)'} />
                        ))}
                      </svg>
                    )}
                    {i === 2 && (
                      <svg viewBox="0 0 28 28" width="28" height="28">
                        <circle cx="14" cy="14" r="12" fill="none" stroke="rgba(100,116,139,0.4)" strokeWidth="1" />
                        <path d="M14,2 A12,12 0 0 1 26,14 L14,14 Z" fill="rgba(167,139,250,0.6)" />
                        <path d="M14,14 L26,14 A12,12 0 0 1 7,24 Z" fill="rgba(251,191,36,0.5)" />
                        <path d="M14,14 L7,24 A12,12 0 1 1 14,2 Z" fill="rgba(96,165,250,0.4)" />
                      </svg>
                    )}
                    {i === 3 && (
                      <svg viewBox="0 0 40 28" width="40" height="28">
                        {[[8,22],[16,10],[24,18],[32,8],[10,14],[28,20],[36,14]].map(([x,y],j) => (
                          <circle key={j} cx={x} cy={y} r="2.5" fill={j%2===0?'rgba(96,165,250,0.7)':'rgba(100,116,139,0.4)'} />
                        ))}
                      </svg>
                    )}
                  </div>
                  <span className="text-[11px] text-zinc-400">{c.name}</span>
                  {c.active && <span className="text-[9px] text-blue-400 border border-blue-400/20 rounded-full px-1.5 py-0.5">推荐</span>}
                </div>
              ))}
            </div>
          </motion.div>

          {/* Card 4 — KPI Cards */}
          <motion.div {...slideUp(0.24)}
            className="group md:col-span-4 flex flex-col gap-5 rounded-2xl border border-white/[0.055] p-6 transition-all duration-500 hover:border-amber-500/[0.18] hover:shadow-[0_0_0_1px_rgba(251,191,36,0.07),0_16px_48px_rgba(0,0,0,0.5)]"
            style={{ background: 'rgba(255,255,255,0.018)' }}
          >
            <div>
              <span className="font-mono text-[10px] text-white/[0.18]">04</span>
              <h3 className="mt-2 text-xl font-bold text-white [font-family:var(--font-red-hat-display)]">多维 KPI 卡片</h3>
              <p className="mt-1 text-sm text-zinc-500">关键指标一眼全览，状态一目了然</p>
            </div>
            <div className="grid grid-cols-2 gap-2">
              {[
                { label: 'TikTok ROI', value: '3.2×', color: '#34d399', delta: '+0.4', up: true },
                { label: '直通车 ROI', value: '1.8×', color: '#60a5fa', delta: '-0.1', up: false },
                { label: '净利润',     value: '¥24k',  color: '#f7cc8f', delta: '+12%', up: true },
                { label: '退货率',     value: '8.1%',  color: '#f87171', delta: '-2.1', up: true },
              ].map(m => (
                <div key={m.label} className="rounded-xl border border-white/[0.045] p-3 transition-colors hover:border-white/[0.09]" style={{ background: 'rgba(255,255,255,0.02)' }}>
                  <div className="text-[10px] text-zinc-500">{m.label}</div>
                  <div className="mt-1 text-[18px] font-bold tabular-nums leading-none" style={{ color: m.color }}>{m.value}</div>
                  <div className={`mt-1 text-[10px] ${m.up ? 'text-emerald-400/70' : 'text-red-400/70'}`}>{m.delta}</div>
                </div>
              ))}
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
              <p className="mt-1 text-sm text-zinc-500">全程透明，每一步都可追溯</p>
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

      {/* ── CTA ── */}
      <section className="relative z-10 border-t border-white/[0.045] py-20 text-center">
        <p className="mb-2 text-sm text-zinc-600">准备好了吗？</p>
        <p className="mb-7 text-[15px] font-medium text-zinc-400">你的数据，你的判断——从今天开始不依赖任何人。</p>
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
