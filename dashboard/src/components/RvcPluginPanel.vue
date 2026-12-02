<template>
  <v-card rounded="lg">
    <v-toolbar density="comfortable" color="surface">
      <v-icon color="primary" class="ml-4 mr-2">mdi-microphone-variant</v-icon>
      <v-toolbar-title class="font-weight-bold">RVC / SVC AI 音色翻唱控制台</v-toolbar-title>
      <v-chip
        size="small"
        :color="health.rvc?.online ? 'success' : 'warning'"
        variant="tonal"
        class="mr-2"
      >
        RVC {{ health.rvc?.online ? `在线 (${health.rvc.latency_ms}ms)` : '未连接' }}
      </v-chip>
      <v-chip
        size="small"
        :color="health.svc?.online ? 'success' : 'warning'"
        variant="tonal"
        class="mr-2"
      >
        SVC {{ health.svc?.online ? `在线 (${health.svc.latency_ms}ms)` : '未连接' }}
      </v-chip>
      <v-btn icon="mdi-refresh" :loading="loading" @click="loadAll" />
      <v-btn icon="mdi-close" @click="$emit('close')" />
    </v-toolbar>

    <v-divider />

    <v-card-text class="pa-4">
      <v-tabs v-model="tab" color="primary" class="mb-4">
        <v-tab value="studio" prepend-icon="mdi-music-note-plus">翻唱工作台</v-tab>
        <v-tab value="config" prepend-icon="mdi-tune">后端与模型配置</v-tab>
      </v-tabs>

      <v-tabs-window v-model="tab">
        <!-- 翻唱工作台 -->
        <v-tabs-window-item value="studio">
          <v-row>
            <v-col cols="12" lg="5">
              <v-card variant="outlined" rounded="lg" class="pa-4">
                <div class="d-flex align-center justify-space-between mb-3">
                  <span class="text-subtitle-1 font-weight-bold">1. 选择模式与歌曲</span>
                  <v-btn-toggle v-model="coverForm.api_type" mandatory color="primary" density="compact">
                    <v-btn value="rvc">RVC</v-btn>
                    <v-btn value="svc">SVC</v-btn>
                  </v-btn-toggle>
                </div>

                <div class="d-flex ga-2 mb-3">
                  <v-text-field
                    v-model="searchKeyword"
                    label="搜索网易云歌曲（如：孤勇者）"
                    density="comfortable"
                    variant="outlined"
                    hide-details
                    clearable
                    @keyup.enter="searchSongs"
                  />
                  <v-btn
                    color="primary"
                    height="48"
                    prepend-icon="mdi-magnify"
                    :loading="searching"
                    @click="searchSongs"
                  >
                    搜歌
                  </v-btn>
                </div>

                <v-list
                  v-if="songs.length"
                  density="compact"
                  class="border rounded-lg mb-3 overflow-y-auto"
                  style="max-height: 190px"
                >
                  <v-list-item
                    v-for="s in songs"
                    :key="s.id"
                    :active="String(coverForm.song_id) === String(s.id)"
                    color="primary"
                    @click="selectSong(s)"
                  >
                    <template #title>{{ s.name }}</template>
                    <template #subtitle>
                      {{ s.artists }} · ID: {{ s.id }} · {{ formatDuration(s.duration) }}
                    </template>
                  </v-list-item>
                </v-list>

                <v-row dense class="mb-2">
                  <v-col cols="5">
                    <v-text-field
                      v-model="coverForm.song_id"
                      label="歌曲 ID"
                      density="compact"
                      variant="outlined"
                      hide-details
                    />
                  </v-col>
                  <v-col cols="7">
                    <v-text-field
                      v-model="coverForm.song_name"
                      label="歌曲名称"
                      density="compact"
                      variant="outlined"
                      hide-details
                    />
                  </v-col>
                </v-row>

                <v-divider class="my-3" />

                <div class="d-flex align-center justify-space-between mb-2">
                  <span class="text-subtitle-1 font-weight-bold">2. 音色模型与调音</span>
                  <v-btn
                    size="small"
                    variant="tonal"
                    prepend-icon="mdi-refresh"
                    :loading="refreshingModels"
                    @click="refreshModels(coverForm.api_type)"
                  >
                    从后端刷新模型
                  </v-btn>
                </div>

                <v-combobox
                  v-model="coverForm.model_name"
                  :items="activeModelOptions"
                  item-title="title"
                  item-value="value"
                  :return-object="false"
                  label="选择或输入音色模型文件名"
                  density="comfortable"
                  variant="outlined"
                  class="mb-2"
                />

                <div class="text-caption text-medium-emphasis mb-1">
                  升降调：{{ coverForm.key_shift > 0 ? `+${coverForm.key_shift}` : coverForm.key_shift }} 半音
                </div>
                <v-slider
                  v-model="coverForm.key_shift"
                  :min="-12"
                  :max="12"
                  :step="1"
                  thumb-label
                  color="primary"
                  density="compact"
                  hide-details
                  class="mb-2"
                />

                <v-row dense class="mb-3">
                  <v-col cols="6">
                    <v-text-field
                      v-model.number="coverForm.vocal_vol"
                      type="number"
                      label="人声音量偏移 (dB)"
                      density="compact"
                      variant="outlined"
                      hide-details
                    />
                  </v-col>
                  <v-col cols="6">
                    <v-text-field
                      v-model.number="coverForm.inst_vol"
                      type="number"
                      label="伴奏音量偏移 (dB)"
                      density="compact"
                      variant="outlined"
                      hide-details
                    />
                  </v-col>
                </v-row>

                <v-btn
                  color="primary"
                  size="large"
                  block
                  prepend-icon="mdi-waveform"
                  :loading="submitting"
                  :disabled="!String(coverForm.song_id || '').trim() || !String(coverForm.model_name || '').trim()"
                  @click="startCover"
                >
                  开始 AI 翻唱
                </v-btn>
              </v-card>
            </v-col>

            <v-col cols="12" lg="7">
              <v-card variant="outlined" rounded="lg" class="h-100">
                <v-card-title class="d-flex align-center justify-space-between">
                  <span>翻唱任务与试听队列</span>
                  <v-chip size="x-small" variant="tonal">{{ tasks.length }} 条记录</v-chip>
                </v-card-title>
                <v-divider />

                <v-list density="comfortable" style="max-height: 460px" class="overflow-y-auto">
                  <v-list-item v-for="t in tasks" :key="t.id" class="py-3">
                    <template #title>
                      <div class="d-flex align-center flex-wrap ga-2">
                        <span class="font-weight-bold">{{ t.song_name }}</span>
                        <v-chip size="x-small" color="primary" variant="tonal">
                          {{ (t.api_type || 'rvc').toUpperCase() }}
                        </v-chip>
                        <v-chip size="x-small" variant="outlined">{{ t.model_name }}</v-chip>
                        <v-chip size="x-small" :color="statusColor(t.status)" variant="flat">
                          {{ statusLabel(t.status) }}
                        </v-chip>
                      </div>
                    </template>

                    <template #subtitle>
                      <div v-if="t.status === 'running'" class="mt-2">
                        <v-progress-linear indeterminate color="primary" height="4" rounded />
                      </div>
                      <div v-else-if="t.status === 'error'" class="text-error mt-1">
                        {{ t.error || '推理失败' }}
                      </div>
                      <div v-else-if="t.status === 'done' && t.audio_file" class="mt-2">
                        <audio
                          controls
                          preload="metadata"
                          :src="audioUrl(t.audio_file)"
                          style="width: 100%; height: 36px"
                        />
                      </div>
                    </template>

                    <template #append>
                      <div class="d-flex align-center ga-1">
                        <v-btn
                          v-if="t.status === 'done' && t.audio_file"
                          icon="mdi-download"
                          size="small"
                          variant="text"
                          color="primary"
                          :href="audioUrl(t.audio_file)"
                          :download="t.audio_file"
                        />
                        <v-btn
                          icon="mdi-delete-outline"
                          size="small"
                          variant="text"
                          color="error"
                          @click="deleteTask(t)"
                        />
                      </div>
                    </template>
                  </v-list-item>

                  <v-list-item
                    v-if="!tasks.length"
                    title="暂无翻唱记录"
                    subtitle="搜歌并选择音色模型后即可生成"
                  />
                </v-list>
              </v-card>
            </v-col>
          </v-row>
        </v-tabs-window-item>

        <!-- 后端与模型配置 -->
        <v-tabs-window-item value="config">
          <v-row>
            <v-col cols="12" lg="6">
              <v-card variant="outlined" rounded="lg" class="pa-4">
                <v-card-title class="px-0 pt-0">RVCSVC-API 后端配置</v-card-title>
                <v-text-field
                  v-model="cfg.rvc_base_url"
                  label="RVC Gradio 后端地址"
                  density="comfortable"
                  variant="outlined"
                  class="mb-2"
                />
                <v-text-field
                  v-model="cfg.svc_base_url"
                  label="SVC Gradio 后端地址"
                  density="comfortable"
                  variant="outlined"
                  class="mb-2"
                />
                <v-select
                  v-model="cfg.default_api"
                  :items="musicApiItems"
                  label="网易云音乐数据源"
                  density="comfortable"
                  variant="outlined"
                  class="mb-2"
                />
                <v-text-field
                  v-if="cfg.default_api === 'netease_nodejs'"
                  v-model="cfg.nodejs_base_url"
                  label="NetEase NodeJS API 地址"
                  density="comfortable"
                  variant="outlined"
                  class="mb-2"
                />
                <v-text-field
                  v-model.number="cfg.inference_timeout"
                  type="number"
                  label="AI 推理超时时间（秒）"
                  density="comfortable"
                  variant="outlined"
                  class="mb-3"
                />
                <div class="d-flex ga-2">
                  <v-btn color="primary" :loading="savingCfg" @click="saveConfig">保存配置</v-btn>
                  <v-btn variant="tonal" :loading="checkingHealth" @click="checkHealth">检测连通性</v-btn>
                </div>
              </v-card>
            </v-col>

            <v-col cols="12" lg="6">
              <v-card variant="outlined" rounded="lg" class="pa-4">
                <v-card-title class="px-0 pt-0">音色模型别名（每行：模型文件名|||别名）</v-card-title>
                <v-textarea v-model="rvcModelsText" label="RVC 模型列表" rows="4" variant="outlined" class="mb-2" />
                <div class="d-flex justify-end mb-2">
                  <v-btn size="small" variant="tonal" :loading="refreshingModels" @click="refreshModels('rvc')">
                    拉取 RVC 模型
                  </v-btn>
                </div>
                <v-textarea v-model="svcModelsText" label="SVC 模型列表" rows="4" variant="outlined" class="mb-2" />
                <div class="d-flex justify-end ga-2">
                  <v-btn size="small" variant="tonal" :loading="refreshingModels" @click="refreshModels('svc')">
                    拉取 SVC 模型
                  </v-btn>
                  <v-btn color="primary" size="small" :loading="savingCfg" @click="saveConfig">保存模型列表</v-btn>
                </div>
              </v-card>
            </v-col>
          </v-row>
        </v-tabs-window-item>
      </v-tabs-window>
    </v-card-text>

    <ConfirmDialog ref="confirmRef" />
  </v-card>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import api from '../api'
