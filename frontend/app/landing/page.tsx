'use client'

import { useEffect, useState } from 'react'
import { useRouter } from 'next/navigation'
import { motion } from 'framer-motion'
import { isAuthenticated } from '@/lib/auth'
import LandingEChart, { AXIS_STYLE } from '@/components/landing/LandingEChart'

// ── Chart data ─────────────────────────────────────────────────

const HERO_CHART_OPTION = {
  grid: { top: 12, right: 16, bottom: 28, left: 8, containLabel: true },
  tooltip: {
    trigger: 'axis',
    backgroundColor: 'rgba(18,18,22,0.96)',
    borderColor: 'rgba(255,255,255,0.08)',
    textStyle: { color: '#e4e4e7', fontSize: 12 },
    formatter: (params: unknown[]) =>
      params.map((p: unknown) => {
        const item = p as { marker: string; seriesName: string; value: number }
        return `${item.marker}${item.seriesName}：<b>¥${item.value.toLocaleString()}</b>`
      }).join('<br/>'),
  },
  xAxis: {
    type: 'category',
    data: ['周一', '周二', '周三', '周四', '周五', '周六', '周日'],
    ...AXIS_STYLE,
  },
  yAxis: {
    type: 'value',
    ...AXIS_STYLE,
    axisLabel: { ...AXIS_STYLE.axisLabel, formatter: (v: number) => `¥${(v / 1000).toFixed(0)}k` },
  },
  series: [
    {
      name: 'TikTok 净利润',
      type: 'line', smooth: true,
      data: [3200, 4100, 3800, 5500, 6800, 7200, 8400],
      lineStyle: { color: '#60a5fa', width: 2.5 },
      itemStyle: { color: '#60a5fa' },
      showSymbol: false,
      areaStyle: {
        color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1,
          colorStops: [{ offset: 0, color: 'rgba(96,165,250,0.22)' }, { offset: 1, color: 'rgba(96,165,250,0)' }] },
      },
    },
    {
      name: '直通车净利润',
      type: 'line', smooth: true,
      data: [2100, 2400, 2200, 2800, 3100, 2900, 3600],
      lineStyle: { color: '#34d399', width: 2 },
      itemStyle: { color: '#34d399' },
      showSymbol: false,
      areaStyle: {
        color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1,
          colorStops: [{ offset: 0, color: 'rgba(52,211,153,0.14)' }, { offset: 1, color: 'rgba(52,211,153,0)' }] },
      },
    },
  ],
}

