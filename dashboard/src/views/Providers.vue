<template>
  <v-container fluid class="pa-4 pa-md-6">
    <PageHeader
      title="模型供应商"
      subtitle="管理对话、视觉与嵌入模型，支持预设模板、默认切换与连通性测试"
      icon="mdi-server-network"
      show-refresh
      :loading="loading"
      @refresh="load"
    >
      <template #actions>
        <v-btn color="primary" prepend-icon="mdi-plus" @click="openAdd">添加供应商</v-btn>
      </template>
    </PageHeader>

    <v-card v-if="chatProviders.length" rounded="lg" class="pa-4 mb-4">
      <div class="d-flex flex-wrap align-center ga-3">
        <span class="text-subtitle-2 font-weight-bold">故障转移顺序 (Fallback)：</span>
        <v-select
          v-model="fallbackList"
          :items="chatProviders.filter((p) => p.id !== defaultProvider).map((p) => p.id)"
          label="选择备选供应商（按顺序降级重试）"
          multiple
          chips
          closable-chips
          density="compact"
          variant="outlined"
          hide-details
          class="flex-grow-1"
          style="min-width: 240px"
        />
        <v-btn color="primary" variant="tonal" :loading="savingFallback" @click="saveFallback">
          保存备选顺序
        </v-btn>
      </div>
    </v-card>

    <v-row v-if="loading && !providers.length">
      <v-col cols="12" class="text-center py-8">
        <v-progress-circular indeterminate color="primary" />
      </v-col>
    </v-row>

    <v-row v-else>
      <v-col v-for="p in providers" :key="p.id" cols="12" md="6" lg="4">
        <v-card rounded="lg" class="h-100 d-flex flex-column">
          <v-card-title class="d-flex align-center justify-space-between">
            <div class="d-flex align-center ga-2 text-truncate">
              <span class="font-weight-bold">{{ p.id }}</span>
              <v-chip v-if="p.id === defaultProvider" size="x-small" color="primary" variant="flat">
                默认
              </v-chip>
              <v-chip size="x-small" variant="tonal">{{ typeZh(p.type) }}</v-chip>
            </div>
            <v-chip
              size="x-small"
              :color="p.has_api_key ? 'success' : (/host\.docker\.internal|127\.0\.0\.1|localhost|11434/.test(p.base_url || '') ? 'info' : 'warning')"
              variant="tonal"
            >
              {{ p.has_api_key ? '已配置密钥' : (/host\.docker\.internal|127\.0\.0\.1|localhost|11434/.test(p.base_url || '') ? '本地免密' : '未配置密钥') }}
            </v-chip>
          </v-card-title>

          <v-card-text class="flex-grow-1 text-body-2">
            <div class="mb-1">
              <span class="text-medium-emphasis">模型：</span>
              <code>{{ p.model || '-' }}</code>
            </div>
            <div class="text-truncate" :title="p.base_url">
              <span class="text-medium-emphasis">接口：</span>
              {{ p.base_url || '-' }}
            </div>
            <div v-if="testResults[p.id]" class="mt-2">
              <v-alert
                :type="testResults[p.id].ok ? 'success' : 'error'"
                variant="tonal"
                density="compact"
              >
                <span v-if="testResults[p.id].ok">
                  连通正常 · {{ testResults[p.id].latency_ms }}ms
                </span>
                <span v-else>{{ testResults[p.id].error }}</span>
              </v-alert>
            </div>
          </v-card-text>

          <v-divider />
          <v-card-actions>
            <v-btn
              v-if="p.id !== defaultProvider && p.type !== 'embedding'"
              size="small"
              variant="text"
              color="primary"
              @click="setDefault(p.id)"
            >
              设为默认
            </v-btn>
            <v-btn
              size="small"
              variant="text"
              prepend-icon="mdi-lan-connect"
              :loading="testingId === p.id"
              @click="testConn(p.id)"
            >
              测试
            </v-btn>
            <v-spacer />
            <v-btn icon="mdi-pencil-outline" size="small" variant="text" @click="openEdit(p)" />
            <v-btn
              icon="mdi-delete-outline"
              size="small"
              variant="text"
              color="error"
              @click="del(p.id)"
            />
          </v-card-actions>
        </v-card>
      </v-col>

      <v-col v-if="!providers.length" cols="12">
        <v-card rounded="lg" class="pa-8 text-center text-medium-emphasis">
          暂无模型供应商，点击右上角「添加供应商」快速接入
        </v-card>
      </v-col>
    </v-row>

    <v-dialog v-model="dialog" max-width="560">
      <v-card class="pa-4" rounded="lg">
        <v-card-title>{{ editing ? '编辑供应商' : '添加供应商' }}</v-card-title>
        <v-card-text>
          <div v-if="!editing" class="mb-4">
            <div class="text-caption text-medium-emphasis mb-2">快速填充模板</div>
            <div class="d-flex flex-wrap ga-2">
              <v-chip
                v-for="tpl in presets"
                :key="tpl.id"
                size="small"
                variant="tonal"
                color="primary"
                clickable
                @click="applyPreset(tpl)"
              >
                {{ tpl.label }}
              </v-chip>
            </div>
          </div>

          <v-form ref="formRef" @submit.prevent="save">
            <v-text-field
              v-model="form.id"
              label="供应商 ID（如 deepseek）"
              density="comfortable"
              variant="outlined"
              :disabled="editing"
              :rules="[rules.required]"
              class="mb-2"
            />
            <v-select
              v-model="form.type"
              :items="types"
              label="能力类型"
              density="comfortable"
              variant="outlined"
              class="mb-2"
            />
            <v-text-field
              v-model="form.base_url"
              label="Base URL"
              placeholder="https://api.deepseek.com"
              density="comfortable"
              variant="outlined"
              :rules="[rules.required]"
              class="mb-2"
            />
            <v-text-field
              v-model="form.api_key"
              :type="showKey ? 'text' : 'password'"
              :label="editing ? 'API Key（留空表示保持原有密钥）' : 'API Key'"
              :append-inner-icon="showKey ? 'mdi-eye-off' : 'mdi-eye'"
              density="comfortable"
              variant="outlined"
              class="mb-2"
              @click:append-inner="showKey = !showKey"
            />
            <v-text-field
              v-model="form.model"
              label="模型名称（如 deepseek-chat）"
              density="comfortable"
              variant="outlined"
              :rules="[rules.required]"
            />
          </v-form>
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn variant="text" @click="dialog = false">取消</v-btn>
          <v-btn color="primary" variant="flat" :loading="saving" @click="save">保存</v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>

    <ConfirmDialog ref="confirmRef" />
  </v-container>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import api from '../api'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import PageHeader from '../components/PageHeader.vue'
