/**
 * 竞价异动 Page Pack 入口 (TSP Page Pack SDK v1)。
 *
 * - default 导出清单; id 与后端扩展、extension.yaml 一致 (custom.auction_surge)
 * - mount(el, ctx): 保存宿主能力桥 → 注入本页样式 → 自挂 React Query → 渲染页面
 * - 样式由本项目自己编译 (tailwind.config.ts), 限定在 .tsp-as 容器内
 */
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import css from './styles.css?inline'
import { EXTENSION_ID } from './client'
import { setBridge, type TspBridge } from './host/bridge'
import { AuctionSurgePage } from './Page'

const SCOPE_CLASS = 'tsp-as' // 与 tailwind.config.ts 的 important 选择器一致
const STYLE_ID = 'tsp-auction-surge-style'

function ensureStyle(): void {
  if (document.getElementById(STYLE_ID)) return
  const style = document.createElement('style')
  style.id = STYLE_ID
  style.textContent = css
  document.head.appendChild(style)
}

const extension = {
  id: EXTENSION_ID,
  apiVersion: 1 as const,
  routes: [
    {
      id: 'auction-surge',
      path: '/auction-surge',
      mount(el: HTMLElement, ctx: TspBridge) {
        setBridge(ctx)
        ensureStyle()
        el.classList.add(SCOPE_CLASS)
        const queryClient = new QueryClient({
          defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
        })
        const root = createRoot(el)
        root.render(
          <QueryClientProvider client={queryClient}>
            <AuctionSurgePage />
          </QueryClientProvider>,
        )
        return () => {
          root.unmount()
          queryClient.clear()
          el.classList.remove(SCOPE_CLASS)
        }
      },
    },
  ],
  navigation: [
    // 图标须在宿主白名单内 (docs/page-sdk.md)
    { id: 'auction-surge', routeId: 'auction-surge', label: '竞价异动', icon: 'Zap' },
  ],
}

export default extension
