'use client'

import { useEffect, useState } from 'react'

/** sm < 768 | md 768–1023 | lg 1024–1279 | xl ≥1280 */
export type Breakpoint = 'sm' | 'md' | 'lg' | 'xl'

function classify(w: number): Breakpoint {
  if (w < 768)  return 'sm'
  if (w < 1024) return 'md'
  if (w < 1280) return 'lg'
  return 'xl'
}

/** Returns null during SSR / before first paint. */
export function useBreakpoint(): Breakpoint | null {
  const [bp, setBp] = useState<Breakpoint | null>(null)

  useEffect(() => {
    const update = () => setBp(classify(window.innerWidth))
    update()
    window.addEventListener('resize', update)
    return () => window.removeEventListener('resize', update)
  }, [])

  return bp
}
