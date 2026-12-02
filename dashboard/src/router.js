import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from './stores/auth'
import { useAppStore } from './stores/app'

const routes = [
  {
    path: '/login',
    name: 'login',
    component: () => import('./views/Login.vue'),
    meta: { layout: 'blank', public: true },
  },
  { path: '/', name: 'overview', component: () => import('./views/Overview.vue') },
  { path: '/chat', name: 'chat', component: () => import('./views/Chat.vue') },
  { path: '/providers', name: 'providers', component: () => import('./views/Providers.vue') },
  { path: '/personas', name: 'personas', component: () => import('./views/Persona.vue') },
  { path: '/tools', name: 'tools', component: () => import('./views/Tools.vue') },
  { path: '/extensions', name: 'extensions', component: () => import('./views/Extensions.vue') },
  { path: '/kb', name: 'kb', component: () => import('./views/KnowledgeBase.vue') },
  { path: '/groups', name: 'groups', component: () => import('./views/Groups.vue') },
  { path: '/conversations', name: 'conversations', component: () => import('./views/Conversations.vue') },
  { path: '/reminders', name: 'reminders', component: () => import('./views/Reminders.vue') },
  { path: '/permissions', name: 'permissions', component: () => import('./views/Permissions.vue') },
  { path: '/logs', name: 'logs', component: () => import('./views/Logs.vue') },
  { path: '/settings', name: 'settings', component: () => import('./views/Settings.vue') },
]

const router = createRouter({ history: createWebHistory(), routes })

router.beforeEach((to) => {
  const auth = useAuthStore()
  const app = useAppStore()
  app.routeLoading = true

  if (!to.meta?.public && !auth.isAuthenticated) {
    return '/login'
  }
  if (to.path === '/login' && auth.isAuthenticated) {
    return '/'
  }
})

router.afterEach(() => {
  const app = useAppStore()
  app.routeLoading = false
})

export default router
