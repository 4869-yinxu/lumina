<template>
  <v-card rounded="lg">
    <v-toolbar density="comfortable" color="surface">
      <v-icon color="success" class="ml-4 mr-2">mdi-wechat</v-icon>
      <v-toolbar-title class="font-weight-bold">
        微信聊天记录只读问答与 MinerU 解析（Owner 独占）
      </v-toolbar-title>
      <v-chip
        size="small"
        :color="health.online ? 'success' : 'warning'"
        variant="tonal"
        class="mr-2"
      >
        宿主机网关 {{ health.online ? `在线 (${health.latency_ms}ms)` : '未连接' }}
      </v-chip>
      <v-chip
        v-if="health.online"
        size="small"
        :color="health.drivers?.key_initialized ? 'success' : 'warning'"
        variant="tonal"
        class="mr-2"
      >
        {{ health.drivers?.key_initialized ? '微信密钥就绪' : '待提取密钥' }}
      </v-chip>
      <v-chip
        v-if="health.online"
        size="small"
        color="primary"
        variant="tonal"
        class="mr-2"
      >
        总结源: {{ health.llm_source || 'deepseek' }}
      </v-chip>
      <v-btn icon="mdi-refresh" :loading="loading" @click="loadAll" />
      <v-btn icon="mdi-close" @click="$emit('close')" />
    </v-toolbar>

    <v-divider />

    <v-card-text class="pa-4">
      <v-alert
        v-if="!health.online"
        type="warning"
        variant="tonal"
        density="comfortable"
        class="mb-4"
      >
        宿主机网关暂未启动。请在本机终端执行
        <code>cd /Users/a4869/project/ai-bot/wechat-gateway && ./setup_wizard.sh</code>
        完成一键授权与后台启动。
      </v-alert>

      <v-tabs v-model="tab" color="primary" class="mb-4">
        <v-tab value="qa" prepend-icon="mdi-comment-search-outline">双通道问答与解析工作台</v-tab>
        <v-tab value="config" prepend-icon="mdi-tune">模型路由与 MinerU 配置</v-tab>
      </v-tabs>

      <v-tabs-window v-model="tab">
        <!-- 双通道问答与 MinerU 解析测试 -->
        <v-tabs-window-item value="qa">
          <v-row>
            <v-col cols="12" lg="5">
              <v-card variant="outlined" rounded="lg" class="pa-4">
                <v-btn-toggle
                  v-model="qaForm.mode"
                  mandatory
                  color="primary"
                  density="compact"
                  class="mb-4 d-flex"
                >
                  <v-btn value="summarize" class="flex-grow-1">群/私聊总结</v-btn>
                  <v-btn value="search" class="flex-grow-1">关键词原话</v-btn>
                  <v-btn value="media" class="flex-grow-1">MinerU 附件</v-btn>
                </v-btn-toggle>

                <template v-if="qaForm.mode !== 'media'">
                  <div class="d-flex ga-2 mb-2">
                    <v-text-field
                      v-model="qaForm.target"
                      :label="qaForm.mode === 'summarize' ? '微信群名 / 备注名（必填）' : '限定群名 / 备注名（可选）'"
                      density="comfortable"
                      variant="outlined"
                      hide-details
                    />
                    <v-btn
                      variant="tonal"
                      height="48"
                      :loading="finding"
                      @click="findSessions"
                    >
                      查会话
                    </v-btn>
                  </div>

                  <v-chip-group
                    v-if="candidates.length"
                    class="mb-2"
                    selected-class="text-primary"
                  >
                    <v-chip
                      v-for="c in candidates"
                      :key="c.id"
                      size="small"
                      variant="tonal"
                      @click="qaForm.target = c.display"
                    >
                      {{ c.display }} ({{ c.is_group ? '群' : '私聊' }})
                    </v-chip>
                  </v-chip-group>

                  <v-select
                    v-model="qaForm.time_range"
                    :items="timeItems"
                    label="时间范围"
                    density="comfortable"
                    variant="outlined"
                    class="mb-2"
                  />

                  <v-text-field
                    v-if="qaForm.mode === 'summarize'"
                    v-model="qaForm.focus_query"
                    label="关注焦点（可选，如：有哪些待办和分歧？）"
                    density="comfortable"
                    variant="outlined"
                    class="mb-3"
                  />

                  <v-text-field
                    v-else
                    v-model="qaForm.keyword"
                    label="搜索关键词（如：报销、服务器、密码）"
                    density="comfortable"
                    variant="outlined"
                    class="mb-3"
                  />
                </template>

                <template v-else>
                  <v-text-field
                    v-model="qaForm.file_path"
                    label="宿主机附件/图片路径（如 PDF / Word / 截图）"
                    density="comfortable"
                    variant="outlined"
                    class="mb-2"
                  />
                  <v-text-field
                    v-model="qaForm.url"
                    label="或在线文档 URL"
                    density="comfortable"
                    variant="outlined"
                    class="mb-2"
                  />
                  <v-text-field
                    v-model="qaForm.message_id"
                    label="或微信消息 ID（配合 MCP 转写语音/提取附件）"
                    density="comfortable"
                    variant="outlined"
                    class="mb-3"
                  />
                </template>

                <v-btn
                  color="primary"
                  size="large"
                  block
                  prepend-icon="mdi-play"
                  :loading="running"
                  @click="runQa"
                >
                  执行查询
                </v-btn>
              </v-card>
            </v-col>

            <v-col cols="12" lg="7">
              <v-card variant="outlined" rounded="lg" class="pa-4 h-100">
                <div class="d-flex align-center justify-space-between mb-2">
                  <span class="text-subtitle-1 font-weight-bold">返回结果</span>
                  <v-chip v-if="resultMeta" size="x-small" color="primary" variant="tonal">
                    {{ resultMeta }}
                  </v-chip>
                </div>
                <v-divider class="mb-3" />

                <div v-if="!resultMarkdown && !resultHits.length" class="text-medium-emphasis py-10 text-center">
                  在左侧输入群名、关键词或文件路径后点击「执行查询」
                </div>

                <MarkdownRenderer v-if="resultMarkdown" :content="resultMarkdown" />

                <div v-if="resultHits.length">
                  <div
                    v-for="(h, idx) in resultHits"
                    :key="idx"
                    class="mb-3 pa-3 rounded-lg"
                    style="background: rgba(128, 128, 128, 0.08)"
                  >
                    <template v-if="h.context">
                      <div class="text-caption font-weight-bold text-primary mb-1">
                        命中 #{{ idx + 1 }}：{{ h.match?.time }} {{ h.match?.sender }}
                      </div>
                      <div
                        v-for="(ctxMsg, cIdx) in h.context"
                        :key="cIdx"
                        class="text-body-2 py-1"
                        :class="ctxMsg === h.match ? 'font-weight-bold' : 'text-medium-emphasis'"
                      >
                        [{{ ctxMsg.time }}] {{ ctxMsg.sender }}: {{ ctxMsg.content }}
                      </div>
                    </template>
                    <template v-else>
                      <pre class="text-caption" style="white-space: pre-wrap">{{ JSON.stringify(h, null, 2) }}</pre>
                    </template>
                  </div>
                </div>
              </v-card>
            </v-col>
          </v-row>
        </v-tabs-window-item>

        <!-- 模型路由与 MinerU 配置 -->
        <v-tabs-window-item value="config">
          <v-row>
            <v-col cols="12" lg="6">
              <v-card variant="outlined" rounded="lg" class="pa-4">
                <v-card-title class="px-0 pt-0">总结层模型源热切换</v-card-title>
                <v-radio-group v-model="gwCfg.llm_source" color="primary" class="mb-2">
                  <v-radio
                    label="云端 DeepSeek API（总结质量高、速度快）"
                    value="deepseek"
                  />
                  <v-radio
                    label="本机 Ollama（原始微信记录 100% 不出本机）"
                    value="ollama"
                  />
                </v-radio-group>

                <template v-if="gwCfg.llm_source === 'deepseek'">
                  <v-text-field
                    v-model="gwCfg.deepseek_base_url"
                    label="DeepSeek Base URL"
                    density="comfortable"
                    variant="outlined"
                    class="mb-2"
                  />
                  <v-text-field
                    v-model="gwCfg.deepseek_model"
                    label="DeepSeek 模型名"
                    density="comfortable"
                    variant="outlined"
                    class="mb-2"
                  />
                  <v-text-field
                    v-model="secretPatch.deepseek_api_key"
                    type="password"
                    :label="gwCfg.has_deepseek_key ? 'DeepSeek Key（已配置，留空保持不变）' : '设置 DeepSeek Key'"
                    density="comfortable"
                    variant="outlined"
                    class="mb-2"
                  />
                </template>

                <template v-else>
                  <v-text-field
                    v-model="gwCfg.ollama_base_url"
                    label="本机 Ollama OpenAI 兼容地址"
                    density="comfortable"
                    variant="outlined"
                    class="mb-2"
                  />
                  <v-text-field
                    v-model="gwCfg.ollama_model"
                    label="Ollama 模型名称（如 qwen2.5:7b）"
                    density="comfortable"
                    variant="outlined"
                    class="mb-2"
                  />
                </template>

                <v-text-field
                  v-model.number="gwCfg.topic_gap_minutes"
                  type="number"
                  label="话题自动切分静默间隔（分钟）"
                  density="comfortable"
                  variant="outlined"
                />
              </v-card>
            </v-col>

            <v-col cols="12" lg="6">
              <v-card variant="outlined" rounded="lg" class="pa-4">
                <v-card-title class="px-0 pt-0">网关连接与 MinerU v4 解析配置</v-card-title>
                <v-text-field
                  v-model="bridgeCfg.gateway_url"
                  label="宿主机网关地址（容器内填 http://host.docker.internal:8788）"
                  density="comfortable"
                  variant="outlined"
                  class="mb-2"
                />
                <v-text-field
                  v-model="secretPatch.bridge_token"
                  type="password"
                  :label="bridgeCfg.has_bridge_token ? '网关 Bearer Token（已配置，留空保持不变）' : '网关 Bearer Token'"
                  density="comfortable"
                  variant="outlined"
                  class="mb-3"
                />

                <v-select
                  v-model="gwCfg.mineru_model_version"
                  :items="[
                    { title: 'vlm（多模态高精度，支持复杂排版与图表）', value: 'vlm' },
                    { title: 'pipeline（标准高速管线）', value: 'pipeline' },
                  ]"
                  label="MinerU 模型版本"
                  density="comfortable"
                  variant="outlined"
                  class="mb-2"
                />
                <v-text-field
                  v-model="secretPatch.mineru_api_key"
                  type="password"
                  :label="gwCfg.has_mineru_key ? 'MinerU API Key（已配置，留空保持不变）' : '设置 MinerU API Key'"
                  density="comfortable"
                  variant="outlined"
                  class="mb-3"
                />

                <v-btn color="primary" block :loading="saving" @click="saveConfig">
                  保存全部配置
                </v-btn>
              </v-card>
            </v-col>
          </v-row>
        </v-tabs-window-item>
      </v-tabs-window>
    </v-card-text>
  </v-card>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import api from '../api'
