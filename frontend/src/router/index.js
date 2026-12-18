// 页面路由：网址和页面组件的对应关系。新增页面时在 routes 里加一行。
//
// 使用「#」形式的网址（例如 /#/settings）：刷新任何页面都不会 404，
// 以后由 FastAPI 托管前端时（计划 1.7）后端不需要额外配置。
import { createRouter, createWebHashHistory } from 'vue-router'

import AnimeDetailView from '../views/AnimeDetailView.vue'
import HomeView from '../views/HomeView.vue'
import NotFoundView from '../views/NotFoundView.vue'
import SearchView from '../views/SearchView.vue'
import SettingsView from '../views/SettingsView.vue'

const routes = [
  { path: '/', name: 'home', component: HomeView, meta: { title: '新番日历' } },
  { path: '/search', name: 'search', component: SearchView, meta: { title: '番剧搜索' } },
  { path: '/anime/:id', name: 'anime-detail', component: AnimeDetailView, meta: { title: '番剧详情' } },
  { path: '/settings', name: 'settings', component: SettingsView, meta: { title: '设置' } },
  { path: '/:pathMatch(.*)*', name: 'not-found', component: NotFoundView, meta: { title: '页面不存在' } },
]

const router = createRouter({
  history: createWebHashHistory(),
  routes,
})

// 切换页面时更新浏览器标签页上的标题
router.afterEach((to) => {
  document.title = to.meta.title ? `${to.meta.title} - AniPlay` : 'AniPlay'
})

export default router
