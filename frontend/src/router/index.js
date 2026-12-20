// 页面路由：使用 Hash 模式（如 /#/downloads），刷新任意页面都不会 404
import { createRouter, createWebHashHistory } from 'vue-router'

import ActivityView from '../views/ActivityView.vue'
import AnimeDetailView from '../views/AnimeDetailView.vue'
import DownloadsView from '../views/DownloadsView.vue'
import HomeView from '../views/HomeView.vue'
import LibraryView from '../views/LibraryView.vue'
import NotFoundView from '../views/NotFoundView.vue'
import SearchView from '../views/SearchView.vue'
import SettingsView from '../views/SettingsView.vue'
import SubscriptionsView from '../views/SubscriptionsView.vue'

const routes = [
  { path: '/', name: 'home', component: HomeView, meta: { title: '新番日历' } },
  { path: '/library', name: 'library', component: LibraryView, meta: { title: '我的库' } },
  { path: '/search', name: 'search', component: SearchView, meta: { title: '番剧搜索' } },
  { path: '/anime/:id', name: 'anime-detail', component: AnimeDetailView, meta: { title: '番剧详情' } },
  { path: '/subscriptions', name: 'subscriptions', component: SubscriptionsView, meta: { title: '追番管理' } },
  { path: '/downloads', name: 'downloads', component: DownloadsView, meta: { title: '下载管理' } },
  { path: '/activity', name: 'activity', component: ActivityView, meta: { title: '活动' } },
  { path: '/settings', name: 'settings', component: SettingsView, meta: { title: '设置' } },
  { path: '/:pathMatch(.*)*', name: 'not-found', component: NotFoundView, meta: { title: '页面不存在' } },
]

const router = createRouter({
  history: createWebHashHistory(),
  routes,
  // 点“返回”时回到离开时的位置；打开新页面时从顶部开始
  scrollBehavior(to, from, savedPosition) {
    if (savedPosition) return savedPosition
    if (to.path === from.path) return false // 同一页面只是换了查询参数，不跳动
    return { top: 0 }
  },
})

router.afterEach((to) => {
  document.title = to.meta.title ? `${to.meta.title} - AniPlay` : 'AniPlay'
})

export default router
