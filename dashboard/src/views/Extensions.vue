<template>
  <v-container fluid class="pa-4 pa-md-6">
    <PageHeader
      title="扩展与插件"
      subtitle="管理多协议 MCP 工具服务器、SKILL.md 渐进披露技能与内置/本地插件"
      icon="mdi-puzzle-outline"
      show-refresh
      :loading="loading"
      @refresh="loadAll"
    >
      <template #actions>
        <v-btn
          variant="tonal"
          color="primary"
          prepend-icon="mdi-account-group-outline"
          to="/groups"
        >
          配置群组工作区绑定
        </v-btn>
      </template>
    </PageHeader>

    <v-tabs v-model="tab" color="primary" class="mb-4">
      <v-tab value="mcp" prepend-icon="mdi-connection">
        MCP 服务器 ({{ mcpServers.length }})
      </v-tab>
      <v-tab value="skills" prepend-icon="mdi-lightning-bolt-outline">
        Skills ({{ skills.length }})
      </v-tab>
      <v-tab value="plugins" prepend-icon="mdi-puzzle-outline">
        插件 ({{ plugins.length }})
      </v-tab>
    </v-tabs>

    <v-tabs-window v-model="tab">
      <!-- MCP -->
      <v-tabs-window-item value="mcp">
        <v-row>
          <v-col cols="12" lg="7">
            <v-card rounded="lg">
              <v-card-title>已配置的 MCP 服务器</v-card-title>
              <v-divider />
              <v-list density="comfortable">
                <v-list-item v-for="s in mcpServers" :key="s.name">
                  <template #title>
                    <span class="font-weight-medium">{{ s.name }}</span>
                    <v-chip
                      size="x-small"
                      :color="s.loaded ? 'success' : 'secondary'"
                      variant="tonal"
                      class="ml-2"
                    >
                      {{ s.loaded ? '已连接' : '未连接' }}
                    </v-chip>
                    <v-chip
                      size="x-small"
                      color="indigo"
                      variant="outlined"
                      class="ml-1"
                    >
                      {{ s.transport || 'stdio' }}
                    </v-chip>
                    <v-chip
                      v-for="gid in s.groups || []"
                      :key="gid"
                      size="x-small"
                      color="deep-purple"
                      variant="tonal"
                      class="ml-1"
                    >
                      群 {{ gid }}
                    </v-chip>
                  </template>
                  <template #subtitle>
                    <code v-if="s.url">{{ s.url }}</code>
                    <code v-else>{{ s.command }} {{ (s.args || []).join(' ') }}</code>
                    <span v-if="s.env_keys?.length" class="ml-2 text-caption">
                      · ENV: {{ s.env_keys.join(', ') }}
                    </span>
                  </template>
                  <template #append>
                    <v-btn
                      v-if="!s.loaded"
                      icon="mdi-play"
                      size="small"
                      variant="text"
                      color="primary"
                      title="启动并连接"
                      :loading="busyItem === `mcp:${s.name}`"
                      @click="startMcp(s.name)"
                    />
                    <v-btn
                      v-else
                      icon="mdi-stop"
                      size="small"
                      variant="text"
                      color="warning"
                      title="断开连接并卸载工具"
                      :loading="busyItem === `mcp:${s.name}`"
                      @click="stopMcp(s.name)"
                    />
                    <v-btn
                      icon="mdi-delete-outline"
                      size="small"
                      variant="text"
                      color="error"
                      title="删除配置"
                      @click="deleteMcp(s.name)"
                    />
                  </template>
                </v-list-item>
                <v-list-item v-if="!mcpServers.length" title="（暂无 MCP 服务器）" />
              </v-list>
            </v-card>
          </v-col>

          <v-col cols="12" lg="5">
            <v-card rounded="lg" class="pa-4">
              <v-card-title class="px-0 pt-0">添加并连接 MCP 服务器</v-card-title>
              <v-text-field
                v-model="mcpForm.name"
                label="名称（如 lark / filesystem）"
                density="comfortable"
                variant="outlined"
                class="mb-2"
              />
              <v-select
                v-model="mcpForm.transport"
                :items="transportItems"
                label="传输协议"
                density="comfortable"
                variant="outlined"
                class="mb-2"
              />
              <template v-if="mcpForm.transport !== 'stdio'">
                <v-text-field
                  v-model="mcpForm.url"
                  label="MCP 服务端 URL（如 http://host.docker.internal:8790/mcp）"
                  density="comfortable"
                  variant="outlined"
                  class="mb-2"
                />
              </template>
              <template v-else>
                <v-text-field
                  v-model="mcpForm.command"
                  label="启动命令（如 npx / uvx）"
                  density="comfortable"
                  variant="outlined"
                  class="mb-2"
                />
                <v-text-field
                  v-model="mcpForm.argsStr"
                  label="命令参数（逗号分隔，如 -y,@modelcontextprotocol/server-fetch）"
                  density="comfortable"
                  variant="outlined"
                  class="mb-2"
                />
                <v-textarea
                  v-model="mcpForm.envStr"
                  label="环境变量（KEY=VALUE，支持 ${ENV} 占位符）"
                  rows="2"
                  density="comfortable"
                  variant="outlined"
                  class="mb-2"
                />
              </template>
              <v-text-field
                v-model="mcpForm.groupsStr"
                label="限定可用 QQ 群号（逗号分隔，留空为全局可用）"
                density="comfortable"
                variant="outlined"
                class="mb-3"
              />
              <v-btn
                color="primary"
                block
                :loading="addingMcp"
                :disabled="!canSubmitMcp"
                @click="addMcp"
              >
                添加并热连接
              </v-btn>
            </v-card>
          </v-col>
        </v-row>
      </v-tabs-window-item>

      <!-- Skills -->
      <v-tabs-window-item value="skills">
        <v-row>
          <v-col cols="12" lg="7">
            <v-card rounded="lg">
              <v-card-title class="d-flex flex-wrap align-center justify-space-between ga-2">
                <span>技能列表</span>
                <div class="d-flex align-center ga-2">
                  <v-btn
                    size="small"
                    variant="tonal"
                    color="primary"
                    prepend-icon="mdi-folder-refresh-outline"
                    :loading="reloadingSkills"
                    @click="reloadSkillDirs"
                  >
                    重扫 SKILL.md
                  </v-btn>
                  <v-text-field
                    v-model="skillQuery"
                    placeholder="搜索技能..."
                    prepend-inner-icon="mdi-magnify"
                    density="compact"
                    variant="outlined"
                    hide-details
                    clearable
                    style="min-width: 200px; max-width: 240px"
                  />
                </div>
              </v-card-title>
              <v-divider />
              <v-list density="comfortable">
                <v-list-item v-for="s in filteredSkills" :key="s.id">
                  <template #title>
                    <span class="font-weight-medium">{{ s.display_name || s.name }}</span>
                    <v-chip
                      size="x-small"
                      :color="s.kind === 'skill_md' ? 'indigo' : 'teal'"
                      variant="tonal"
                      class="ml-2"
                    >
                      {{ s.kind === 'skill_md' ? 'SKILL.md · 渐进披露' : '触发词技能' }}
                    </v-chip>
                    <v-chip
                      v-for="gid in s.groups || []"
                      :key="`g:${gid}`"
                      size="x-small"
                      color="deep-purple"
                      variant="tonal"
                      class="ml-1"
                    >
                      群 {{ gid }}
                    </v-chip>
                    <v-chip
                      v-for="tr in s.trigger || []"
                      :key="tr"
                      size="x-small"
                      color="primary"
                      variant="tonal"
                      class="ml-1"
                    >
                      {{ tr }}
                    </v-chip>
                  </template>
                  <template #subtitle>
                    <span>{{ s.description || s.prompt }}</span>
                    <span
                      v-if="s.references?.length"
                      class="text-caption text-medium-emphasis ml-2"
                    >
                      （附属参考文档：{{ s.references.join(', ') }}）
                    </span>
                  </template>
                  <template #append>
                    <template v-if="s.kind !== 'skill_md'">
                      <v-btn
                        icon="mdi-pencil-outline"
                        size="small"
                        variant="text"
                        @click="openEditSkill(s)"
                      />
                      <v-btn
                        icon="mdi-delete-outline"
                        size="small"
                        variant="text"
                        color="error"
                        @click="delSkill(s)"
                      />
                    </template>
                    <v-chip v-else size="x-small" variant="outlined">
                      目录托管 ({{ s.name }})
                    </v-chip>
                  </template>
                </v-list-item>
                <v-list-item v-if="!filteredSkills.length" title="（无匹配技能）" />
              </v-list>
            </v-card>
          </v-col>

          <v-col cols="12" lg="5">
            <v-card rounded="lg" class="pa-4">
              <v-card-title class="px-0 pt-0">新建轻量触发词技能</v-card-title>
              <div class="text-caption text-medium-emphasis mb-3">
                大型领域技能建议以 <code>SKILL.md</code> 形式放入 <code>data/skills/&lt;name&gt;/SKILL.md</code> 后点击「重扫 SKILL.md」，由 Agent 按需调用 <code>read_skill</code> 渐进加载。
              </div>
              <v-text-field
                v-model="skillForm.name"
                label="技能名称"
                density="comfortable"
                variant="outlined"
                class="mb-2"
              />
              <v-text-field
                v-model="skillForm.trigger"
                label="触发词（逗号分隔，如：发说说,写说说）"
                density="comfortable"
                variant="outlined"
                class="mb-2"
              />
              <v-textarea
                v-model="skillForm.prompt"
                label="技能执行指令 / Prompt"
                rows="3"
                density="comfortable"
                variant="outlined"
                class="mb-3"
              />
              <v-btn
                color="primary"
                block
                :loading="addingSkill"
                :disabled="!skillForm.name.trim() || !skillForm.prompt.trim()"
                @click="addSkill"
              >
                创建技能
              </v-btn>
            </v-card>
          </v-col>
        </v-row>
      </v-tabs-window-item>

      <!-- Plugins -->
      <v-tabs-window-item value="plugins">
        <v-row>
          <v-col v-for="p in plugins" :key="p.name" cols="12" md="6" lg="4">
            <v-card rounded="lg" class="h-100 d-flex flex-column">
              <v-card-title class="d-flex align-center justify-space-between">
                <span>{{ p.name }}</span>
                <v-chip
                  size="x-small"
                  :color="p.running ? 'success' : 'secondary'"
                  variant="tonal"
                >
                  {{ p.running ? '运行中' : '已停止' }}
                </v-chip>
              </v-card-title>
              <v-card-subtitle>v{{ p.version || '0.1.0' }}</v-card-subtitle>
              <v-card-text class="flex-grow-1 text-body-2">
                {{ p.description || '（无描述）' }}
              </v-card-text>
              <v-divider />
              <v-card-actions>
                <v-btn
                  v-if="p.name === 'voice_tts'"
                  color="primary"
                  variant="flat"
                  size="small"
                  prepend-icon="mdi-account-voice"
                  @click="ttsDialog = true"
                >
                  专属音色 / 试听
                </v-btn>
                <v-btn
                  v-if="p.name === 'wechat_chatlog'"
                  color="success"
                  variant="flat"
                  size="small"
                  prepend-icon="mdi-wechat"
                  @click="wechatDialog = true"
                >
                  微信问答控制台 / 配置
                </v-btn>
                <v-spacer />
                <v-btn
                  v-if="!p.running"
                  color="primary"
                  variant="tonal"
                  size="small"
                  prepend-icon="mdi-play"
                  :loading="busyItem === `plugin:${p.name}`"
                  @click="startPlugin(p.name)"
                >
                  启动
                </v-btn>
                <v-btn
                  v-else
                  color="error"
                  variant="tonal"
                  size="small"
                  prepend-icon="mdi-stop"
                  :loading="busyItem === `plugin:${p.name}`"
                  @click="stopPlugin(p.name)"
                >
                  停止
                </v-btn>
              </v-card-actions>
            </v-card>
          </v-col>
          <v-col v-if="!plugins.length" cols="12">
            <v-card rounded="lg" class="pa-8 text-center text-medium-emphasis">
              暂无插件（在 <code>plugins/</code> 或 <code>data/plugins/</code> 下放置 <code>manifest.yaml</code> + <code>main.py</code> 即可自动加载）
            </v-card>
          </v-col>
        </v-row>
      </v-tabs-window-item>
    </v-tabs-window>

    <!-- Edit Skill Dialog -->
    <v-dialog v-model="skillDialog" max-width="520">
      <v-card class="pa-4" rounded="lg">
        <v-card-title>编辑技能</v-card-title>
        <v-card-text>
          <v-text-field
            v-model="editSkillForm.name"
            label="技能名称"
            density="comfortable"
            variant="outlined"
            class="mb-2"
          />
          <v-text-field
            v-model="editSkillForm.trigger"
            label="触发词（逗号分隔）"
            density="comfortable"
            variant="outlined"
            class="mb-2"
          />
          <v-textarea
            v-model="editSkillForm.prompt"
            label="技能执行指令 / Prompt"
            rows="4"
            variant="outlined"
          />
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn variant="text" @click="skillDialog = false">取消</v-btn>
          <v-btn
            color="primary"
            variant="flat"
            :loading="savingSkill"
            :disabled="!editSkillForm.name.trim() || !editSkillForm.prompt.trim()"
            @click="saveSkill"
          >
            保存
          </v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>

    <!-- Voice TTS Plugin Console Dialog -->
    <v-dialog v-model="ttsDialog" max-width="1020" scrollable>
      <VoiceTtsPanel @close="ttsDialog = false" />
    </v-dialog>

    <!-- WeChat Chatlog Plugin Console Dialog -->
    <v-dialog v-model="wechatDialog" max-width="1120" scrollable>
      <WechatPluginPanel @close="wechatDialog = false" />
    </v-dialog>

    <ConfirmDialog ref="confirmRef" />
  </v-container>
