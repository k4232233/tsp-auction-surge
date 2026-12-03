import type { Config } from 'tailwindcss'

// 与 TSP 宿主 frontend/tailwind.config.ts 的设计 token 一致: 颜色全部读宿主 CSS 变量,
// 跟随宿主亮/暗主题。只生成本页面用到的工具类, 并限定在 .tsp-as 容器内, 不影响宿主。
export const SCOPE_CLASS = 'tsp-as'

export default {
  content: ['./src/**/*.{ts,tsx}'],
  important: `.${SCOPE_CLASS}`,
  corePlugins: {
    // 宿主已有全局 reset; 再注入一份会改写宿主其他页面
    preflight: false,
  },
  theme: {
    extend: {
      colors: {
        base: 'hsl(var(--base) / <alpha-value>)',
        surface: 'hsl(var(--surface) / <alpha-value>)',
        elevated: 'hsl(var(--elevated) / <alpha-value>)',
        border: 'hsl(var(--border) / <alpha-value>)',
        foreground: 'hsl(var(--fg-primary) / <alpha-value>)',
        secondary: 'hsl(var(--fg-secondary) / <alpha-value>)',
        muted: 'hsl(var(--fg-muted) / <alpha-value>)',
        accent: 'hsl(var(--accent) / <alpha-value>)',
        bull: 'hsl(var(--bull) / <alpha-value>)',
        bear: 'hsl(var(--bear) / <alpha-value>)',
        warning: 'hsl(var(--warning) / <alpha-value>)',
        danger: 'hsl(var(--danger) / <alpha-value>)',
      },
      borderRadius: {
        card: '8px',
        btn: '6px',
        input: '4px',
        dialog: '12px',
      },
    },
  },
} satisfies Config