const SECTION_CHARTS = [
  // 电商 — ROI 柱状图
  {
    grid: { top: 12, right: 16, bottom: 28, left: 8, containLabel: true },
    tooltip: { trigger: 'axis', backgroundColor: 'rgba(18,18,22,0.96)', borderColor: 'rgba(255,255,255,0.08)', textStyle: { color: '#e4e4e7', fontSize: 12 } },
    xAxis: { type: 'category', data: ['直通车', 'TikTok', '聚划算', '搜索词', 'DSP'], ...AXIS_STYLE },
    yAxis: { type: 'value', ...AXIS_STYLE, axisLabel: { ...AXIS_STYLE.axisLabel, formatter: '{value}×' } },
    series: [{
      name: '投流 ROI', type: 'bar',
      data: [
        { value: 1.8, itemStyle: { color: 'rgba(96,165,250,0.85)',   borderRadius: [6,6,0,0] } },
        { value: 3.2, itemStyle: { color: 'rgba(52,211,153,0.9)',    borderRadius: [6,6,0,0] } },
        { value: 2.1, itemStyle: { color: 'rgba(167,139,250,0.8)',   borderRadius: [6,6,0,0] } },
        { value: 2.7, itemStyle: { color: 'rgba(251,191,36,0.8)',    borderRadius: [6,6,0,0] } },
        { value: 1.4, itemStyle: { color: 'rgba(248,113,113,0.75)',  borderRadius: [6,6,0,0] } },
      ],
      markLine: {
        silent: true,
        lineStyle: { color: 'rgba(255,255,255,0.2)', type: 'dashed' },
        data: [{ yAxis: 2, label: { formatter: '盈亏线 2×', color: 'rgba(255,255,255,0.35)', fontSize: 11 } }],
      },
    }],
  },
  // 新媒体 — 互动率横向柱
  {
    grid: { top: 8, right: 32, bottom: 8, left: 8, containLabel: true },
    tooltip: {
      trigger: 'axis',
      backgroundColor: 'rgba(18,18,22,0.96)', borderColor: 'rgba(255,255,255,0.08)', textStyle: { color: '#e4e4e7', fontSize: 12 },
      formatter: (params: unknown[]) => {
        const p = params[0] as { name: string; value: number; marker: string }
        return `${p.marker}${p.name}：<b>${p.value}%</b>`
      },
    },
    xAxis: { type: 'value', ...AXIS_STYLE, axisLabel: { ...AXIS_STYLE.axisLabel, formatter: '{value}%' } },
    yAxis: { type: 'category', data: ['B站', '微博', '公众号', '抖音', '小红书'], ...AXIS_STYLE },
    series: [{
      type: 'bar',
      data: [
        { value: 2.1,  itemStyle: { color: 'rgba(96,165,250,0.8)',   borderRadius: [0,6,6,0] } },
        { value: 1.8,  itemStyle: { color: 'rgba(167,139,250,0.8)',  borderRadius: [0,6,6,0] } },
        { value: 12.3, itemStyle: { color: 'rgba(251,191,36,0.85)',  borderRadius: [0,6,6,0] } },
        { value: 6.4,  itemStyle: { color: 'rgba(52,211,153,0.85)',  borderRadius: [0,6,6,0] } },
        { value: 4.7,  itemStyle: { color: 'rgba(248,113,113,0.85)', borderRadius: [0,6,6,0] } },
      ],
      label: { show: true, position: 'right', formatter: '{c}%', color: 'rgba(255,255,255,0.45)', fontSize: 11 },
    }],
  },
  // HR — 雷达图
  {
    tooltip: { backgroundColor: 'rgba(18,18,22,0.96)', borderColor: 'rgba(255,255,255,0.08)', textStyle: { color: '#e4e4e7', fontSize: 12 } },
    radar: {
      indicator: [
        { name: '出勤率', max: 100 }, { name: '业绩达标', max: 100 },
        { name: '培训完成', max: 100 }, { name: '客户满意', max: 100 }, { name: '团队协作', max: 100 },
      ],
      radius: '68%',
      axisName: { color: 'rgba(255,255,255,0.42)', fontSize: 11 },
      splitLine: { lineStyle: { color: 'rgba(255,255,255,0.07)' } },
      splitArea: { show: false },
      axisLine: { lineStyle: { color: 'rgba(255,255,255,0.1)' } },
    },
    series: [{
      type: 'radar',
      data: [
        { name: '本月', value: [93,81,76,88,92], lineStyle: { color: '#60a5fa', width: 2 }, itemStyle: { color: '#60a5fa' }, areaStyle: { color: 'rgba(96,165,250,0.15)' } },
        { name: '上月', value: [88,74,82,79,85], lineStyle: { color: '#f7cc8f', width: 1.5, type: 'dashed' }, itemStyle: { color: '#f7cc8f' }, areaStyle: { color: 'rgba(247,204,143,0.07)' } },
      ],
    }],
  },
]

// ── Static content ─────────────────────────────────────────────

const MOCK_SESSIONS = ['投流ROI昨日分析', '上周销售趋势', '员工绩效报告']

const KPI_CARDS = [
  { label: 'TikTok ROI', value: '3.2×', color: '#34d399' },
  { label: '直通车 ROI', value: '1.8×', color: '#60a5fa' },
  { label: '净利润',     value: '¥24,441', color: '#f7cc8f' },
]

