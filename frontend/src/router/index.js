// 页面路由：使用 Hash 模式（如 /#/downloads），刷新任意页面都不会 404
import { createRouter, createWebHashHistory } from 'vue-router'

import AnimeDetailView from '../views/AnimeDetailView.vue'
import DownloadsView from '../views/DownloadsView.vue'
import HomeView from '../views/HomeView.vue'
import NotFoundView from '../views/NotFoundView.vue'
import SearchView from '../views/SearchView.vue'
import SettingsView from '../views/SettingsView.vue'
import SubscriptionsView from '../views/SubscriptionsView.vue'

const routes = [
  { path: '/', name: 'home', component: HomeView, meta: { title: '新番日历' } },
  { path: '/search', name: 'search', component: SearchView, meta: { title: '番剧搜索' } },
  { path: '/anime/:id', name: 'anime-detail', component: AnimeDetailView, meta: { title: '番剧详情' } },
  { path: '/subscriptions', name: 'subscriptions', component: SubscriptionsView, meta: { title: '追番管理' } },
  { path: '/downloads', name: 'downloads', component: DownloadsView, meta: { title: '下载管理' } },
  { path: '/settings', name: 'settings', component: SettingsView, meta: { title: '设置' } },
  { path: '/:pathMatch(.*)*', name: 'not-found', component: NotFoundView, meta: { title: '页面不存在' } },
]

const router = createRouter({
  history: createWebHashHistory(),
  routes,
})

router.afterEach((to) => {
  document.title = to.meta.title ? `${to.meta.title} - AniPlay` : 'AniPlay'
})

export default router
