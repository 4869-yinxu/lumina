<template>
  <v-container fluid class="pa-4 pa-md-6">
    <PageHeader
      title="系统配置与运行环境"
      subtitle="实时查看与调整 Agent 运行参数、OneBot 接入地址及凭证配置状态"
      icon="mdi-cog-outline"
      show-refresh
      :loading="loading"
      @refresh="load"
    >
      <template #actions>
        <v-btn color="primary" prepend-icon="mdi-content-save-outline" :loading="saving" @click="save">
          保存运行时配置
        </v-btn>
      </template>
    </PageHeader>

    <v-row>
      <v-col cols="12" lg="7">
        <v-card rounded="lg" class="pa-4 mb-4">
          <v-card-title class="px-0 pt-0">Agent 与模型参数</v-card-title>
          <v-row>
            <v-col cols="12" sm="6">
              <v-text-field
                v-model="config.deepseek_model"
                label="默认模型名称"
                density="comfortable"
                variant="outlined"
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-text-field
                v-model.number="config.max_steps"
                type="number"
                label="单轮最大工具步数 (max_steps)"
                density="comfortable"
                variant="outlined"
              />
            </v-col>
            <v-col cols="12">
              <v-text-field
                v-model="config.deepseek_base_url"
                label="默认 API Base URL"
                density="comfortable"
                variant="outlined"
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-text-field
                v-model="config.timezone"
                label="时区"
                density="comfortable"
                variant="outlined"
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-text-field
                v-model="config.embedding_model"
                label="Embedding 模型"
                density="comfortable"
                variant="outlined"
              />
            </v-col>
            <v-col cols="12">
              <v-text-field
                v-model="config.ollama_url"
                label="Ollama 服务地址"
                density="comfortable"
                variant="outlined"
              />
            </v-col>
          </v-row>
        </v-card>

        <v-card rounded="lg" class="pa-4">
          <v-card-title class="px-0 pt-0">OneBot / 接入平台地址</v-card-title>
          <v-row>
            <v-col cols="12" sm="6">
              <v-text-field
                v-model="config.snowluma_http_url"
                label="OneBot HTTP URL"
                density="comfortable"
                variant="outlined"
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-text-field
                v-model="config.snowluma_ws_url"
                label="OneBot WS URL"
                density="comfortable"
                variant="outlined"
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-text-field
                v-model="config.reverse_host"
                label="反向 WS 监听地址"
                density="comfortable"
                variant="outlined"
                disabled
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-text-field
                v-model="config.reverse_port"
                label="反向 WS 端口"
                density="comfortable"
                variant="outlined"
                disabled
              />
            </v-col>
          </v-row>
        </v-card>
      </v-col>

      <v-col cols="12" lg="5">
        <v-card rounded="lg" class="pa-4 mb-4">
          <v-card-title class="px-0 pt-0">密钥与安全凭证</v-card-title>
          <v-list density="compact" class="mb-3">
            <v-list-item v-for="item in secretItems" :key="item.label" :title="item.label">
              <template #append>
                <v-chip size="x-small" :color="item.ok ? 'success' : 'warning'" variant="tonal">
                  {{ item.ok ? '已配置' : '未配置' }}
                </v-chip>
                <v-btn
                  v-if="item.ok && item.secretKey"
                  size="x-small"
                  variant="text"
                  color="error"
                  class="ml-1"
                  @click="clearSecret(item.secretKey, item.label)"
                >
                  清空
                </v-btn>
              </template>
            </v-list-item>
          </v-list>

          <v-divider class="mb-3" />
          <div class="text-caption text-medium-emphasis mb-2">
            更新密钥（留空表示保持原有值不变，保存后立即持久化生效）
          </div>
          <v-text-field
            v-model="secretForm.deepseek_api_key"
            type="password"
            label="更新默认模型 API Key"
            density="compact"
            variant="outlined"
            class="mb-2"
          />
          <v-text-field
            v-model="secretForm.tavily_api_key"
            type="password"
            label="更新 Tavily 联网搜索 Key"
            density="compact"
            variant="outlined"
            class="mb-2"
          />
          <v-text-field
            v-model="secretForm.admin_password"
            type="password"
            label="更新管理台登录密码"
            density="compact"
            variant="outlined"
          />
        </v-card>

        <v-card rounded="lg" class="pa-4">
          <v-card-title class="px-0 pt-0">系统信息</v-card-title>
          <v-list density="compact">
            <v-list-item title="Python 版本" :subtitle="system.python || '-'" />
            <v-list-item title="运行平台" :subtitle="system.platform || '-'" />
            <v-list-item title="运行时长" :subtitle="formatUptime(system.uptime_seconds)" />
            <v-list-item title="数据库路径" :subtitle="system.db_path || '-'" />
            <v-list-item title="供应商配置" :subtitle="system.providers_config || '-'" />
            <v-list-item title="MCP 配置" :subtitle="system.mcp_config || '-'" />
          </v-list>
        </v-card>
      </v-col>
    </v-row>
  </v-container>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import api from '../api'
import PageHeader from '../components/PageHeader.vue'
import { useAppStore } from '../stores/app'
import { useToastStore } from '../stores/toast'
import { formatUptime } from '../utils/format'

const toast = useToastStore()
const app = useAppStore()

const loading = ref(false)
const saving = ref(false)
const config = ref({})
const secrets = ref({})
const system = ref({})
const secretForm = ref({ deepseek_api_key: '', tavily_api_key: '', admin_password: '' })

const secretItems = computed(() => [
  { label: 'DeepSeek / 主模型 API Key', ok: secrets.value.has_deepseek_key, secretKey: 'deepseek_api_key' },
  { label: 'Tavily 联网搜索 Key', ok: secrets.value.has_tavily_key, secretKey: 'tavily_api_key' },
  { label: '管理台登录密码', ok: secrets.value.has_admin_password, secretKey: 'admin_password' },
  { label: 'OneBot HTTP Token', ok: secrets.value.has_snowluma_http_token },
  { label: 'OneBot WS Token', ok: secrets.value.has_snowluma_ws_token },
])

async function load() {
  loading.value = true
  try {
    const { data } = await api.get('/config')
    config.value = data.config || {}
    secrets.value = data.secrets || {}
    system.value = data.system || {}
  } finally {
    loading.value = false
  }
}

async function save() {
  saving.value = true
  try {
    const payload = { ...config.value }
    for (const [k, v] of Object.entries(secretForm.value)) {
      if ((v || '').trim()) {
        payload[k] = v.trim()
      }
    }
    await api.put('/config', payload)
    secretForm.value = { deepseek_api_key: '', tavily_api_key: '', admin_password: '' }
    toast.success('配置已持久化并实时生效')
    await load()
    await app.fetchStatus()
  } finally {
    saving.value = false
  }
}

async function clearSecret(secretKey, label) {
  await api.put('/config', { [secretKey]: '' })
  toast.info(`已清空 ${label}`)
  await load()
  await app.fetchStatus()
}

onMounted(load)
</script>