import MarkdownRenderer from './MarkdownRenderer.vue'
import { useToastStore } from '../stores/toast'

defineEmits(['close'])

const toast = useToastStore()
const tab = ref('qa')
const loading = ref(false)
const finding = ref(false)
const running = ref(false)
const saving = ref(false)

const health = ref({ online: false })
const bridgeCfg = ref({ gateway_url: 'http://host.docker.internal:8788', has_bridge_token: false })
const gwCfg = ref({
  llm_source: 'deepseek',
  deepseek_base_url: 'https://api.deepseek.com',
  deepseek_model: 'deepseek-flash',
  has_deepseek_key: false,
  ollama_base_url: 'http://127.0.0.1:11434/v1',
  ollama_model: 'qwen2.5:7b',
  has_mineru_key: false,
  mineru_model_version: 'vlm',
  topic_gap_minutes: 10,
})
const secretPatch = ref({ bridge_token: '', deepseek_api_key: '', mineru_api_key: '' })

const qaForm = ref({
  mode: 'summarize',
  target: '',
  time_range: 'today',
  focus_query: '',
  keyword: '',
  file_path: '',
  url: '',
  message_id: '',
})
const candidates = ref([])
const resultMarkdown = ref('')
const resultHits = ref([])
const resultMeta = ref('')

