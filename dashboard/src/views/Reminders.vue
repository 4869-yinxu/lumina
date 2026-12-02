<template>
  <v-container fluid class="pa-4 pa-md-6">
    <PageHeader
      title="定时任务与提醒"
      subtitle="管理一次性提醒、Cron 周期任务与插件后台任务，支持暂停/恢复、立即执行与执行历史"
      icon="mdi-clock-outline"
      show-refresh
      :loading="loading"
      @refresh="load"
    >
      <template #actions>
        <v-btn color="primary" prepend-icon="mdi-plus" @click="dialog = true">新建任务</v-btn>
      </template>
    </PageHeader>

    <v-tabs v-model="tab" color="primary" class="mb-4">
      <v-tab value="jobs" prepend-icon="mdi-calendar-clock">调度任务 ({{ reminders.length }})</v-tab>
      <v-tab value="history" prepend-icon="mdi-history">执行历史 ({{ history.length }})</v-tab>
    </v-tabs>

    <v-tabs-window v-model="tab">
      <v-tabs-window-item value="jobs">
        <v-card rounded="lg">
          <v-list density="comfortable">
            <v-list-item v-for="r in reminders" :key="r.id">
              <template #title>
                <div class="d-flex align-center flex-wrap ga-2">
                  <span class="font-weight-medium">{{ r.content || r.args?.[2] || r.id }}</span>
                  <v-chip size="x-small" :color="kindColor(r)" variant="tonal">
                    {{ kindLabel(r) }}
                  </v-chip>
                  <v-chip
                    size="x-small"
                    :color="r.paused ? 'warning' : 'success'"
                    variant="tonal"
                  >
                    {{ r.paused ? '已暂停' : '运行中' }}
                  </v-chip>
                </div>
              </template>
              <template #subtitle>
                <span>ID: <code>{{ r.id }}</code></span>
                <span v-if="r.trigger" class="ml-3">规则: <code>{{ r.trigger }}</code></span>
                <span class="ml-3">下次执行: {{ r.next_run || (r.paused ? '已暂停' : '待调度') }}</span>
                <span v-if="r.group_id" class="ml-3">群: {{ r.group_id }}</span>
                <span v-if="r.user_id" class="ml-3">用户: {{ r.user_id }}</span>
              </template>
              <template #append>
                <v-btn
                  icon="mdi-play-circle-outline"
                  variant="text"
                  size="small"
                  color="primary"
                  title="立即执行一次"
                  :loading="busyId === `run:${r.id}`"
                  @click="runNow(r)"
                />
                <v-btn
                  v-if="!r.paused"
                  icon="mdi-pause-circle-outline"
                  variant="text"
                  size="small"
                  color="warning"
                  title="暂停任务"
                  @click="pause(r)"
                />
                <v-btn
                  v-else
                  icon="mdi-play-outline"
                  variant="text"
                  size="small"
                  color="success"
                  title="恢复任务"
                  @click="resume(r)"
                />
                <v-btn
                  icon="mdi-pencil-outline"
                  variant="text"
                  size="small"
                  title="编辑任务"
                  @click="openEdit(r)"
                />
                <v-btn
                  icon="mdi-close-circle-outline"
                  variant="text"
                  size="small"
                  color="error"
                  title="取消任务"
                  @click="cancel(r)"
                />
              </template>
            </v-list-item>
            <v-list-item v-if="!reminders.length" title="（暂无定时任务）" />
          </v-list>
        </v-card>
      </v-tabs-window-item>

      <v-tabs-window-item value="history">
        <v-card rounded="lg">
          <v-list density="compact">
            <v-list-item v-for="(h, idx) in history" :key="idx">
              <template #title>
                <div class="d-flex align-center flex-wrap ga-2">
                  <v-chip
                    size="x-small"
                    :color="h.status === 'ok' ? 'success' : 'error'"
                    variant="flat"
                  >
                    {{ h.status === 'ok' ? '成功' : '失败' }}
                  </v-chip>
                  <v-chip size="x-small" variant="tonal">
                    {{ h.kind === 'cron' ? 'Cron' : '一次性' }}
                  </v-chip>
                  <span class="font-weight-medium">{{ h.content }}</span>
                  <span class="text-caption text-medium-emphasis">{{ h.latency_ms }}ms</span>
                </div>
              </template>
              <template #subtitle>
                <span>{{ formatTs(h.ts) }}</span>
                <span v-if="h.group_id" class="ml-2">· 群 {{ h.group_id }}</span>
                <span v-if="h.user_id" class="ml-2">· 用户 {{ h.user_id }}</span>
                <span v-if="h.error" class="ml-2 text-error">· 错误: {{ h.error }}</span>
                <span v-else-if="h.reply" class="ml-2">· 回复: {{ h.reply }}</span>
              </template>
            </v-list-item>
            <v-list-item v-if="!history.length" title="（暂无执行历史）" />
          </v-list>
        </v-card>
      </v-tabs-window-item>
    </v-tabs-window>

    <!-- Create Dialog -->
    <v-dialog v-model="dialog" max-width="540">
      <v-card class="pa-4" rounded="lg">
        <v-card-title>新建定时任务</v-card-title>
        <v-card-text>
          <v-btn-toggle v-model="form.kind" mandatory color="primary" class="mb-4" density="compact">
            <v-btn value="once">一次性提醒</v-btn>
            <v-btn value="cron">Cron 周期任务</v-btn>
          </v-btn-toggle>

          <template v-if="form.kind === 'once'">
            <v-btn-toggle v-model="form.onceMode" mandatory color="secondary" density="compact" class="mb-3 ml-2">
              <v-btn value="delay">按延迟秒数</v-btn>
              <v-btn value="datetime">按指定时间</v-btn>
            </v-btn-toggle>
            <v-text-field
              v-if="form.onceMode === 'delay'"
              v-model.number="form.delay_seconds"
              type="number"
              label="延迟秒数（如 60 表示 1 分钟后）"
              density="comfortable"
              variant="outlined"
              class="mb-2"
            />
            <v-text-field
              v-else
              v-model="form.run_at"
              type="datetime-local"
              label="触发时间"
              density="comfortable"
              variant="outlined"
              class="mb-2"
            />
          </template>

          <v-text-field
            v-else
            v-model="form.cron"
            label="Cron 表达式（分 时 日 月 周，如 0 8 * * *）"
            density="comfortable"
            variant="outlined"
            class="mb-2"
          />

          <v-row>
            <v-col cols="6">
              <v-text-field
                v-model="form.group_id"
                label="目标群号（可选）"
                density="comfortable"
                variant="outlined"
              />
            </v-col>
            <v-col cols="6">
              <v-text-field
                v-model="form.user_id"
                label="目标 QQ 号"
                density="comfortable"
                variant="outlined"
              />
            </v-col>
          </v-row>

          <v-textarea
            v-model="form.message"
            :label="form.kind === 'once' ? '提醒内容' : '周期任务指令'"
            rows="3"
            variant="outlined"
          />
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn variant="text" @click="dialog = false">取消</v-btn>
          <v-btn
            color="primary"
            variant="flat"
            :loading="saving"
            :disabled="!form.message.trim()"
            @click="create"
          >
            创建
          </v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>

    <!-- Edit Dialog -->
    <v-dialog v-model="editDialog" max-width="500">
      <v-card class="pa-4" rounded="lg">
        <v-card-title>编辑定时任务</v-card-title>
        <v-card-text>
          <v-text-field
            v-if="editForm.isCron"
            v-model="editForm.cron"
            label="新的 Cron 表达式（留空则不改时间）"
            density="comfortable"
            variant="outlined"
            class="mb-2"
          />
          <template v-else>
            <v-text-field
              v-model="editForm.delay_seconds"
              type="number"
              label="新的延迟秒数（留空则不改时间）"
              density="comfortable"
              variant="outlined"
              class="mb-2"
            />
            <v-text-field
              v-model="editForm.run_at"
              type="datetime-local"
              label="或指定触发时间（优先于延迟秒数）"
              density="comfortable"
              variant="outlined"
              class="mb-2"
            />
          </template>
          <v-textarea
            v-model="editForm.content"
            label="提醒内容 / 任务指令"
            rows="3"
            variant="outlined"
          />
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn variant="text" @click="editDialog = false">取消</v-btn>
          <v-btn color="primary" variant="flat" :loading="saving" @click="saveEdit">保存</v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>

    <ConfirmDialog ref="confirmRef" />
  </v-container>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import api from '../api'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import PageHeader from '../components/PageHeader.vue'
