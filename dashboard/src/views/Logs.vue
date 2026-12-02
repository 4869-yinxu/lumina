<template>
  <v-container fluid class="pa-4 pa-md-6">
    <PageHeader
      title="运行日志"
      subtitle="支持实时轮询、级别过滤、关键词搜索与一键清空"
      icon="mdi-console"
      show-refresh
      :loading="loading"
      @refresh="load"
    >
      <template #actions>
        <v-btn
          :color="autoRefresh ? 'success' : 'secondary'"
          :variant="autoRefresh ? 'flat' : 'tonal'"
          :prepend-icon="autoRefresh ? 'mdi-pause' : 'mdi-play'"
          @click="toggleAuto"
        >
          {{ autoRefresh ? '实时刷新中' : '开启实时刷新' }}
        </v-btn>
        <v-btn variant="tonal" prepend-icon="mdi-content-copy" @click="copyAll">复制</v-btn>
        <v-btn color="error" variant="tonal" prepend-icon="mdi-delete-outline" @click="clearLogs">
          清空
        </v-btn>
      </template>
    </PageHeader>

    <v-card rounded="lg" class="pa-3 mb-4">
      <div class="d-flex flex-wrap align-center ga-3">
        <v-text-field
          v-model="keyword"
          placeholder="过滤日志关键词..."
          prepend-inner-icon="mdi-magnify"
          density="compact"
          variant="outlined"
          hide-details
          clearable
          style="min-width: 240px; max-width: 360px"
        />
        <v-chip-group v-model="levelFilter" mandatory color="primary">
          <v-chip value="ALL" size="small" variant="tonal">全部 ({{ rawLogs.length }})</v-chip>
          <v-chip value="INFO" size="small" variant="tonal" color="info">INFO</v-chip>
          <v-chip value="WARNING" size="small" variant="tonal" color="warning">WARNING</v-chip>
          <v-chip value="ERROR" size="small" variant="tonal" color="error">ERROR</v-chip>
        </v-chip-group>
        <v-spacer />
        <v-switch v-model="autoScroll" label="自动滚底" density="compact" hide-details inset />
      </div>
    </v-card>

    <v-card rounded="lg">
      <div ref="logBox" class="log-terminal pa-4 overflow-y-auto">
        <div v-if="!filteredLogs.length" class="text-medium-emphasis">暂无匹配日志</div>
        <div
          v-for="(line, idx) in filteredLogs"
          :key="idx"
          class="log-line"
          :class="lineClass(line)"
        >
          {{ line }}
        </div>
      </div>
    </v-card>

    <ConfirmDialog ref="confirmRef" />
  </v-container>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import api from '../api'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import PageHeader from '../components/PageHeader.vue'
import { useToastStore } from '../stores/toast'

const toast = useToastStore()
const confirmRef = ref(null)
const logBox = ref(null)

const rawLogs = ref([])
const loading = ref(false)
const autoRefresh = ref(true)
const autoScroll = ref(true)
const keyword = ref('')
const levelFilter = ref('ALL')
let timer = null

const filteredLogs = computed(() => {
  const kw = (keyword.value || '').trim().toLowerCase()
  return rawLogs.value.filter((line) => {
    if (levelFilter.value !== 'ALL' && !line.includes(` ${levelFilter.value} `)) {
      return false
    }
    if (kw && !line.toLowerCase().includes(kw)) {
      return false
    }
    return true
  })
})

function lineClass(line) {
  if (line.includes(' ERROR ') || line.includes(' CRITICAL ')) return 'text-error'
  if (line.includes(' WARNING ')) return 'text-warning'
  return ''
}

async function load() {
  loading.value = true
  try {
    const { data } = await api.get('/logs', { silentError: autoRefresh.value })
    rawLogs.value = data.logs || []
    if (autoScroll.value) {
      await nextTick()
      if (logBox.value) logBox.value.scrollTop = logBox.value.scrollHeight
    }
  } finally {
    loading.value = false
  }
}

function startTimer() {
  stopTimer()
  timer = setInterval(load, 2500)
}

function stopTimer() {
  if (timer) {
    clearInterval(timer)
    timer = null
  }
}

function toggleAuto() {
  autoRefresh.value = !autoRefresh.value
  if (autoRefresh.value) startTimer()
  else stopTimer()
}

async function copyAll() {
  try {
    await navigator.clipboard.writeText(filteredLogs.value.join('\n'))
    toast.success('日志已复制')
  } catch {
    toast.error('复制失败')
  }
}

async function clearLogs() {
  const ok = await confirmRef.value.ask({
    title: '清空内存日志',
    message: '确定清空当前缓冲区的运行日志吗？',
    confirmText: '清空',
  })
  if (!ok) return
  await api.delete('/logs')
  rawLogs.value = []
  toast.success('日志已清空')
}

onMounted(() => {
  load()
  if (autoRefresh.value) startTimer()
})

onUnmounted(stopTimer)
</script>

<style scoped>
.log-terminal {
  height: calc(100vh - 280px);
  min-height: 360px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 12.5px;
  line-height: 1.55;
  white-space: pre-wrap;
  word-break: break-all;
}
</style>