import ConfirmDialog from './ConfirmDialog.vue'
import { useAuthStore } from '../stores/auth'
import { useToastStore } from '../stores/toast'

defineEmits(['close'])

const auth = useAuthStore()
const toast = useToastStore()
const confirmRef = ref(null)

const tab = ref('studio')
const loading = ref(false)
const searching = ref(false)
const refreshingModels = ref(false)
const submitting = ref(false)
const savingCfg = ref(false)
const checkingHealth = ref(false)

const searchKeyword = ref('')
const songs = ref([])
const tasks = ref([])
const health = ref({ rvc: { online: false }, svc: { online: false } })
const cfg = ref({
  rvc_base_url: 'http://127.0.0.1:7860/',
  svc_base_url: 'http://127.0.0.1:7866/',
  default_api: 'netease',
  nodejs_base_url: 'https://163api.qijieya.cn',
  inference_timeout: 300,
  rvc_models: [],
  svc_models: [],
})
const rvcModelsText = ref('')
const svcModelsText = ref('')

const coverForm = ref({
  api_type: 'rvc',
  song_id: '',
  song_name: '',
  model_name: '',
  key_shift: 0,
  vocal_vol: 0,
  inst_vol: 0,
})

const musicApiItems = [
  { title: '网易云官方 Web API (netease)', value: 'netease' },
  { title: '网易云 NodeJS API (netease_nodejs)', value: 'netease_nodejs' },
]

