<template>
  <v-container fluid class="pa-4 pa-md-6">
    <PageHeader
      title="对话记录"
      subtitle="按会话查看历史上下文、导出记录或清理会话记忆"
      icon="mdi-message-text-outline"
      show-refresh
      :loading="loadingScopes"
      @refresh="loadScopes"
    />

    <v-row>
      <v-col cols="12" md="4" lg="3">
        <v-card rounded="lg" class="d-flex flex-column" style="height: calc(100vh - 200px); min-height: 420px">
          <div class="pa-3">
            <v-text-field
              v-model="scopeQuery"
              placeholder="搜索会话 scope..."
              prepend-inner-icon="mdi-magnify"
              density="compact"
              variant="outlined"
              hide-details
              clearable
            />
          </div>
          <v-divider />
          <v-list density="compact" nav class="overflow-y-auto flex-grow-1">
            <v-list-item
              v-for="s in filteredScopes"
              :key="s"
              :active="s === activeScope"
              color="primary"
              rounded="lg"
              :title="s"
              :prepend-icon="s.startsWith('group:') ? 'mdi-account-group-outline' : 'mdi-account-outline'"
              @click="selectScope(s)"
            />
            <v-list-item v-if="!filteredScopes.length" title="（暂无会话）" />
          </v-list>
        </v-card>
      </v-col>

      <v-col cols="12" md="8" lg="9">
        <v-card rounded="lg" class="d-flex flex-column" style="height: calc(100vh - 200px); min-height: 420px">
          <v-card-title class="d-flex align-center justify-space-between ga-2">
            <span class="text-subtitle-1 font-weight-bold text-truncate">
              {{ activeScope || '请选择左侧会话' }}
            </span>
            <div class="d-flex ga-2">
              <v-btn
                size="small"
                variant="tonal"
                prepend-icon="mdi-download"
                :disabled="!messages.length"
                @click="exportJson"
              >
                导出 JSON
              </v-btn>
              <v-btn
                size="small"
                color="error"
                variant="tonal"
                prepend-icon="mdi-delete-outline"
                :disabled="!activeScope"
                @click="clearScope"
              >
                清空记忆
              </v-btn>
            </div>
          </v-card-title>
          <v-divider />

          <v-card-text class="overflow-y-auto flex-grow-1 pa-4">
            <div v-if="loadingMsgs" class="text-center py-8">
              <v-progress-circular indeterminate color="primary" />
            </div>

            <div v-else-if="!messages.length" class="text-center text-medium-emphasis py-12">
              {{ activeScope ? '该会话暂无消息记录' : '点击左侧任意会话查看历史记录' }}
            </div>

            <div v-else>
              <div
                v-for="(m, i) in messages"
                :key="i"
                class="mb-3 pa-3 rounded-lg"
                :style="{
                  background:
                    m.role === 'user'
                      ? 'rgba(58, 160, 255, 0.12)'
                      : 'rgba(128, 128, 128, 0.08)',
                }"
              >
                <div class="text-caption font-weight-bold mb-1 text-medium-emphasis">
                  {{ m.role }}
                </div>
                <MarkdownRenderer :content="m.content" />
              </div>
            </div>
          </v-card-text>
        </v-card>
      </v-col>
    </v-row>

    <ConfirmDialog ref="confirmRef" />
  </v-container>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import api from '../api'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import MarkdownRenderer from '../components/MarkdownRenderer.vue'
import PageHeader from '../components/PageHeader.vue'
import { useToastStore } from '../stores/toast'
import { downloadTextFile } from '../utils/format'

const toast = useToastStore()
const confirmRef = ref(null)

const scopes = ref([])
const scopeQuery = ref('')
const activeScope = ref('')
const messages = ref([])
const loadingScopes = ref(false)
const loadingMsgs = ref(false)

const filteredScopes = computed(() => {
  const q = (scopeQuery.value || '').trim().toLowerCase()
  if (!q) return scopes.value
  return scopes.value.filter((s) => s.toLowerCase().includes(q))
})

async function loadScopes() {
  loadingScopes.value = true
  try {
    const { data } = await api.get('/conversations')
    scopes.value = data.scopes || []
    if (!activeScope.value && scopes.value.length) {
      await selectScope(scopes.value[0])
    }
  } finally {
    loadingScopes.value = false
  }
}

async function selectScope(scope) {
  activeScope.value = scope
  loadingMsgs.value = true
  try {
    const { data } = await api.get('/conversations/' + encodeURIComponent(scope))
    messages.value = data.messages || []
  } finally {
    loadingMsgs.value = false
  }
}

async function clearScope() {
  if (!activeScope.value) return
  const ok = await confirmRef.value.ask({
    title: '清空会话记忆',
    message: `确定清空「${activeScope.value}」的所有历史消息吗？`,
    confirmText: '清空',
  })
  if (!ok) return
  await api.delete('/conversations/' + encodeURIComponent(activeScope.value))
  toast.success('已清空会话记录')
  messages.value = []
  activeScope.value = ''
  await loadScopes()
}

function exportJson() {
  const filename = `lumina-${activeScope.value.replace(/[^a-zA-Z0-9_-]/g, '_')}.json`
  downloadTextFile(
    filename,
    JSON.stringify({ scope: activeScope.value, messages: messages.value }, null, 2),
    'application/json;charset=utf-8',
  )
  toast.success('已导出 JSON')
}

onMounted(loadScopes)
</script>
