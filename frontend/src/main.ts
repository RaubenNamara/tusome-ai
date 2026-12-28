import { createApp } from 'vue'
import { installNoPaste } from './lib/noPaste'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import { auth, loadMe } from './lib/api'
import { initTheme } from './lib/theme'
import 'katex/dist/katex.min.css'
import './styles.css'
import './glass.css'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', component: () => import('./pages/Login.vue'), meta: { public: true } },
    { path: '/sso', component: () => import('./pages/Sso.vue'), meta: { public: true } },
    { path: '/', component: () => import('./pages/Chat.vue') },
    { path: '/c/:id', component: () => import('./pages/Chat.vue') },
    // Notes was removed from Tusome AI: old links go to the chat.
    { path: '/notes', redirect: '/' },
    { path: '/notes/:id', redirect: '/' },
    { path: '/tutor', component: () => import('./pages/Tutor.vue') },
    { path: '/create', component: () => import('./pages/Create.vue') },
    { path: '/files', component: () => import('./pages/MyFiles.vue') },
    { path: '/review', component: () => import('./pages/Review.vue'), meta: { roles: ['admin', 'hod'] } },
    { path: '/account', component: () => import('./pages/Account.vue') },
    { path: '/admin', component: () => import('./pages/Dashboard.vue'), meta: { roles: ['admin'], dashboard: true } },
    { path: '/admin/users', component: () => import('./pages/Users.vue'), meta: { roles: ['admin'] } },
    { path: '/:rest(.*)*', redirect: '/' },
  ],
})

router.beforeEach(async (to) => {
  if (to.meta.public) return true
  if (!auth.user && !(await loadMe())) return { path: '/login', query: { next: to.fullPath } }
  const roles = to.meta.roles as string[] | undefined
  if (roles && !roles.includes(auth.user!.role)) return '/'
  if (to.meta.dashboard && !auth.user!.can_dashboard) return '/'
  return true
})

initTheme()
installNoPaste()
createApp(App).use(router).mount('#app')