let pollTimer = null

const activeModelOptions = computed(() => {
  const list =
    coverForm.value.api_type === 'svc'
      ? cfg.value.svc_models || []
      : cfg.value.rvc_models || []
  return list.map((m) => ({
    title: m.alias ? `${m.alias} (${m.name})` : m.display,
    value: m.name,
  }))
})

function formatDuration(ms) {
  const sec = Math.floor((Number(ms) || 0) / 1000)
  const m = Math.floor(sec / 60)
  const s = String(sec % 60).padStart(2, '0')
  return `${m}:${s}`
}

function statusColor(s) {
  return { running: 'info', done: 'success', error: 'error' }[s] || 'secondary'
}

function statusLabel(s) {
  return { running: '推理生成中', done: '已完成', error: '失败' }[s] || s
}

function audioUrl(filename) {
  const q = auth.token ? `?token=${encodeURIComponent(auth.token)}` : ''
  return `/api/rvc/audio/${encodeURIComponent(filename)}${q}`
}

function selectSong(s) {
  coverForm.value.song_id = String(s.id)
  coverForm.value.song_name = `${s.name} - ${s.artists}`
}

async function loadConfig() {
  const { data } = await api.get('/rvc/config')
  cfg.value = data
  rvcModelsText.value = (data.rvc_models_keywords || []).join('\n')
  svcModelsText.value = (data.svc_models_keywords || []).join('\n')
  if (!coverForm.value.model_name && activeModelOptions.value.length) {
    coverForm.value.model_name = activeModelOptions.value[0].value
  }
}

