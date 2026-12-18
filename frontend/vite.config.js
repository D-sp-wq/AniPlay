// Vite 配置：开发服务器、Vue 和 Tailwind 插件。
// 开发时运行 `npm run dev`，浏览器访问 http://127.0.0.1:5173 。
// 页面里请求的 /api/... 会被转发给后端（默认 http://127.0.0.1:8000），
// 所以开发时要同时运行后端：在 backend/ 目录执行 `uv run python -m app.main`。
// 后端换了端口时，可以这样指定：ANIPLAY_BACKEND_URL=http://127.0.0.1:8765 npm run dev

import tailwindcss from '@tailwindcss/vite'
import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

const backendUrl = process.env.ANIPLAY_BACKEND_URL || 'http://127.0.0.1:8000'

export default defineConfig({
  base: './',
  plugins: [vue(), tailwindcss()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': backendUrl,
    },
  },
})