import { useAppStore } from '../stores/app'
import { useToastStore } from '../stores/toast'

const toast = useToastStore()
const app = useAppStore()
const confirmRef = ref(null)
const formRef = ref(null)

const providers = ref([])
const defaultProvider = ref('')
const fallbackList = ref([])
const loading = ref(false)
const saving = ref(false)
const savingFallback = ref(false)
const dialog = ref(false)
const editing = ref(false)
const showKey = ref(false)
const testingId = ref('')
const testResults = ref({})

const chatProviders = computed(() =>
  providers.value.filter((p) => p.type !== 'embedding'),
)

const types = [
  { title: '对话 (chat)', value: 'chat' },
  { title: '嵌入 (embedding)', value: 'embedding' },
  { title: '视觉 (vision)', value: 'vision' },
  { title: '多模态 (multimodal)', value: 'multimodal' },
]

const presets = [
  { id: 'deepseek', label: 'DeepSeek', base_url: 'https://api.deepseek.com', model: 'deepseek-chat', type: 'chat' },
  { id: 'openai', label: 'OpenAI', base_url: 'https://api.openai.com/v1', model: 'gpt-4o-mini', type: 'chat' },
  { id: 'moonshot', label: 'Moonshot (Kimi)', base_url: 'https://api.moonshot.cn/v1', model: 'moonshot-v1-8k', type: 'chat' },
  { id: 'ollama', label: 'Ollama 本地', base_url: 'http://127.0.0.1:11434/v1', model: 'qwen2.5:7b', type: 'chat' },
  { id: 'ollama-emb', label: 'Ollama 嵌入', base_url: 'http://127.0.0.1:11434', model: 'bge-m3', type: 'embedding' },
]

const form = ref({ id: '', base_url: '', api_key: '', model: '', type: 'chat' })
const rules = {
  required: (v) => Boolean(String(v || '').trim()) || '不能为空',
}

function typeZh(t) {
  return { chat: '对话', embedding: '嵌入', vision: '视觉', multimodal: '多模态' }[t] || t
}

function applyPreset(tpl) {
  form.value.id = tpl.id
  form.value.base_url = tpl.base_url
  form.value.model = tpl.model
  form.value.type = tpl.type
}

async function load() {
  loading.value = true
  try {
    const { data } = await api.get('/providers')
    providers.value = data.providers || []
    defaultProvider.value = data.default || ''
    fallbackList.value = data.fallback || []
  } finally {
    loading.value = false
  }
}

function openAdd() {
  editing.value = false
  showKey.value = false
  form.value = { id: '', base_url: '', api_key: '', model: '', type: 'chat' }
  dialog.value = true
}

function openEdit(p) {
  editing.value = true
  showKey.value = false
  form.value = { id: p.id, base_url: p.base_url, api_key: '', model: p.model, type: p.type }
  dialog.value = true
}

async function save() {
  const { valid } = await formRef.value.validate()
  if (!valid) return
  saving.value = true
  try {
    if (editing.value) {
      await api.put('/providers/' + encodeURIComponent(form.value.id), form.value)
      toast.success('供应商已更新')
    } else {
      await api.post('/providers', form.value)
      toast.success('供应商已添加')
    }
    dialog.value = false
    await load()
    await app.fetchStatus()
  } finally {
    saving.value = false
  }
}

async function setDefault(pid) {
  await api.post('/providers/default', {
    default_provider: pid,
    fallback: fallbackList.value.filter((x) => x !== pid),
  })
  toast.success(`已将 ${pid} 设为默认供应商`)
  await load()
  await app.fetchStatus()
}

async function saveFallback() {
  savingFallback.value = true
  try {
    await api.post('/providers/default', {
      default_provider: defaultProvider.value,
      fallback: fallbackList.value,
    })
    toast.success('故障转移顺序已保存')
    await load()
  } finally {
    savingFallback.value = false
  }
}

async function testConn(pid) {
  testingId.value = pid
  try {
    const { data } = await api.post(`/providers/${encodeURIComponent(pid)}/test`, {}, { silentError: true })
    testResults.value[pid] = data
    toast.success(`${pid} 测试成功 (${data.latency_ms}ms)`)
  } catch (e) {
    const data = e.response?.data || { ok: false, error: e.message }
    testResults.value[pid] = data
    toast.error(`${pid} 测试失败：${data.error}`)
  } finally {
    testingId.value = ''
  }
}

async function del(id) {
  const ok = await confirmRef.value.ask({
    title: '删除供应商',
    message: `确定删除供应商 ${id} 吗？`,
    confirmText: '删除',
  })
  if (!ok) return
  await api.delete('/providers/' + encodeURIComponent(id))
  toast.success('供应商已删除')
  await load()
  await app.fetchStatus()
}

onMounted(load)
</script>
