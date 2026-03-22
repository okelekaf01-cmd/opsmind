'use client'

import { motion } from 'framer-motion'

function SkeletonLine({ width = '100%' }: { width?: string | number }) {
  return (
    <motion.div
      animate={{ opacity: [0.2, 0.45, 0.2] }}
      transition={{ duration: 1.6, repeat: Infinity, ease: 'easeInOut' }}
      style={{
        height:       '12px',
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
        width:         align === 'right' ? '40%' : '65%',
        display:       'flex',
        flexDirection: 'column',
        gap:           '8px',
      }}>
        <SkeletonLine />
        <SkeletonLine width="75%" />
        {align === 'left' && <SkeletonLine width="50%" />}
      </div>
    </div>
  )
}

export function MessageSkeleton() {
  return (
    <div style={{
      flex:      1,
      overflowY: 'hidden',
      padding:   '32px 24px 12px',
    }}>
      <div style={{
        maxWidth:      'var(--chat-width)',
        margin:        '0 auto',
        display:       'flex',
        flexDirection: 'column',
        gap:           '24px',
      }}>
        <SkeletonBubble align="right" />
        <SkeletonBubble align="left" />
        <SkeletonBubble align="right" />
        <SkeletonBubble align="left" />
      </div>
    </div>
  )
}
