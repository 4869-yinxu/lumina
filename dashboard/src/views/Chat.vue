<template>
  <v-container fluid class="pa-4 pa-md-6 chat-page">
    <PageHeader
      title="聊天测试"
      subtitle="支持流式输出、Markdown 渲染、代码复制与多会话隔离"
      icon="mdi-chat-processing-outline"
    >
      <template #actions>
        <v-btn color="primary" variant="tonal" prepend-icon="mdi-plus" @click="createSession">
          新建会话
        </v-btn>
        <v-btn
          color="error"
          variant="text"
          prepend-icon="mdi-delete-outline"
          :disabled="!messages.length || sending"
          @click="clearCurrent"
        >
          清空当前
        </v-btn>
      </template>
    </PageHeader>

    <v-row class="chat-layout">
      <v-col cols="12" md="3">
        <v-card rounded="lg" class="h-100">
          <v-card-title class="text-subtitle-1 font-weight-bold">会话列表</v-card-title>
          <v-divider />
          <v-list density="compact" nav>
            <v-list-item
              v-for="s in sessions"
              :key="s.id"
              :active="s.id === activeSessionId"
              color="primary"
              rounded="lg"
              prepend-icon="mdi-message-outline"
              :title="s.title"
              :subtitle="`scope: web:${s.id}`"
              @click="selectSession(s.id)"
            >
              <template #append>
                <v-btn
                  v-if="sessions.length > 1"
                  icon="mdi-close"
                  size="x-small"
                  variant="text"
                  @click.stop="removeSession(s.id)"
                />
              </template>
            </v-list-item>
          </v-list>
        </v-card>
      </v-col>

      <v-col cols="12" md="9">
        <v-card rounded="lg" class="d-flex flex-column chat-card">
          <div ref="box" class="chat-messages pa-4 overflow-y-auto flex-grow-1">
            <div v-if="loadingHistory" class="d-flex justify-center py-8">
              <v-progress-circular indeterminate color="primary" />
            </div>

            <div
              v-else-if="!messages.length"
              class="d-flex flex-column align-center justify-center text-medium-emphasis h-100 py-12"
            >
              <v-icon size="48" class="mb-2" color="primary">mdi-fish</v-icon>
              <div class="text-subtitle-1">向 Lumina 发送第一条消息</div>
              <div class="text-caption mt-1">Enter 发送，Shift + Enter 换行</div>
            </div>

            <div
              v-for="(m, idx) in messages"
              :key="idx"
              class="d-flex mb-4"
              :class="m.role === 'user' ? 'justify-end' : 'justify-start'"
            >
              <div
                class="chat-bubble pa-3 rounded-lg"
                :class="m.role === 'user' ? 'bubble-user' : 'bubble-bot'"
              >
                <div class="d-flex align-center justify-space-between ga-3 mb-1 text-caption opacity-80">
                  <span class="font-weight-bold">{{ m.role === 'user' ? '我' : 'Lumina' }}</span>
                  <div class="d-flex align-center ga-2">
                    <span v-if="m.latency_ms">{{ m.latency_ms }}ms</span>
                    <v-btn
                      icon="mdi-content-copy"
                      size="x-small"
                      variant="text"
                      density="compact"
                      title="复制全文"
                      @click="copyText(m.content)"
                    />
                  </div>
                </div>

                <div v-if="m.role === 'user'" class="user-text">{{ m.content }}</div>
                <template v-else>
                  <div v-if="m.status && !m.content" class="d-flex align-center ga-2 text-body-2">
                    <v-progress-circular indeterminate size="16" width="2" color="primary" />
                    <span>{{ m.status }}</span>
                  </div>
                  <MarkdownRenderer v-else :content="m.content" />
                </template>
              </div>
            </div>
          </div>

          <v-divider />
          <div class="pa-3 d-flex align-end ga-2">
            <v-textarea
              v-model="input"
              label="输入消息..."
              variant="outlined"
              density="comfortable"
              rows="1"
              max-rows="5"
              auto-grow
              hide-details
              :disabled="sending"
              @keydown.enter.exact.prevent="send"
            />
            <v-btn
              color="primary"
              height="48"
              prepend-icon="mdi-send"
              :loading="sending"
              :disabled="!input.trim() || sending"
              @click="send"
            >
              发送
            </v-btn>
          </div>
        </v-card>
      </v-col>
    </v-row>

    <ConfirmDialog ref="confirmRef" />
  </v-container>
</template>

<script setup>
import { nextTick, onMounted, ref } from 'vue'
import api from '../api'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import MarkdownRenderer from '../components/MarkdownRenderer.vue'
import PageHeader from '../components/PageHeader.vue'
import { useAuthStore } from '../stores/auth'
import { useToastStore } from '../stores/toast'

const SESSIONS_KEY = 'lumina_web_sessions'
const auth = useAuthStore()
const toast = useToastStore()
const confirmRef = ref(null)
const box = ref(null)

