/**
 * 宿主能力桥 (Page Pack SDK v1 的 ctx)。
 *
 * 页面包与宿主不共享模块实例, 只经 mount(el, ctx) 拿到的 ctx 调用宿主能力:
 * - ctx.api.extensionRequest(extId, path, init): 同源、自带登录态的扩展接口请求
 * - ctx.ui.openStockPreview(options): 打开宿主个股详情 (旧宿主可能没有)
 */
export interface StockPreviewItem {
  symbol: string
  name?: string | null
}

export interface RequestInit {
  method?: string
  body?: string
  quiet?: boolean
  timeoutMs?: number | null
  responseType?: 'json' | 'blob'
}

export interface TspBridge {
  api?: {
    extensionRequest?: <T = unknown>(extensionId: string, path: string, init?: RequestInit) => Promise<T>
  }
  ui?: {
    openStockPreview?: (options: StockPreviewItem & { navList?: readonly StockPreviewItem[] }) => boolean
    closeStockPreview?: () => void
  }
}

let bridge: TspBridge | undefined

export function setBridge(next: TspBridge | undefined): void {
  bridge = next
}

function current(): TspBridge | undefined {
  return bridge ?? (typeof window === 'undefined'
    ? undefined
    : (window as unknown as { __TSP_EXT__?: TspBridge }).__TSP_EXT__)
}

export function extensionRequest<T>(extensionId: string, path: string, init?: RequestInit): Promise<T> {
  const request = current()?.api?.extensionRequest
  if (typeof request !== 'function') {
    return Promise.reject(new Error('当前 TSP 版本未提供扩展接口调用 (ctx.api.extensionRequest)，请升级 TSP'))
  }
  return request<T>(extensionId, path, init)
}

/** 返回 false: 参数无效或宿主未提供个股详情能力 */
export function openStockPreview(options: StockPreviewItem & { navList?: readonly StockPreviewItem[] }): boolean {
  const open = current()?.ui?.openStockPreview
  return typeof open === 'function' ? open(options) : false
}