const timeItems = [
  { title: '今天 (today)', value: 'today' },
  { title: '昨天 (yesterday)', value: 'yesterday' },
  { title: '最近 3 天 (3d)', value: '3d' },
  { title: '最近 7 天 (7d)', value: '7d' },
]

async function loadAll() {
  loading.value = true
  try {
    const [hRes, cRes] = await Promise.all([
      api.get('/wechat/health', { silentError: true }),
      api.get('/wechat/config', { silentError: true }),
    ])
    health.value = hRes.data || { online: false }
    if (cRes.data?.bridge) bridgeCfg.value = cRes.data.bridge
    if (cRes.data?.gateway && Object.keys(cRes.data.gateway).length) {
      gwCfg.value = { ...gwCfg.value, ...cRes.data.gateway }
    }
  } finally {
    loading.value = false
  }
}

async function findSessions() {
  finding.value = true
  try {
    const { data } = await api.post('/wechat/qa', {
      mode: 'find',
      target: qaForm.value.target,
      limit: 10,
    })
    candidates.value = data.candidates || []
    if (!candidates.value.length) toast.info('未匹配到会话')
  } finally {
    finding.value = false
  }
}

async function runQa() {
  running.value = true
  resultMarkdown.value = ''
  resultHits.value = []
  resultMeta.value = ''
  try {
    const { data } = await api.post('/wechat/qa', qaForm.value)
    if (qaForm.value.mode === 'summarize') {
      resultMarkdown.value = data.markdown || '（无总结内容）'
      resultMeta.value = `${data.resolved_target?.display || qaForm.value.target} · 清洗后 ${data.message_count_cleaned} 条 · ${data.topic_chunks} 个话题块 · ${data.llm_source}`
    } else if (qaForm.value.mode === 'search') {
      resultHits.value = data.hits || []
      resultMeta.value = `命中 ${data.hits_count || 0} 处`
    } else {
      resultMarkdown.value = data.markdown || JSON.stringify(data, null, 2)
      resultMeta.value = data.parser || data.source || '媒体解析完成'
    }
  } finally {
    running.value = false
  }
}

async function saveConfig() {
  saving.value = true
  try {
    await api.put('/wechat/config', {
      bridge: {
        gateway_url: bridgeCfg.value.gateway_url,
        bridge_token: secretPatch.value.bridge_token,
      },
      gateway: {
        ...gwCfg.value,
        deepseek_api_key: secretPatch.value.deepseek_api_key,
        mineru_api_key: secretPatch.value.mineru_api_key,
      },
    })
    secretPatch.value = { bridge_token: '', deepseek_api_key: '', mineru_api_key: '' }
    toast.success('微信网关与模型配置已保存')
    await loadAll()
  } finally {
    saving.value = false
  }
}

onMounted(loadAll)
</script>