</template>

<script setup>
import { computed, onMounted, ref, shallowRef } from 'vue'
import api from '../api'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import PageHeader from '../components/PageHeader.vue'
import VoiceTtsPanel from '../components/VoiceTtsPanel.vue'
import WechatPluginPanel from '../components/WechatPluginPanel.vue'
import { useAppStore } from '../stores/app'
import { useToastStore } from '../stores/toast'
import { parseEnvText } from '../utils/format'

const toast = useToastStore()
const app = useAppStore()
const confirmRef = ref(null)

const tab = ref('plugins')
const loading = ref(false)
const busyItem = ref('')
const addingMcp = ref(false)
const addingSkill = ref(false)
const savingSkill = ref(false)
const reloadingSkills = ref(false)
const skillQuery = ref('')
const skillDialog = ref(false)
const ttsDialog = ref(false)
const wechatDialog = ref(false)

const mcpServers = shallowRef([])
const skills = shallowRef([])
const plugins = shallowRef([])

const transportItems = [
  { title: 'stdio（本地子进程命令）', value: 'stdio' },
  { title: 'streamable_http（HTTP 流式 MCP）', value: 'streamable_http' },
  { title: 'sse（HTTP SSE MCP）', value: 'sse' },
]

function createEmptyMcpForm() {
  return {
    name: '',
    transport: 'stdio',
    url: '',
    command: '',
    argsStr: '',
    envStr: '',
    groupsStr: '',
  }
}

