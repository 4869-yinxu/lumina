<template>
  <v-container fluid class="pa-4 pa-md-6">
    <PageHeader
      title="群聊工作区与会话隔离"
      subtitle="按 QQ 群配置触发策略、工作区角色（闲聊群友 / 专业助教）、专属模型路由及允许挂载的 MCP 与技能"
      icon="mdi-account-group-outline"
      show-refresh
      :loading="loading"
      @refresh="load"
    >
      <template #actions>
        <v-btn
          color="primary"
          prepend-icon="mdi-plus"
          @click="openCreateDialog"
        >
          新增 / 配置群工作区
        </v-btn>
      </template>
    </PageHeader>

    <v-row>
      <v-col
        v-for="item in groupList"
        :key="item.group_id"
        cols="12"
        md="6"
        lg="6"
      >
        <v-card rounded="lg" class="h-100 d-flex flex-column">
          <v-card-title class="d-flex flex-wrap align-center ga-2">
            <span class="font-weight-bold">群 {{ item.group_id }}</span>
            <v-chip
              size="x-small"
              :color="item.enabled === false ? 'error' : 'success'"
              variant="tonal"
            >
              {{ item.enabled === false ? '已停用' : '已启用' }}
            </v-chip>
            <v-chip
              size="x-small"
              :color="item.reply_mode === 'all' ? 'warning' : 'primary'"
              variant="tonal"
            >
              {{ item.reply_mode === 'all' ? '全量消息回复' : '仅 @ 时回复' }}
            </v-chip>
            <v-chip
              size="x-small"
              :color="item.style_mode === 'assistant' ? 'indigo' : 'teal'"
              variant="tonal"
            >
              {{ item.style_mode === 'assistant' ? '专业知识助教' : '闲聊群友模式' }}
            </v-chip>
          </v-card-title>

          <v-card-text class="flex-grow-1 text-body-2">
            <div class="mb-2">
              <span class="text-medium-emphasis">模型路由：</span>
              <span class="font-weight-medium">
                {{ item.provider_id || '跟随全局默认' }}
              </span>
              <span
                v-if="item.fallback_providers?.length"
                class="text-caption text-medium-emphasis ml-1"
              >
                （降级兜底：{{ item.fallback_providers.join(' → ') }}）
              </span>
            </div>

            <div class="mb-2">
              <span class="text-medium-emphasis">挂载 MCP：</span>
              <template v-if="Array.isArray(item.enabled_mcp_servers)">
                <v-chip
                  v-for="m in item.enabled_mcp_servers"
                  :key="m"
                  size="x-small"
                  color="deep-purple"
                  variant="tonal"
                  class="mr-1"
                >
                  {{ m }}
                </v-chip>
                <span
                  v-if="!item.enabled_mcp_servers.length"
                  class="text-caption text-medium-emphasis"
                >
                  已禁用全部 MCP
                </span>
              </template>
              <span v-else class="text-caption text-medium-emphasis">
                默认（仅挂载无群限制的全局 MCP）
              </span>
            </div>

            <div class="mb-2">
              <span class="text-medium-emphasis">绑定技能：</span>
              <template v-if="Array.isArray(item.enabled_skills)">
                <v-chip
                  v-for="sk in item.enabled_skills"
                  :key="sk"
                  size="x-small"
                  color="cyan-darken-2"
                  variant="tonal"
                  class="mr-1"
                >
                  {{ sk }}
                </v-chip>
                <span
                  v-if="!item.enabled_skills.length"
                  class="text-caption text-medium-emphasis"
                >
                  不挂载 SKILL.md
                </span>
              </template>
              <span v-else class="text-caption text-medium-emphasis">
                默认（仅加载无专属群限制的通用技能）
              </span>
            </div>

            <div class="text-caption text-medium-emphasis">
              记忆隔离：{{ item.inject_memes ? '注入群梗' : '隔离群梗' }} ·
              {{ item.inject_cross_group_profile ? '共享跨群画像' : '隔离跨群画像' }}
            </div>
          </v-card-text>

          <v-divider />
          <v-card-actions>
            <v-btn
              size="small"
              variant="tonal"
              color="primary"
              prepend-icon="mdi-pencil-outline"
              @click="openEditDialog(item)"
            >
              编辑工作区
            </v-btn>
            <v-btn
              size="small"
              variant="text"
              @click="toggleMode(item.group_id, item.reply_mode)"
            >
              切换为{{ item.reply_mode === 'all' ? '仅 @ 回复' : '全量回复' }}
            </v-btn>
            <v-spacer />
            <v-btn
              icon="mdi-delete-outline"
              size="small"
              variant="text"
              color="error"
              title="恢复默认策略"
              @click="remove(item.group_id)"
            />
          </v-card-actions>
        </v-card>
      </v-col>

      <v-col v-if="!groupList.length" cols="12">
        <v-card rounded="lg" class="pa-8 text-center text-medium-emphasis">
          暂无自定义群工作区（未单独配置的 QQ 群默认处于「仅 @ 时回复 · 闲聊群友模式 · 全局默认模型」）
        </v-card>
      </v-col>
    </v-row>

    <!-- Workspace Editor Dialog -->
    <v-dialog v-model="dialog" max-width="640" scrollable>
      <v-card rounded="lg" class="pa-4">
        <v-card-title>
          {{ isEditing ? `编辑群 ${form.group_id} 工作区` : '新增群组工作区' }}
        </v-card-title>
        <v-card-text>
          <v-row dense>
            <v-col cols="12" sm="8">
              <v-text-field
                v-model="form.group_id"
                label="QQ 群号（如 1139553374）"
                density="comfortable"
                variant="outlined"
                :disabled="isEditing"
              />
            </v-col>
            <v-col cols="12" sm="4" class="d-flex align-center">
              <v-switch
                v-model="form.enabled"
                color="primary"
                label="启用本群响应"
                hide-details
              />
            </v-col>

            <v-col cols="12" sm="6">
              <v-select
                v-model="form.reply_mode"
                :items="modeItems"
                label="回复触发模式"
                density="comfortable"
                variant="outlined"
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-select
                v-model="form.style_mode"
                :items="styleItems"
                label="工作区角色风格"
                density="comfortable"
                variant="outlined"
                @update:model-value="onStyleModeChange"
              />
            </v-col>

            <v-col cols="12" sm="6">
              <v-select
                v-model="form.provider_id"
                :items="chatProviderOptions"
                label="本群优先模型供应商"
                density="comfortable"
                variant="outlined"
                clearable
                placeholder="跟随全局默认"
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-select
                v-model="form.fallback_providers"
                :items="fallbackProviderOptions"
                label="熔断降级兜底供应商"
                density="comfortable"
                variant="outlined"
                multiple
                chips
                closable-chips
              />
            </v-col>

            <v-col cols="12">
              <v-switch
                v-model="form.restrict_mcp"
                color="primary"
                label="为本群显式指定允许挂载的 MCP 服务器白名单"
                density="compact"
                hide-details
                class="mb-2"
              />
              <v-select
                v-if="form.restrict_mcp"
                v-model="form.enabled_mcp_servers"
                :items="mcpNameOptions"
                label="允许在本群使用的 MCP 服务器"
                density="comfortable"
                variant="outlined"
                multiple
                chips
                closable-chips
              />
            </v-col>

            <v-col cols="12">
              <v-switch
                v-model="form.restrict_skills"
                color="primary"
                label="为本群显式指定允许注入的 SKILL.md 技能白名单"
                density="compact"
                hide-details
                class="mb-2"
              />
              <v-select
                v-if="form.restrict_skills"
                v-model="form.enabled_skills"
                :items="skillMdOptions"
                label="允许在本群使用的 SKILL.md 技能"
                density="comfortable"
                variant="outlined"
                multiple
                chips
                closable-chips
              />
            </v-col>

            <v-col cols="12" sm="6">
              <v-switch
                v-model="form.inject_memes"
                color="teal"
                label="注入群梗与黑话库"
                density="compact"
                hide-details
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-switch
                v-model="form.inject_cross_group_profile"
                color="teal"
                label="注入跨群用户画像"
                density="compact"
                hide-details
              />
            </v-col>
          </v-row>
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn variant="text" @click="dialog = false">取消</v-btn>
          <v-btn
            color="primary"
            variant="flat"
            :loading="saving"
            :disabled="!form.group_id.trim()"
            @click="save"
          >
            保存工作区
          </v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>

    <ConfirmDialog ref="confirmRef" />
  </v-container>
