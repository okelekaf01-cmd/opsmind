import type { Metadata } from 'next'
import { Inter, Red_Hat_Display } from 'next/font/google'
import { AppProvider }    from '@/lib/context'
import { ErrorBoundary }  from '@/components/ui/ErrorBoundary'
import './globals.css'

const inter = Inter({
  variable: '--font-inter',
  subsets: ['latin'],
})

const redHatDisplay = Red_Hat_Display({
  variable: '--font-red-hat-display',
  subsets: ['latin'],
})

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
      className={`${inter.variable} ${redHatDisplay.variable} h-full`}
      suppressHydrationWarning
    >
      {/* 在 React 水合前应用主题，避免闪烁 */}
      <head>
        <script dangerouslySetInnerHTML={{ __html: `
          try {
            var t = localStorage.getItem('opsmind-theme') || 'dark';
            if (t === 'light') document.documentElement.classList.add('light');
          } catch(e) {}
        `}} />
      </head>
      <body className="h-full antialiased" suppressHydrationWarning>
        <ErrorBoundary>
          <AppProvider>{children}</AppProvider>
        </ErrorBoundary>
      </body>
    </html>
  )
}
