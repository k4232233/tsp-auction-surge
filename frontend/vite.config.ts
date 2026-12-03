/// <reference types="vitest" />
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Page Pack 产物: 单文件自包含 ES 模块 (React / React Query / 样式全部打入)。
// 宿主按整个文件加载, 不做代码分割。产物 dist/extension.mjs 由 scripts/build_package.py 打进扩展包。
export default defineConfig(({ command }) => ({
  plugins: [react()],
  // lib 模式不会替换依赖里的 process.env.NODE_ENV, 浏览器没有 process 全局。
  // 只在构建时替换: 测试要用开发版 React (act 等测试工具只在开发版可用)。
  define: command === 'build'
    ? { 'process.env.NODE_ENV': JSON.stringify('production') }
    : {},
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    cssCodeSplit: false,
    lib: {
      entry: 'src/extension.tsx',
      formats: ['es'],
    },
    rollupOptions: {
      output: {
        entryFileNames: 'extension.mjs',
        inlineDynamicImports: true,
      },
    },
  },
  test: {
    environment: 'jsdom',
    // 让 styles.css?inline 在测试里也走 PostCSS/Tailwind, 校验样式确实限定在 .tsp-as 内
    css: true,
  },
}))
