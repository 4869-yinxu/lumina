<template>
  <v-container fluid class="pa-4 pa-md-6">
    <PageHeader
      title="系统概览"
      subtitle="运行状态、工具安全分布与消息统计"
      icon="mdi-view-dashboard-outline"
      show-refresh
      :loading="loading"
      @refresh="load"
    />

    <v-row>
      <v-col v-for="card in kpiCards" :key="card.label" cols="6" sm="4" lg="2">
        <v-card rounded="lg" class="h-100">
          <v-card-text>
            <div class="d-flex align-center justify-space-between mb-2">
              <span class="text-caption text-medium-emphasis">{{ card.label }}</span>
              <v-icon :color="card.color" size="20">{{ card.icon }}</v-icon>
            </div>
            <div class="text-h6 font-weight-bold text-truncate" :title="String(card.value)">
              {{ card.value }}
            </div>
          </v-card-text>
        </v-card>
      </v-col>
    </v-row>

    <v-row class="mt-2">
      <v-col cols="12" lg="8">
        <v-card rounded="lg" class="h-100">
          <v-card-title class="d-flex align-center justify-space-between">
            <span>消息与动态趋势</span>
            <v-chip v-if="status?.stats_today" size="small" color="primary" variant="tonal">
              今日消息 {{ status.stats_today.messages || 0 }} · 动态 {{ status.stats_today.posts || 0 }}
            </v-chip>
          </v-card-title>
          <v-card-text>
            <StatsChart :history="status?.stats_history || {}" />
          </v-card-text>
        </v-card>
      </v-col>

      <v-col cols="12" lg="4">
        <v-card rounded="lg" class="h-100">
          <v-card-title>资源与模块</v-card-title>
          <v-list density="compact">
            <v-list-item
              v-for="item in moduleItems"
              :key="item.label"
              :to="item.to"
              :prepend-icon="item.icon"
              :title="item.label"
            >
              <template #append>
                <v-chip size="small" variant="tonal" color="primary">{{ item.count }}</v-chip>
              </template>
            </v-list-item>
          </v-list>
        </v-card>
      </v-col>
    </v-row>

    <v-row class="mt-2">
      <v-col cols="12" md="7">
        <v-card rounded="lg">
          <v-card-title>常驻能力（默认可用）</v-card-title>
          <v-card-text class="d-flex flex-wrap ga-1">
            <v-chip
              v-for="(tool, idx) in alwaysOn"
              :key="idx"
              size="small"
              variant="tonal"
              color="primary"
            >
              {{ tool }}
            </v-chip>
            <span v-if="!alwaysOn.length" class="text-medium-emphasis">加载中...</span>
          </v-card-text>
        </v-card>
      </v-col>

      <v-col cols="12" md="5">
        <v-card rounded="lg" class="h-100">
          <v-card-title class="d-flex align-center justify-space-between">
            <span>已放开的风险动作</span>
            <v-btn size="small" variant="text" to="/tools">去管理</v-btn>
          </v-card-title>
          <v-card-text class="d-flex flex-wrap ga-1">
            <v-chip
              v-for="name in allowRisky"
              :key="name"
              size="small"
              color="warning"
              variant="tonal"
            >
              {{ name }}
            </v-chip>
            <span v-if="!allowRisky.length" class="text-body-2 text-medium-emphasis">
              暂无已放开的风险动作
            </span>
          </v-card-text>
        </v-card>
      </v-col>
    </v-row>
  </v-container>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import PageHeader from '../components/PageHeader.vue'
import StatsChart from '../components/StatsChart.vue'
import { useAppStore } from '../stores/app'
import { formatUptime } from '../utils/format'

const app = useAppStore()
const loading = ref(false)
const status = computed(() => app.status)

const alwaysOn = computed(() => status.value?.always_on_zh || [])
const allowRisky = computed(() => status.value?.allow_risky || [])

const kpiCards = computed(() => {
  const s = status.value || {}
  return [
    { label: 'Bot QQ', value: s.bot_id || '未连接', icon: 'mdi-robot-outline', color: 'primary' },
    { label: '默认供应商', value: s.provider || '-', icon: 'mdi-server-network', color: 'info' },
    { label: '主模型', value: s.model || '-', icon: 'mdi-brain', color: 'secondary' },
    { label: '运行时长', value: formatUptime(s.uptime_seconds), icon: 'mdi-timer-outline', color: 'success' },
    { label: '安全工具', value: s.tools_by_risk?.safe ?? 0, icon: 'mdi-shield-check-outline', color: 'success' },
    { label: '风险工具', value: s.tools_by_risk?.risky ?? 0, icon: 'mdi-alert-outline', color: 'warning' },
  ]
})

const moduleItems = computed(() => {
  const c = status.value?.counts || {}
  return [
    { label: '模型供应商', count: c.providers ?? 0, icon: 'mdi-server', to: '/providers' },
    { label: '人设数量', count: c.personas ?? 0, icon: 'mdi-account-heart', to: '/personas' },
    { label: '已加载插件', count: c.plugins ?? 0, icon: 'mdi-puzzle', to: '/extensions' },
    { label: '自定义技能', count: c.skills ?? 0, icon: 'mdi-lightning-bolt', to: '/extensions' },
    { label: '已连 MCP', count: c.mcp_connected ?? 0, icon: 'mdi-connection', to: '/extensions' },
    { label: '定时任务', count: c.reminders ?? 0, icon: 'mdi-clock-outline', to: '/reminders' },
  ]
})

async function load() {
  loading.value = true
  try {
    await app.fetchStatus()
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>
