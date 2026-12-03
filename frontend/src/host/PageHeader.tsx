import type { ReactNode } from 'react'

// 与 TSP components/PageHeader.tsx 同样式的副本 (页面包不能 import 宿主组件)
export function PageHeader({ title, subtitle, right }: {
  title: string
  subtitle?: ReactNode
  right?: ReactNode
}) {
  return (
    <header className="flex items-center justify-between gap-4 border-b border-border px-5 pb-2 pt-3">
      <div className="flex min-w-0 flex-col justify-center gap-0.5">
        <h1 className="shrink-0 whitespace-nowrap bg-gradient-to-b from-foreground via-foreground to-accent/80 bg-clip-text text-xl font-semibold tracking-normal text-transparent">
          {title}
        </h1>
        {subtitle && (
          <span className="truncate whitespace-nowrap text-[10px] leading-tight text-muted">{subtitle}</span>
        )}
      </div>
      {right}
    </header>
  )
}