async function loadTasks() {
  const { data } = await api.get('/rvc/tasks', { silentError: true })
  tasks.value = data.tasks || []
}

async function checkHealth() {
  checkingHealth.value = true
  try {
    const { data } = await api.get('/rvc/health', { silentError: true })
    health.value = data
  } finally {
    checkingHealth.value = false
  }
}

async function loadAll() {
  loading.value = true
  try {
    await Promise.all([loadConfig(), loadTasks(), checkHealth()])
  } finally {
    loading.value = false
  }
}

async function searchSongs() {
  const kw = (searchKeyword.value || '').trim()
  if (!kw) return
  searching.value = true
  try {
    const { data } = await api.get('/rvc/search', { params: { keyword: kw, limit: 10 } })
    songs.value = data.songs || []
    if (!songs.value.length) toast.info('未搜到匹配歌曲')
  } finally {
    searching.value = false
  }
}

async function refreshModels(apiType) {
  refreshingModels.value = true
  try {
    const { data } = await api.post('/rvc/models/refresh', { api_type: apiType })
    toast.success(`已刷新 ${apiType.toUpperCase()} 模型（共 ${data.models?.length || 0} 个）`)
    await loadConfig()
  } finally {
    refreshingModels.value = false
  }
}

async function saveConfig() {
  savingCfg.value = true
  try {
    await api.put('/rvc/config', {
      ...cfg.value,
      rvc_models_keywords: rvcModelsText.value.split('\n').map((s) => s.trim()).filter(Boolean),
      svc_models_keywords: svcModelsText.value.split('\n').map((s) => s.trim()).filter(Boolean),
    })
    toast.success('RVC/SVC 配置已保存')
    await loadConfig()
    await checkHealth()
  } finally {
    savingCfg.value = false
  }
}

async function startCover() {
  submitting.value = true
  try {
    await api.post('/rvc/cover', coverForm.value)
    toast.success('翻唱任务已提交，正在处理中')
    await loadTasks()
  } finally {
    submitting.value = false
  }
}

async function deleteTask(t) {
  const ok = await confirmRef.value.ask({
    title: '删除翻唱任务',
    message: `确定删除「${t.song_name}」的记录及音频文件吗？`,
    confirmText: '删除',
  })
  if (!ok) return
  await api.delete(`/rvc/tasks/${encodeURIComponent(t.id)}`)
  toast.success('已删除')
  await loadTasks()
}

onMounted(() => {
  loadAll()
  pollTimer = setInterval(() => {
    if (tasks.value.some((t) => t.status === 'running')) {
      loadTasks()
    }
  }, 3000)
})

onUnmounted(() => {
  if (pollTimer) clearInterval(pollTimer)
})
</script>
