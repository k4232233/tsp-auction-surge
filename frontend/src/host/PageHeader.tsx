import type { ReactNode } from 'react'

/** 久留美 Noir Pro 顶部命令栏 */
export function PageHeader({
  title,
  tag,
  subtitle,
  icon,
  status,
  right,
}: {
  title: string
  tag?: string
  subtitle?: ReactNode
  icon?: ReactNode
  status?: ReactNode
  right?: ReactNode
}) {
  return (
    <header className="k-topbar k-anim-1 flex flex-wrap items-center justify-between gap-4 px-4 py-2.5">
      <div className="flex min-w-0 items-center gap-3">
        {icon && (
          <div className="k-emblem flex h-10 w-10 shrink-0 items-center justify-center rounded-full">
            {icon}
          </div>
        )}
        <div className="flex min-w-0 flex-col gap-0.5">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="shrink-0 whitespace-nowrap text-[16px] font-bold tracking-[-0.01em] text-[#f7f3ff]">
              {title}
            </h1>
            {tag && (
              <span className="k-badge inline-flex items-center px-[7px] py-[1.5px] text-[10px] font-bold">
                {tag}
              </span>
            )}
            {status && (
              <>
                <span className="mx-0.5 h-3 w-px bg-[#e0ceff]/15" aria-hidden="true" />
                {status}
              </>
            )}
          </div>
          {subtitle && (
            <p className="truncate text-[11px] leading-snug text-[#7b6e97]">{subtitle}</p>
          )}
        </div>
      </div>

      {right && (
        <div className="ml-auto flex flex-wrap items-center justify-end gap-2">
          {right}
        </div>
      )}
    </header>
  )
}