const savedSessions = JSON.parse(localStorage.getItem(SESSIONS_KEY) || 'null')
const sessions = ref(
  Array.isArray(savedSessions) && savedSessions.length
    ? savedSessions
    : [{ id: 0, title: '默认测试会话' }],
)
const activeSessionId = ref(sessions.value[0].id)
const messages = ref([])
const input = ref('')
const sending = ref(false)
const loadingHistory = ref(false)

function persistSessions() {
  localStorage.setItem(SESSIONS_KEY, JSON.stringify(sessions.value))
}

async function scrollToBottom() {
  await nextTick()
  if (box.value) {
    box.value.scrollTop = box.value.scrollHeight
  }
}

async function loadHistory(sid) {
  loadingHistory.value = true
  try {
    const { data } = await api.get(`/conversations/${encodeURIComponent(`web:${sid}`)}`)
    messages.value = (data.messages || []).map((m) => ({
      role: m.role === 'user' ? 'user' : 'assistant',
      content: m.content,
    }))
    await scrollToBottom()
  } finally {
    loadingHistory.value = false
  }
}

function createSession() {
  const id = Math.floor(Date.now() / 1000) % 1000000
  sessions.value.unshift({ id, title: `会话 #${sessions.value.length + 1}` })
  persistSessions()
  selectSession(id)
}

function selectSession(id) {
  activeSessionId.value = id
  loadHistory(id)
}

async function removeSession(id) {
  const ok = await confirmRef.value.ask({
    title: '删除会话',
    message: `确定移除会话 web:${id} 并清空其服务端记录吗？`,
    confirmText: '删除',
  })
  if (!ok) return
  await api.delete(`/conversations/${encodeURIComponent(`web:${id}`)}`)
  sessions.value = sessions.value.filter((s) => s.id !== id)
  persistSessions()
  if (activeSessionId.value === id) {
    activeSessionId.value = sessions.value[0].id
    await loadHistory(activeSessionId.value)
  }
  toast.success('会话已删除')
}

async function clearCurrent() {
  const ok = await confirmRef.value.ask({
    title: '清空当前对话',
    message: '清空后无法恢复该会话的上下文记录，确认继续？',
    confirmText: '清空',
  })
  if (!ok) return
  await api.delete(`/conversations/${encodeURIComponent(`web:${activeSessionId.value}`)}`)
  messages.value = []
  toast.success('已清空对话')
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text || '')
    toast.success('已复制')
  } catch {
    toast.error('复制失败')
  }
}

async function send() {
  const text = input.value.trim()
  if (!text || sending.value) return
  input.value = ''
  messages.value.push({ role: 'user', content: text })
  const botMsg = { role: 'assistant', content: '', status: '正在连接...', latency_ms: 0 }
  messages.value.push(botMsg)
  const botIdx = messages.value.length - 1
  sending.value = true
  await scrollToBottom()

  try {
    const headers = { 'Content-Type': 'application/json' }
    if (auth.token) headers.Authorization = `Bearer ${auth.token}`

    const res = await fetch('/api/chat/stream', {
      method: 'POST',
      headers,
      body: JSON.stringify({ message: text, session_id: activeSessionId.value }),
    })

    if (res.status === 401) {
      auth.logout()
      window.location.href = '/login'
      return
    }

    if (!res.ok || !res.body) {
      throw new Error(`HTTP ${res.status}`)
    }

    const reader = res.body.getReader()
    const decoder = new TextDecoder('utf-8')
    let buffer = ''

    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n\n')
      buffer = lines.pop() || ''

      for (const chunk of lines) {
        const line = chunk.trim()
        if (!line.startsWith('data:')) continue
        const payload = JSON.parse(line.slice(5).trim())
        if (payload.type === 'status') {
          messages.value[botIdx].status = payload.message
        } else if (payload.type === 'delta') {
          messages.value[botIdx].content += payload.delta
          await scrollToBottom()
        } else if (payload.type === 'done') {
          messages.value[botIdx].content = payload.reply || messages.value[botIdx].content || '（无回复）'
          messages.value[botIdx].latency_ms = payload.latency_ms
          messages.value[botIdx].status = ''
        }
      }
    }
  } catch (e) {
    // Fallback to standard /api/chat if streaming fails
    try {
      const { data } = await api.post('/chat', {
        message: text,
        session_id: activeSessionId.value,
      })
      messages.value[botIdx].content = data.reply || '（无回复）'
      messages.value[botIdx].latency_ms = data.latency_ms
      messages.value[botIdx].status = ''
    } catch {
      messages.value[botIdx].content = `请求失败：${e.message}`
      messages.value[botIdx].status = ''
    }
  } finally {
    sending.value = false
    await scrollToBottom()
  }
}

onMounted(() => loadHistory(activeSessionId.value))
</script>

<style scoped>
.chat-card {
  height: calc(100vh - 190px);
  min-height: 460px;
}
.chat-bubble {
  max-width: 82%;
  border: 1px solid rgba(128, 128, 128, 0.2);
}
.bubble-user {
  background: rgba(58, 160, 255, 0.16);
}
.bubble-bot {
  background: rgba(128, 128, 128, 0.08);
}
.user-text {
  white-space: pre-wrap;
  word-break: break-word;
  line-height: 1.55;
}
</style>