import { useAppStore } from '../stores/app'
import { useToastStore } from '../stores/toast'

const toast = useToastStore()
const app = useAppStore()
const confirmRef = ref(null)

const tab = ref('jobs')
const reminders = ref([])
const history = ref([])
const loading = ref(false)
const saving = ref(false)
const busyId = ref('')
const dialog = ref(false)
const editDialog = ref(false)
const editForm = ref({ id: '', isCron: false, delay_seconds: '', run_at: '', cron: '', content: '' })
const form = ref({
  kind: 'once',
  onceMode: 'delay',
  delay_seconds: 60,
  run_at: '',
  cron: '0 8 * * *',
  group_id: '',
  user_id: '',
  message: '',
})

function kindColor(r) {
  if (r.kind === 'cron' || r.id.startsWith('cron-')) return 'primary'
  if (r.kind === 'plugin') return 'secondary'
  return 'info'
}

function kindLabel(r) {
  if (r.kind === 'cron' || r.id.startsWith('cron-')) return 'Cron 周期'
  if (r.kind === 'plugin') return '插件任务'
  return '一次性提醒'
}

function formatTs(ts) {
  if (!ts) return ''
  return new Date(ts * 1000).toLocaleString()
}

async function load() {
  loading.value = true
  try {
    const [jobsRes, histRes] = await Promise.all([
      api.get('/reminders'),
      api.get('/reminders/history'),
    ])
    reminders.value = jobsRes.data.reminders || []
    history.value = histRes.data.history || []
  } finally {
    loading.value = false
  }
}

