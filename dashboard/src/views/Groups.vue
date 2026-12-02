<template>
  <v-container fluid class="pa-4 pa-md-6">
    <PageHeader
      title="群聊与会话策略"
      subtitle="控制各 QQ 群的触发方式（仅 @ 机器人回复 / 全量消息回复）"
      icon="mdi-account-group-outline"
      show-refresh
      :loading="loading"
      @refresh="load"
    />

    <v-card rounded="lg" class="pa-4 mb-4">
      <v-card-title class="px-0 pt-0 text-subtitle-1">新增 / 更新群策略</v-card-title>
      <div class="d-flex flex-wrap ga-3 align-center">
        <v-text-field
          v-model="form.group_id"
          label="QQ 群号"
          density="comfortable"
          variant="outlined"
          hide-details
          style="min-width: 220px; max-width: 300px"
        />
        <v-select
          v-model="form.reply_mode"
          :items="modeItems"
          label="回复模式"
          density="comfortable"
          variant="outlined"
          hide-details
          style="min-width: 220px; max-width: 280px"
        />
        <v-btn
          color="primary"
          height="46"
          prepend-icon="mdi-content-save-outline"
          :loading="saving"
          :disabled="!form.group_id.trim()"
          @click="save"
        >
          保存策略
        </v-btn>
      </div>
    </v-card>

    <v-card rounded="lg">
      <v-list density="comfortable">
        <v-list-item v-for="(cfg, gid) in groups" :key="gid">
          <template #title>
            <span class="font-weight-medium">群 {{ gid }}</span>
            <v-chip
              size="x-small"
              :color="cfg.reply_mode === 'all' ? 'warning' : 'primary'"
              variant="tonal"
              class="ml-2"
            >
              {{ cfg.reply_mode === 'all' ? '全量消息回复' : '仅 @ 时回复' }}
            </v-chip>
          </template>
          <template #subtitle>
            默认策略为「仅 @ 时回复 (mention_only)」
          </template>
          <template #append>
            <v-btn
              size="small"
              variant="tonal"
              class="mr-2"
              @click="toggleMode(gid, cfg.reply_mode)"
            >
              切换为{{ cfg.reply_mode === 'all' ? '仅 @ 回复' : '全量回复' }}
            </v-btn>
            <v-btn
              icon="mdi-delete-outline"
              size="small"
              variant="text"
              color="error"
              @click="remove(gid)"
            />
          </template>
        </v-list-item>
        <v-list-item
          v-if="!Object.keys(groups).length"
          title="（暂无自定义群策略，所有群默认仅在 @ 机器人时回复）"
        />
      </v-list>
    </v-card>

    <ConfirmDialog ref="confirmRef" />
  </v-container>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import api from '../api'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import PageHeader from '../components/PageHeader.vue'
import { useToastStore } from '../stores/toast'

const toast = useToastStore()
const confirmRef = ref(null)

const groups = ref({})
const loading = ref(false)
const saving = ref(false)
const form = ref({ group_id: '', reply_mode: 'mention_only' })

const modeItems = [
  { title: '仅 @ 时回复 (mention_only)', value: 'mention_only' },
  { title: '全量消息回复 (all)', value: 'all' },
]

async function load() {
  loading.value = true
  try {
    const { data } = await api.get('/groups')
    groups.value = data.groups || {}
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
      reply_mode: form.value.reply_mode,
    })
    toast.success(`群 ${gid} 策略已保存`)
    form.value.group_id = ''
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
    title: '恢复默认策略',
    message: `确定移除群 ${gid} 的自定义策略并恢复默认（mention_only）吗？`,
    confirmText: '移除',
  })
  if (!ok) return
  await api.delete(`/groups/${encodeURIComponent(gid)}`)
  toast.success(`群 ${gid} 已恢复默认`)
  await load()
}

onMounted(load)
</script>