const mcpForm = ref(createEmptyMcpForm())
const skillForm = ref({ name: '', trigger: '', prompt: '' })
const editSkillForm = ref({ id: '', name: '', trigger: '', prompt: '' })

const canSubmitMcp = computed(() => {
  if (!mcpForm.value.name.trim()) return false
  if (mcpForm.value.transport === 'stdio') {
    return Boolean(mcpForm.value.command.trim())
  }
  return Boolean(mcpForm.value.url.trim())
})

const filteredSkills = computed(() => {
  const q = (skillQuery.value || '').trim().toLowerCase()
  if (!q) return skills.value
  return skills.value.filter(
    (s) =>
      (s.name || '').toLowerCase().includes(q) ||
      (s.display_name || '').toLowerCase().includes(q) ||
      (s.description || '').toLowerCase().includes(q) ||
      (s.prompt || '').toLowerCase().includes(q) ||
      (s.trigger || []).some((t) => t.toLowerCase().includes(q)),
  )
})

async function loadMcp() {
  mcpServers.value = (await api.get('/mcp')).data.servers || []
}
async function loadSkills() {
  skills.value = (await api.get('/skills')).data.skills || []
}
async function loadPlugins() {
  plugins.value = (await api.get('/plugins')).data.plugins || []
}

async function loadAll() {
  loading.value = true
  try {
    await Promise.all([loadMcp(), loadSkills(), loadPlugins()])
  } finally {
    loading.value = false
  }
}

