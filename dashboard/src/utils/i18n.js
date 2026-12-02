import { computed } from 'vue'
import { useAppStore } from '../stores/app'

const messages = {
  zh: {
    appTitle: 'Lumina 管理台',
    appSubtitle: '智能体控制台',
    navGroupCore: '控制台',
    navGroupAi: 'AI 能力',
    navGroupExt: '扩展与知识',
    navGroupOps: '会话与运维',
    navOverview: '概览',
    navChat: '聊天测试',
    navProviders: '模型供应商',
    navPersonas: '人设管理',
    navTools: '工具安全',
    navExtensions: '扩展与插件',
    navKb: '知识库',
    navGroups: '群聊策略',
    navConversations: '对话记录',
    navReminders: '定时任务',
    navPermissions: '权限管理',
    navLogs: '运行日志',
    navSettings: '系统配置',
    logout: '退出登录',
    refresh: '刷新',
    cancel: '取消',
    confirm: '确认',
    save: '保存',
    delete: '删除',
    online: '在线',
  },
  en: {
    appTitle: 'Lumina Console',
    appSubtitle: 'Agent Dashboard',
    navGroupCore: 'Console',
    navGroupAi: 'AI Core',
    navGroupExt: 'Extensions & KB',
    navGroupOps: 'Sessions & Ops',
    navOverview: 'Overview',
    navChat: 'Web Chat',
    navProviders: 'Providers',
    navPersonas: 'Personas',
    navTools: 'Tools & Risk',
    navExtensions: 'Extensions',
    navKb: 'Knowledge Base',
    navGroups: 'Group Policies',
    navConversations: 'Conversations',
    navReminders: 'Reminders',
    navPermissions: 'Permissions',
    navLogs: 'Logs',
    navSettings: 'Settings',
    logout: 'Logout',
    refresh: 'Refresh',
    cancel: 'Cancel',
    confirm: 'Confirm',
    save: 'Save',
    delete: 'Delete',
    online: 'Online',
  },
}

export function useI18n() {
  const app = useAppStore()
  const dict = computed(() => messages[app.locale] || messages.zh)
  function t(key) {
    return dict.value[key] || messages.zh[key] || key
  }
  return { t, locale: computed(() => app.locale) }
}