</template>

<script setup>
import { computed, onMounted, ref, shallowRef } from 'vue'
import api from '../api'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import PageHeader from '../components/PageHeader.vue'
import { useToastStore } from '../stores/toast'

const toast = useToastStore()
const confirmRef = ref(null)

const groups = shallowRef({})
const providers = shallowRef([])
const mcpServers = shallowRef([])
const skills = shallowRef([])

const loading = ref(false)
const saving = ref(false)
const dialog = ref(false)
const isEditing = ref(false)

function createEmptyForm() {
  return {
    group_id: '',
    enabled: true,
    reply_mode: 'mention_only',
    style_mode: 'casual',
    provider_id: null,
    fallback_providers: [],
    restrict_mcp: false,
    enabled_mcp_servers: [],
    restrict_skills: false,
    enabled_skills: [],
    inject_memes: true,
    inject_cross_group_profile: true,
  }
}

const form = ref(createEmptyForm())

const modeItems = [
  { title: '仅 @ 时回复 (mention_only)', value: 'mention_only' },
  { title: '全量消息回复 (all)', value: 'all' },
]

const styleItems = [
  { title: '闲聊群友模式 (casual)', value: 'casual' },
  { title: '专业知识助教 (assistant)', value: 'assistant' },
]

const groupList = computed(() =>
  Object.entries(groups.value || {}).map(([gid, cfg]) => ({
    ...cfg,
    group_id: cfg.group_id || gid,
  })),
)

