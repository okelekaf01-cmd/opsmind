import type { Metadata } from 'next'
import type { ReactNode } from 'react'

export const metadata: Metadata = {
  title: 'OpsMind · 有依据的 AI 数据分析工作台',
  description: '确认指标口径，保存收入看板，沿证据调查数据变化，把有效的分析方法留给下一次。OpsMind 让数据、定义与结果在同一个项目里持续积累。',
  openGraph: {
    title: 'OpsMind · 把数据变化变成有依据的判断',
    description: '从指标口径、看板到证据调查与方法重跑，让每一次分析都有积累。',
    locale: 'zh_CN',
    type: 'website',
  },
}

export default function LandingLayout({ children }: { children: ReactNode }) {
  return children
}