async function reloadSkillDirs() {
  reloadingSkills.value = true
  try {
    const { data } = await api.post('/skills/reload')
    skills.value = data.skills || []
    toast.success(`已重新扫描并加载 ${data.loaded || 0} 个 SKILL.md 技能`)
    await app.fetchStatus()
  } finally {
    reloadingSkills.value = false
  }
}

async function addMcp() {
  addingMcp.value = true
  try {
    const groups = mcpForm.value.groupsStr
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
    const payload = {
      name: mcpForm.value.name.trim(),
      transport: mcpForm.value.transport,
      groups,
    }
    if (mcpForm.value.transport === 'stdio') {
      payload.command = mcpForm.value.command.trim()
      payload.args = mcpForm.value.argsStr
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)
      payload.env = parseEnvText(mcpForm.value.envStr)
    } else {
      payload.url = mcpForm.value.url.trim()
    }
    const { data } = await api.post('/mcp', payload)
    if (data.error) {
      toast.warning(`已保存配置，但热连接失败：${data.error}`)
    } else {
      toast.success(`MCP ${payload.name} 已连接（${data.tools || 0} 个工具）`)
    }
    mcpForm.value = createEmptyMcpForm()
    await loadMcp()
    await app.fetchStatus()
  } finally {
    addingMcp.value = false
  }
}