const chatProviderOptions = computed(() =>
  (providers.value || [])
    .filter((p) => (p.type || 'chat') !== 'embedding')
    .map((p) => ({
      title: `${p.id} (${p.model || '未指定模型'})`,
      value: p.id,
    })),
)

const fallbackProviderOptions = computed(() =>
  chatProviderOptions.value.filter((opt) => opt.value !== form.value.provider_id),
)

const mcpNameOptions = computed(() =>
  (mcpServers.value || []).map((s) => ({
    title: s.groups?.length ? `${s.name} (专属群: ${s.groups.join(', ')})` : s.name,
    value: s.name,
  })),
)

const skillMdOptions = computed(() =>
  (skills.value || [])
    .filter((s) => s.kind === 'skill_md')
    .map((s) => ({
      title: `${s.name} — ${s.display_name || s.description || ''}`,
      value: s.name,
    })),
)

function onStyleModeChange(mode) {
  const casual = mode !== 'assistant'
  form.value.inject_memes = casual
  form.value.inject_cross_group_profile = casual
}

function openCreateDialog() {
  isEditing.value = false
  form.value = createEmptyForm()
  dialog.value = true
}

function openEditDialog(item) {
  isEditing.value = true
  form.value = {
    group_id: String(item.group_id || ''),
    enabled: item.enabled !== false,
    reply_mode: item.reply_mode || 'mention_only',
    style_mode: item.style_mode || 'casual',
    provider_id: item.provider_id || null,
    fallback_providers: [...(item.fallback_providers || [])],
    restrict_mcp: Array.isArray(item.enabled_mcp_servers),
    enabled_mcp_servers: [...(item.enabled_mcp_servers || [])],
    restrict_skills: Array.isArray(item.enabled_skills),
    enabled_skills: [...(item.enabled_skills || [])],
    inject_memes: item.inject_memes ?? item.style_mode !== 'assistant',
    inject_cross_group_profile:
      item.inject_cross_group_profile ?? item.style_mode !== 'assistant',
  }
  dialog.value = true
}

async function load() {
  loading.value = true
  try {
    const [gRes, pRes, mRes, sRes] = await Promise.all([
      api.get('/groups'),
      api.get('/providers'),
      api.get('/mcp'),
      api.get('/skills'),
    ])
    groups.value = gRes.data.groups || {}
    providers.value = pRes.data.providers || []
    mcpServers.value = mRes.data.servers || []
    skills.value = sRes.data.skills || []
  } finally {
    loading.value = false
  }
}

async function save() {
  const gid = form.value.group_id.trim()
  if (!gid) return
  saving.value = true
  try {
    await api.put(`/groups/${encodeURIComponent(gid)}`, {
      enabled: form.value.enabled,
      reply_mode: form.value.reply_mode,
      style_mode: form.value.style_mode,
      provider_id: form.value.provider_id || null,
      fallback_providers: form.value.fallback_providers || [],
      enabled_mcp_servers: form.value.restrict_mcp
        ? form.value.enabled_mcp_servers
        : null,
      enabled_skills: form.value.restrict_skills ? form.value.enabled_skills : null,
      inject_memes: form.value.inject_memes,
      inject_cross_group_profile: form.value.inject_cross_group_profile,
    })
    toast.success(`群 ${gid} 工作区配置已保存`)
    dialog.value = false
    await load()
  } finally {
    saving.value = false
  }
}

async function toggleMode(gid, currentMode) {
  const next = currentMode === 'all' ? 'mention_only' : 'all'
  await api.put(`/groups/${encodeURIComponent(gid)}`, { reply_mode: next })
  toast.success(`群 ${gid} 已切换为 ${next}`)
  await load()
}

async function remove(gid) {
  const ok = await confirmRef.value.ask({
    title: '恢复默认工作区',
    message: `确定移除群 ${gid} 的自定义工作区并恢复全局默认策略吗？`,
    confirmText: '移除',
  })
  if (!ok) return
  await api.delete(`/groups/${encodeURIComponent(gid)}`)
  toast.success(`群 ${gid} 已恢复默认`)
  await load()
}

onMounted(load)
</script>