const SECTIONS = [
  {
    id: 'ecom', num: '01',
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
    id: 'media', num: '02',
    headline: '告别丑陋默认图表，PPT 秒杀全场',
    body: '小红书互动数据、公众号阅读趋势太乱？一键生成带暗黑特效的交互式图表，直接截图贴进周报，老板以为你雇了专业数据分析师。',
    query: '把上周各平台互动率画成对比图',
    metrics: [
      { label: '小红书互动率', value: '4.7%', color: '#f43f5e' },
      { label: '公众号打开率', value: '12.3%', color: '#a78bfa' },
      { label: '同比增长', value: '+28%', color: '#34d399' },
    ],
  },
  {
    id: 'hr', num: '03',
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

// ── Page ──────────────────────────────────────────────────────

export default function LandingPage() {
  const router = useRouter()
  const [authed, setAuthed] = useState(false)
  useEffect(() => { setAuthed(isAuthenticated()) }, [])
  const enterProduct = () => router.push(authed ? '/' : '/login')

  return (
    <main className="relative min-h-screen overflow-x-hidden text-white" style={{ background: '#0a0a0a' }}>

      {/* Grain texture */}
      <div
        className="pointer-events-none fixed inset-0 z-[1] opacity-[0.022]"
        style={{
          backgroundImage: `url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='300' height='300'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='4' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='300' height='300' filter='url(%23n)'/%3E%3C/svg%3E")`,
          backgroundSize: '300px',
        }}
      />

      {/* Top radial glow */}
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_70%_28%_at_50%_0%,rgba(37,99,235,0.11),transparent)]" />

      {/* ── Nav ── */}
      <nav className="relative z-10 mx-auto flex max-w-7xl items-center justify-between px-6 py-5 md:px-10">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-amber-400/30 to-amber-600/15 text-amber-300 text-sm">✦</div>
          <span className="text-base font-bold tracking-tight [font-family:var(--font-red-hat-display)]">OpsMind</span>
        </div>
        <button
          onClick={enterProduct}
          className="rounded-full border border-white/10 bg-white/5 px-4 py-2 text-sm font-semibold text-zinc-300 backdrop-blur-md transition hover:bg-white/10 hover:text-white"
        >
          进入工作台 →
        </button>
      </nav>

      {/* ── Hero ── */}
      <section className="relative z-10 mx-auto max-w-3xl px-6 pt-8 pb-10 text-center md:pt-12">
        <motion.div
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.55, ease: [0.16, 1, 0.3, 1] }}
        >
          <span className="inline-block rounded-full border border-white/10 bg-white/5 px-3.5 py-1 text-xs font-semibold tracking-wide text-zinc-400">
            为每一个不懂 SQL 的决策者而生
          </span>

          <h1 className="mt-5 text-5xl font-extrabold leading-[1.07] tracking-[-0.06em] text-white md:text-[72px] [font-family:var(--font-red-hat-display)]">
            你描述问题
            <br />
            <span className="bg-gradient-to-r from-blue-300 via-blue-400 to-emerald-300 bg-clip-text text-transparent">
              数据自己说话
            </span>
          </h1>

          <p className="mx-auto mt-5 max-w-xl text-lg leading-relaxed text-zinc-400">
            丢进流水账，3 秒出利润图。<br className="hidden md:block" />
            无需 SQL，无需公式，无需等财务——大白话提问，立刻出图出结论。
          </p>

          <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
            <button
              onClick={enterProduct}
              className="rounded-xl bg-white px-7 py-3.5 text-sm font-bold text-black shadow-[0_0_32px_rgba(255,255,255,0.12)] transition hover:scale-[1.03]"
            >
              免费开始使用
            </button>
            <a href="#usecases" className="px-5 py-3.5 text-sm text-zinc-500 transition hover:text-white">
              查看使用场景 ↓
            </a>
          </div>
        </motion.div>
      </section>

      {/* ── Product Demo Window ── */}
      <section className="relative z-10 mx-auto max-w-5xl px-4 md:px-8">
        {/* Glow underneath the window */}
        <div className="pointer-events-none absolute inset-x-[10%] bottom-0 h-48 rounded-full bg-blue-600/[0.11] blur-[88px]" />

        <motion.div
          initial={{ opacity: 0, y: 28 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.7, delay: 0.18, ease: [0.16, 1, 0.3, 1] }}
          className="relative overflow-hidden rounded-2xl border border-white/[0.08]"
          style={{ background: '#111' }}
        >
          {/* Title bar */}
          <div className="flex items-center gap-1.5 border-b border-white/[0.06] px-4 py-2.5" style={{ background: '#1a1a1a' }}>
            <span className="h-3 w-3 rounded-full" style={{ background: '#ff5f56' }} />
            <span className="h-3 w-3 rounded-full" style={{ background: '#febc2e' }} />
            <span className="h-3 w-3 rounded-full" style={{ background: '#28c840' }} />
            <span className="mx-auto text-[11px] font-medium tracking-[0.32em] text-white/[0.18]">OPSMIND</span>
          </div>

          {/* App layout */}
          <div className="flex" style={{ minHeight: 420 }}>

            {/* Sidebar */}
            <div className="hidden md:flex w-[192px] shrink-0 flex-col gap-0.5 border-r border-white/[0.05] p-3" style={{ background: '#0d0d0d' }}>
              <div className="flex items-center gap-2 px-2 py-2 mb-2">
                <div className="flex h-5 w-5 shrink-0 items-center justify-center rounded-md text-amber-300 text-[10px]" style={{ background: 'rgba(251,191,36,0.14)' }}>✦</div>
                <span className="text-xs font-bold text-white/70">OpsMind</span>
              </div>
              {MOCK_SESSIONS.map((s, i) => (
                <div
                  key={s}
                  className={`rounded-lg px-2.5 py-1.5 text-[11px] cursor-pointer truncate transition-colors ${
                    i === 0
                      ? 'bg-white/[0.07] text-white/85'
                      : 'text-white/30 hover:bg-white/[0.04] hover:text-white/60'
                  }`}
                >
                  {s}
                </div>
              ))}
            </div>

            {/* Chat area */}
            <div className="flex flex-1 flex-col gap-4 overflow-hidden p-5">

              {/* User bubble */}
              <div className="flex justify-end">
                <div className="max-w-[82%] rounded-2xl rounded-tr-sm border border-blue-400/16 bg-blue-950/28 px-4 py-2.5 text-sm text-zinc-100">
                  帮我算昨天各渠道的投流 ROI，扣掉退货
                </div>
              </div>

              {/* AI response */}
              <div className="flex flex-col gap-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400 shadow-[0_0_6px_rgba(52,211,153,0.8)]" />
                  <span className="text-[11px] text-zinc-500">Agent 完成 · 3 项工具调用</span>
                  <span className="rounded border border-white/[0.06] px-1.5 py-0.5 text-[10px] text-zinc-600">get_data_info</span>
                  <span className="hidden sm:inline rounded border border-white/[0.06] px-1.5 py-0.5 text-[10px] text-zinc-600">analyze_data</span>
                </div>

                <p className="text-sm leading-relaxed text-zinc-300">
                  分析完成，以下是昨天各渠道真实 ROI（已扣除退货成本）：
                </p>

                {/* Result card */}
                <div className="rounded-xl border border-white/[0.06] p-4" style={{ background: 'rgba(0,0,0,0.28)' }}>
                  <div className="mb-4 grid grid-cols-3 gap-2">
                    {KPI_CARDS.map(m => (
                      <div key={m.label} className="rounded-xl border border-white/[0.05] p-3 text-center" style={{ background: 'rgba(255,255,255,0.025)' }}>
                        <div className="text-[10px] leading-tight text-zinc-500">{m.label}</div>
                        <div className="mt-1 text-xl font-bold tabular-nums" style={{ color: m.color }}>{m.value}</div>
                      </div>
                    ))}
                  </div>
                  <div className="overflow-hidden rounded-xl border border-white/[0.05] px-2 pt-2 pb-1" style={{ background: 'rgba(0,0,0,0.2)' }}>
                    <LandingEChart option={HERO_CHART_OPTION} height={160} active={true} />
                  </div>
                  <div className="mt-2 flex items-center gap-4 text-[10px] text-zinc-500">
                    <span className="flex items-center gap-1.5">
                      <span className="h-1.5 w-1.5 rounded-full bg-blue-300" />TikTok 净利润
                    </span>
                    <span className="flex items-center gap-1.5">
                      <span className="h-1.5 w-1.5 rounded-full bg-emerald-300" />直通车净利润
                    </span>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </motion.div>
      </section>

      {/* ── Feature Sections ── */}
      <section id="usecases" className="relative z-10 mx-auto mt-28 max-w-5xl px-6 pb-24 md:px-10">
        <div className="mb-16 text-center">
          <h2 className="text-3xl font-extrabold tracking-tight text-white md:text-4xl [font-family:var(--font-red-hat-display)]">
            说你行业的语言
          </h2>
          <p className="mt-3 text-sm text-zinc-600">不同角色，专属场景——每一张图都有你认识的数字</p>
        </div>

        <div className="flex flex-col divide-y divide-white/[0.04]">
          {SECTIONS.map((sec, i) => (
            <motion.div
              key={sec.id}
              initial={{ opacity: 0, y: 20 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true, margin: '-60px' }}
              transition={{ duration: 0.5, ease: [0.16, 1, 0.3, 1] }}
              className="grid gap-10 py-16 md:grid-cols-2 md:items-center"
            >
              {/* Text — odd rows swap order on desktop */}
              <div className={`flex flex-col gap-5 ${i % 2 === 1 ? 'md:order-2' : ''}`}>
                <p className="font-mono text-xs text-white/[0.18]">{sec.num}</p>
                <h3 className="text-2xl font-extrabold tracking-tight text-white md:text-[28px] [font-family:var(--font-red-hat-display)]">
                  {sec.headline}
                </h3>
                <p className="text-sm leading-[1.85] text-zinc-500">{sec.body}</p>
                <div className="flex items-start gap-3 rounded-xl border border-blue-400/12 bg-blue-950/10 px-4 py-3">
                  <span className="mt-0.5 shrink-0 text-[11px] font-semibold text-zinc-600">你说</span>
                  <span className="text-sm text-zinc-300">"{sec.query}"</span>
                </div>
                <div className="flex gap-2.5">
                  {sec.metrics.map(m => (
                    <div key={m.label} className="flex-1 rounded-xl border border-white/[0.06] px-3 py-2.5 text-center" style={{ background: 'rgba(255,255,255,0.025)' }}>
                      <div className="text-[10px] leading-tight text-zinc-600 whitespace-nowrap">{m.label}</div>
                      <div className="mt-1 text-lg font-bold tabular-nums" style={{ color: m.color }}>{m.value}</div>
                    </div>
                  ))}
                </div>
              </div>

              {/* Chart — odd rows swap order on desktop */}
              <div className={`overflow-hidden rounded-2xl border border-white/[0.06] p-5 ${i % 2 === 1 ? 'md:order-1' : ''}`} style={{ background: 'rgba(0,0,0,0.3)' }}>
                <LandingEChart option={SECTION_CHARTS[i]} height={240} active={true} />
              </div>
            </motion.div>
          ))}
        </div>
      </section>

      {/* ── CTA ── */}
      <section className="relative z-10 border-t border-white/[0.05] py-20 text-center">
        <p className="mb-2 text-sm text-zinc-600">准备好了吗？</p>
        <p className="mb-7 text-base font-medium text-zinc-400">你的数据，你的判断——从今天开始不依赖任何人。</p>
        <button
          onClick={enterProduct}
          className="rounded-xl bg-white px-8 py-4 font-bold text-black shadow-[0_0_40px_rgba(255,255,255,0.08)] transition hover:scale-[1.03]"
        >
          免费开始使用 →
        </button>
      </section>

    </main>
  )
}
