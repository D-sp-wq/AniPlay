// 前端入口：初始化主题、路由与根组件
import { createApp } from 'vue'

import App from './App.vue'
import router from './router'
import './style.css'
import { initTheme } from './utils/theme'

initTheme()

createApp(App).use(router).mount('#app')
