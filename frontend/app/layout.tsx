import type { Metadata } from 'next'
import Script from 'next/script'
import { AppProvider }    from '@/lib/context'
import { ErrorBoundary }  from '@/components/ui/ErrorBoundary'
import './globals.css'

export const metadata: Metadata = {
  title: 'OpsMind',
  description: '智能运营分析助手',
}

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html
      lang="zh-CN"
      className="h-full"
      suppressHydrationWarning
    >
      <body className="h-full antialiased" suppressHydrationWarning>
        {/* 在 React 水合前应用主题，避免闪烁 */}
        <Script id="theme-init" strategy="beforeInteractive" dangerouslySetInnerHTML={{ __html: `
          try {
            var t = localStorage.getItem('opsmind-theme') || 'dark';
            if (t === 'light') document.documentElement.classList.add('light');
          } catch(e) {}
        `}} />
        <ErrorBoundary>
          <AppProvider>{children}</AppProvider>
        </ErrorBoundary>
      </body>
    </html>
  )
}