async function startMcp(name) {
  busyItem.value = `mcp:${name}`
  try {
    await api.post(`/mcp/${encodeURIComponent(name)}/start`)
    toast.success(`MCP ${name} 已连接`)
    await loadMcp()
    await app.fetchStatus()
  } finally {
    busyItem.value = ''
  }
}

async function stopMcp(name) {
  busyItem.value = `mcp:${name}`
  try {
    await api.post(`/mcp/${encodeURIComponent(name)}/stop`)
    toast.info(`MCP ${name} 已断开并卸载工具`)
    await loadMcp()
    await app.fetchStatus()
  } finally {
    busyItem.value = ''
  }
}

async function deleteMcp(name) {
  const ok = await confirmRef.value.ask({
    title: '删除 MCP 服务器',
    message: `确定断开并删除 MCP 配置「${name}」吗？`,
    confirmText: '删除',
  })
  if (!ok) return
  await api.delete(`/mcp/${encodeURIComponent(name)}`)
  toast.success(`已删除 MCP ${name}`)
  await loadMcp()
  await app.fetchStatus()
}

async function addSkill() {
  addingSkill.value = true
  try {
    await api.post('/skills', skillForm.value)
    toast.success('技能已创建')
    skillForm.value = { name: '', trigger: '', prompt: '' }
    await loadSkills()
    await app.fetchStatus()
  } finally {
    addingSkill.value = false
  }
}

function openEditSkill(s) {
  editSkillForm.value = {
    id: s.id,
    name: s.name || '',
    trigger: (s.trigger || []).join(', '),
    prompt: s.prompt || '',
  }
  skillDialog.value = true
}

async function saveSkill() {
  savingSkill.value = true
  try {
    await api.put(`/skills/${encodeURIComponent(editSkillForm.value.id)}`, {
      name: editSkillForm.value.name,
      trigger: editSkillForm.value.trigger,
      prompt: editSkillForm.value.prompt,
    })
    toast.success('技能已更新')
    skillDialog.value = false
    await loadSkills()
  } finally {
    savingSkill.value = false
  }
}

async function delSkill(skill) {
  const ok = await confirmRef.value.ask({
    title: '删除技能',
    message: `确定删除技能「${skill.name}」吗？`,
    confirmText: '删除',
  })
  if (!ok) return
  await api.delete(`/skills/${encodeURIComponent(skill.id)}`)
  toast.success('技能已删除')
  await loadSkills()
  await app.fetchStatus()
}

async function startPlugin(name) {
  busyItem.value = `plugin:${name}`
  try {
    await api.post(`/plugins/${encodeURIComponent(name)}/start`)
    toast.success(`插件 ${name} 已启动`)
    await loadPlugins()
  } finally {
    busyItem.value = ''
  }
}

async function stopPlugin(name) {
  busyItem.value = `plugin:${name}`
  try {
    await api.post(`/plugins/${encodeURIComponent(name)}/stop`)
    toast.info(`插件 ${name} 已停止`)
    await loadPlugins()
  } finally {
    busyItem.value = ''
  }
}

onMounted(loadAll)
</script>
