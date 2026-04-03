'use client'

import { useEffect, useState, type ReactNode } from 'react'
import { useRouter } from 'next/navigation'
import { BarChart3, Database, GitBranch, Sparkles } from 'lucide-react'
import { motion } from 'framer-motion'
import { isAuthenticated } from '@/lib/auth'

type StepCard = {
  title: string
  subtitle: string
  icon: ReactNode
}

const steps: StepCard[] = [
  {
    title: '1. 意图识别',
    subtitle: 'Chat / RAG',
    icon: <Sparkles className="h-5 w-5 text-white/55" strokeWidth={1.6} />,
  },
  {
    title: '2. 能力编排',
    subtitle: 'Agent',
    icon: <GitBranch className="h-5 w-5 text-white/55" strokeWidth={1.6} />,
  },
  {
    title: '3. 工具调用',
    subtitle: 'SQLite / Python',
    icon: <Database className="h-5 w-5 text-white/55" strokeWidth={1.6} />,
  },
  {
    title: '4. 洞察输出',
    subtitle: '图表 / 报告',
    icon: <BarChart3 className="h-5 w-5 text-white/55" strokeWidth={1.6} />,
  },
]

export default function LandingPage() {
  const router = useRouter()
  const [authed, setAuthed] = useState(false)

  useEffect(() => {
    setAuthed(isAuthenticated())
  }, [])

  const enterProduct = () => {
    router.push(authed ? '/chat' : '/login')
  }

  return (
    <main className="relative min-h-screen overflow-hidden bg-zinc-950 text-white">
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_50%_16%,rgba(37,99,235,0.2),transparent_24%),radial-gradient(circle_at_50%_24%,rgba(16,185,129,0.12),transparent_36%),radial-gradient(circle_at_76%_62%,rgba(37,99,235,0.06),transparent_18%),linear-gradient(to_bottom,rgba(9,9,11,0.08),rgba(9,9,11,0.94)_74%,rgba(9,9,11,1))]" />
      <div className="pointer-events-none absolute inset-x-0 top-0 h-px bg-white/10" />

      <section className="relative mx-auto flex min-h-screen w-full max-w-7xl flex-col justify-center px-6 pb-16 pt-24 md:px-10 md:pt-28 lg:px-12">
        <div className="mx-auto max-w-4xl text-center">
          <div className="inline-flex items-center rounded-full border border-white/10 bg-white/5 px-3 py-1 text-xs font-medium text-zinc-300 backdrop-blur-md">
            ✨ ReAct Agent 驱动的敏捷分析引擎
          </div>

          <h1 className="mt-8 bg-gradient-to-b from-white to-zinc-400 bg-clip-text text-6xl font-extrabold leading-tight tracking-[-0.06em] text-transparent md:text-8xl [font-family:var(--font-red-hat-display)]">
            自然语言驱动的
            <br />
            下一代数据洞察引擎
          </h1>

          <p className="mx-auto mt-6 max-w-3xl text-xl leading-8 text-zinc-400">
            无需懂 SQL，上传表格或连接数据库，只需大白话提问。OpsMind 自主规划分析路径，秒级生成交互式图表。专为敏捷团队与非技术人员打造。
          </p>

          <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
            <button
              type="button"
              onClick={enterProduct}
              className="rounded-lg bg-white px-6 py-3 font-semibold text-black shadow-[inset_0_1px_1px_rgba(255,255,255,0.4),0_12px_30px_rgba(255,255,255,0.08)] transition-transform hover:scale-105"
            >
              开始使用
            </button>

            <a
              href="#hero-flow"
              className="inline-flex items-center gap-2 px-6 py-3 text-zinc-400 transition-colors hover:text-white"
            >
              <span>了解原理</span>
              <span className="text-white/35">-&gt;</span>
            </a>
          </div>
        </div>

        <motion.section
          initial={{ opacity: 0, y: 18 }}
          animate={{ opacity: 1, y: [0, -6, 0] }}
          transition={{
            opacity: { duration: 0.65, ease: 'easeOut' },
            y: { duration: 6, repeat: Infinity, ease: 'easeInOut' },
          }}
          className="relative mx-auto mt-16 w-full max-w-6xl md:mt-24"
        >
          <div className="pointer-events-none absolute inset-x-20 -top-12 h-28 rounded-full bg-emerald-400/10 blur-3xl" />
          <div className="pointer-events-none absolute right-12 top-12 h-40 w-40 rounded-full bg-blue-500/10 blur-3xl" />

          <div className="overflow-hidden rounded-2xl border border-white/10 bg-zinc-900/40 backdrop-blur-xl shadow-[0_0_30px_rgba(37,99,235,0.16)]">
            <div className="flex items-center justify-between border-b border-white/10 px-5 py-4">
              <div className="flex items-center gap-2">
                <span className="h-2.5 w-2.5 rounded-full bg-red-400/70" />
                <span className="h-2.5 w-2.5 rounded-full bg-amber-300/70" />
                <span className="h-2.5 w-2.5 rounded-full bg-emerald-400/70" />
              </div>
              <div className="rounded-full border border-white/10 bg-white/[0.04] px-3 py-1 text-[11px] tracking-[0.22em] text-zinc-500">
                OPSMIND LIVE CANVAS
              </div>
            </div>

            <div className="grid lg:grid-cols-[0.94fr_1.06fr]">
              <div className="border-b border-white/10 p-5 lg:border-b-0 lg:border-r lg:p-7">
                <div className="flex justify-end">
                  <div className="max-w-[30rem] rounded-[24px] border border-blue-400/20 bg-[linear-gradient(135deg,rgba(59,130,246,0.14),rgba(255,255,255,0.04))] px-5 py-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.08)] backdrop-blur-xl">
                    <div className="text-[11px] uppercase tracking-[0.22em] text-blue-100/60">
                      User Query
                    </div>
                    <p className="mt-3 text-base leading-7 text-zinc-100">
                      帮我对比一下上周 A 款和 B 款产品在 TikTok 带来的净利润，并画成折线图。
                    </p>
                  </div>
                </div>

                <div className="mt-4 flex justify-start">
                  <div className="max-w-[31rem] rounded-[24px] border border-white/10 bg-white/[0.04] px-5 py-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)] backdrop-blur-xl">
                    <div className="flex items-center gap-2">
                      <span className="h-2 w-2 rounded-full bg-emerald-300 shadow-[0_0_14px_rgba(52,211,153,0.85)]" />
                      <span className="text-[11px] uppercase tracking-[0.22em] text-zinc-500">
                        Agent Runtime
                      </span>
                    </div>
                    <p className="mt-3 text-sm leading-7 text-zinc-300">
                      正在统一净利润口径、拆分 TikTok 渠道归因链路，并自动选择最适合的双序列趋势图规范。
                    </p>
                  </div>
                </div>

                <div className="mt-4 grid gap-3 sm:grid-cols-3">
                  <div className="rounded-[22px] border border-white/8 bg-white/[0.03] p-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
                    <div className="text-[11px] uppercase tracking-[0.22em] text-zinc-500">Metric</div>
                    <div className="mt-2 text-sm text-zinc-200">净利润口径对齐</div>
                  </div>
                  <div className="rounded-[22px] border border-white/8 bg-white/[0.03] p-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
                    <div className="text-[11px] uppercase tracking-[0.22em] text-zinc-500">Channel</div>
                    <div className="mt-2 text-sm text-zinc-200">TikTok 归因完成</div>
                  </div>
                  <div className="rounded-[22px] border border-white/8 bg-white/[0.03] p-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
                    <div className="text-[11px] uppercase tracking-[0.22em] text-zinc-500">Chart</div>
                    <div className="mt-2 text-sm text-zinc-200">趋势对比已生成</div>
                  </div>
                </div>
              </div>

              <div className="p-5 lg:p-7">
                <div className="rounded-[24px] border border-white/8 bg-[linear-gradient(180deg,rgba(255,255,255,0.05),rgba(255,255,255,0.02))] p-5 shadow-[inset_0_1px_0_rgba(255,255,255,0.05)]">
                  <div className="mb-4 flex items-center justify-between">
                    <span className="rounded-full border border-emerald-300/20 bg-emerald-300/10 px-3 py-1 text-[11px] font-medium text-emerald-100">
                      AI 架构执行中
                    </span>
                    <span className="text-[11px] tracking-[0.22em] text-zinc-500">TREND ENGINE</span>
                  </div>

                  <div className="relative overflow-hidden rounded-[20px] border border-white/6 bg-black/20 px-4 py-5">
                    <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_22%_24%,rgba(37,99,235,0.14),transparent_26%),radial-gradient(circle_at_78%_18%,rgba(52,211,153,0.1),transparent_20%),radial-gradient(circle_at_74%_74%,rgba(37,99,235,0.12),transparent_28%)]" />

                    <svg viewBox="0 0 560 280" className="relative h-[280px] w-full">
                      <defs>
                        <linearGradient id="opsmind-line-primary" x1="0%" y1="0%" x2="100%" y2="0%">
                          <stop offset="0%" stopColor="#93c5fd" />
                          <stop offset="52%" stopColor="#2563eb" />
                          <stop offset="100%" stopColor="#1d4ed8" />
                        </linearGradient>
                        <linearGradient id="opsmind-line-secondary" x1="0%" y1="0%" x2="100%" y2="0%">
                          <stop offset="0%" stopColor="#6ee7b7" />
                          <stop offset="100%" stopColor="#059669" />
                        </linearGradient>
                        <filter id="opsmind-glow-primary">
                          <feGaussianBlur stdDeviation="6" result="blur" />
                          <feMerge>
                            <feMergeNode in="blur" />
                            <feMergeNode in="SourceGraphic" />
                          </feMerge>
                        </filter>
                        <filter id="opsmind-glow-secondary">
                          <feGaussianBlur stdDeviation="5" result="blur" />
                          <feMerge>
                            <feMergeNode in="blur" />
                            <feMergeNode in="SourceGraphic" />
                          </feMerge>
                        </filter>
                      </defs>

                      <g stroke="rgba(255,255,255,0.06)" strokeWidth="1">
                        <line x1="32" y1="40" x2="528" y2="40" />
                        <line x1="32" y1="96" x2="528" y2="96" />
                        <line x1="32" y1="152" x2="528" y2="152" />
                        <line x1="32" y1="208" x2="528" y2="208" />
                        <line x1="32" y1="264" x2="528" y2="264" />
                      </g>

                      <g stroke="rgba(255,255,255,0.04)" strokeWidth="1">
                        <line x1="32" y1="24" x2="32" y2="264" />
                        <line x1="132" y1="24" x2="132" y2="264" />
                        <line x1="232" y1="24" x2="232" y2="264" />
                        <line x1="332" y1="24" x2="332" y2="264" />
                        <line x1="432" y1="24" x2="432" y2="264" />
                        <line x1="528" y1="24" x2="528" y2="264" />
                      </g>

                      <path
                        d="M32 202 C88 182 116 122 170 128 C220 134 246 174 300 168 C352 162 386 88 430 90 C474 92 498 124 528 94"
                        fill="none"
                        stroke="url(#opsmind-line-primary)"
                        strokeLinecap="round"
                        strokeWidth="3"
                        filter="url(#opsmind-glow-primary)"
                      />

                      <path
                        d="M32 218 C82 228 130 192 184 196 C236 200 278 134 332 128 C388 122 430 168 472 156 C498 148 514 134 528 126"
                        fill="none"
                        stroke="url(#opsmind-line-secondary)"
                        strokeLinecap="round"
                        strokeWidth="2.5"
                        opacity="0.92"
                        filter="url(#opsmind-glow-secondary)"
                      />

                      <circle cx="430" cy="90" r="4.5" fill="#60a5fa" filter="url(#opsmind-glow-primary)" />
                      <circle cx="332" cy="128" r="4" fill="#34d399" filter="url(#opsmind-glow-secondary)" />
                    </svg>
                  </div>

                  <div className="mt-4 flex items-center justify-between text-xs text-zinc-500">
                    <div className="flex items-center gap-2">
                      <span className="h-2 w-2 rounded-full bg-blue-300 shadow-[0_0_14px_rgba(96,165,250,0.7)]" />
                      A 款净利润趋势
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="h-2 w-2 rounded-full bg-emerald-300 shadow-[0_0_14px_rgba(52,211,153,0.7)]" />
                      B 款净利润趋势
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </motion.section>

        <section
          id="hero-flow"
          className="mx-auto mt-16 grid w-full max-w-7xl grid-cols-1 gap-4 md:grid-cols-4"
        >
          {steps.map(step => (
            <div
              key={step.title}
              className="group relative overflow-hidden rounded-xl border border-white/5 bg-zinc-900/30 p-6 backdrop-blur-xl transition-colors duration-300 hover:border-white/20"
            >
              <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_top_left,rgba(37,99,235,0.08),transparent_34%),radial-gradient(circle_at_bottom_right,rgba(16,185,129,0.06),transparent_28%)] opacity-0 transition-opacity duration-300 group-hover:opacity-100" />
              <div className="relative">
                <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-white/10 bg-white/[0.04]">
                  {step.icon}
                </div>
                <h2 className="mt-5 text-base font-semibold text-zinc-100">{step.title}</h2>
                <p className="mt-2 text-sm text-zinc-400">{step.subtitle}</p>
              </div>
            </div>
          ))}
        </section>
      </section>
    </main>
  )
}