async function create() {
  saving.value = true
  try {
    const payload = {
      kind: form.value.kind,
      group_id: form.value.group_id ? Number(form.value.group_id) : null,
      user_id: form.value.user_id ? Number(form.value.user_id) : 0,
      message: form.value.message.trim(),
      task: form.value.message.trim(),
      delay_seconds: Number(form.value.delay_seconds || 60),
      cron: form.value.cron.trim(),
    }
    if (form.value.kind === 'once' && form.value.onceMode === 'datetime' && form.value.run_at) {
      payload.run_at = form.value.run_at.replace('T', ' ')
    }
    const { data } = await api.post('/reminders', payload)
    if (data.error) {
      toast.error(data.error)
      return
    }
    toast.success('定时任务已创建')
    dialog.value = false
    form.value.message = ''
    await load()
    await app.fetchStatus()
  } finally {
    saving.value = false
  }
}

async function pause(r) {
  await api.post(`/reminders/${encodeURIComponent(r.id)}/pause`)
  toast.info('任务已暂停')
  await load()
}

async function resume(r) {
  await api.post(`/reminders/${encodeURIComponent(r.id)}/resume`)
  toast.success('任务已恢复')
  await load()
}

async function runNow(r) {
  busyId.value = `run:${r.id}`
  try {
    const { data } = await api.post(`/reminders/${encodeURIComponent(r.id)}/run`)
    if (data.error) {
      toast.error(data.error)
    } else {
      toast.success('已触发执行一次')
    }
    await load()
  } finally {
    busyId.value = ''
  }
}

async function cancel(r) {
  const ok = await confirmRef.value.ask({
    title: '取消定时任务',
    message: `确定取消任务「${r.content || r.args?.[2] || r.id}」吗？`,
    confirmText: '取消任务',
  })
  if (!ok) return
  await api.post('/reminders/' + encodeURIComponent(r.id) + '/cancel')
  toast.success('任务已取消')
  await load()
  await app.fetchStatus()
}

function openEdit(r) {
  editForm.value = {
    id: r.id,
    isCron: r.kind === 'cron' || String(r.id || '').startsWith('cron-'),
    delay_seconds: '',
    run_at: '',
    cron: '',
    content: r.content || r.args?.[2] || '',
  }
  editDialog.value = true
}

async function saveEdit() {
  saving.value = true
  try {
    const payload = { content: editForm.value.content }
    if (editForm.value.isCron && editForm.value.cron.trim()) {
      payload.cron = editForm.value.cron.trim()
    } else if (!editForm.value.isCron) {
      if (editForm.value.run_at) {
        payload.run_at = editForm.value.run_at.replace('T', ' ')
      } else if (String(editForm.value.delay_seconds).trim()) {
        payload.delay_seconds = Number(editForm.value.delay_seconds)
      }
    }
    const { data } = await api.put(`/reminders/${encodeURIComponent(editForm.value.id)}`, payload)
    if (data.error) {
      toast.error(data.error)
      return
    }
    toast.success('任务已更新')
    editDialog.value = false
    await load()
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>
