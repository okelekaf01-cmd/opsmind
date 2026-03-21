'use client'

import { motion } from 'framer-motion'

function SkeletonLine({ width = '100%' }: { width?: string | number }) {
  return (
    <motion.div
      animate={{ opacity: [0.35, 0.65, 0.35] }}
      transition={{ duration: 1.4, repeat: Infinity, ease: 'easeInOut' }}
      style={{
        height:       '13px',
        borderRadius: '6px',
        background:   'var(--surface-high)',
        width,
      }}
    />
  )
}

function SkeletonBubble({ align = 'left' }: { align?: 'left' | 'right' }) {
  return (
    <div style={{
      display:        'flex',
      justifyContent: align === 'right' ? 'flex-end' : 'flex-start',
      padding:        '4px 0',
    }}>
      <div style={{
        width:         align === 'right' ? '42%' : '68%',
        display:       'flex',
        flexDirection: 'column',
        gap:           '8px',
      }}>
        <SkeletonLine />
        <SkeletonLine width="80%" />
        {align === 'left' && <SkeletonLine width="55%" />}
      </div>
    </div>
  )
}

export function MessageSkeleton() {
  return (
    <div style={{
      flex:          1,
      display:       'flex',
      flexDirection: 'column',
      gap:           '20px',
      padding:       '20px 24px',
      overflowY:     'hidden',
    }}>
      <SkeletonBubble align="right" />
      <SkeletonBubble align="left" />
      <SkeletonBubble align="right" />
      <SkeletonBubble align="left" />
    </div>
  )
}
