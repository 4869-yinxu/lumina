<template>
  <v-container fluid class="pa-4 pa-md-6">
    <PageHeader
      title="知识库"
      subtitle="按命名空间管理记忆条目，支持文本分段导入与关键词检索测试"
      icon="mdi-database-search-outline"
      show-refresh
      :loading="loading"
      @refresh="load"
    />

    <v-row>
      <v-col cols="12" lg="5">
        <v-card rounded="lg" class="pa-4 mb-4">
          <v-card-title class="px-0 pt-0">添加知识条目</v-card-title>
          <v-text-field
            v-model="ns"
            label="命名空间（如 manual / user:123）"
            density="comfortable"
            variant="outlined"
            class="mb-2"
          />
          <v-textarea
            v-model="text"
            label="知识内容"
            rows="4"
            variant="outlined"
            class="mb-3"
          />
          <div class="d-flex flex-wrap ga-2">
            <v-btn
              color="primary"
              prepend-icon="mdi-plus"
              :loading="adding"
              :disabled="!text.trim()"
              @click="add"
            >
              添加条目
            </v-btn>
            <v-btn
              variant="tonal"
              prepend-icon="mdi-file-upload-outline"
              :loading="uploading"
              @click="fileInput.click()"
            >
              导入 TXT / MD 文件
            </v-btn>
            <input
              ref="fileInput"
              type="file"
              accept=".txt,.md,.markdown"
              class="d-none"
              @change="onFileSelect"
            />
          </div>
        </v-card>
      </v-col>

      <v-col cols="12" lg="7">
        <v-card rounded="lg">
          <div class="pa-4 d-flex flex-wrap ga-2 align-center">
            <v-select
              v-model="filterNs"
              :items="namespaceOptions"
              label="命名空间筛选"
              density="compact"
              variant="outlined"
              hide-details
              style="min-width: 160px; max-width: 220px"
              @update:model-value="load"
            />
            <v-text-field
              v-model="searchQuery"
              placeholder="检索测试关键词..."
              prepend-inner-icon="mdi-magnify"
              density="compact"
              variant="outlined"
              hide-details
              clearable
              class="flex-grow-1"
              @keyup.enter="load"
              @click:clear="load"
            />
            <v-btn color="primary" variant="tonal" @click="load">检索</v-btn>
          </div>
          <v-divider />

          <v-list density="comfortable">
            <v-list-item v-for="d in docs" :key="d.id">
              <template #title>
                <v-chip size="x-small" color="primary" variant="tonal" class="mr-2">
                  {{ d.namespace }}
                </v-chip>
                <span class="text-caption text-medium-emphasis">#{{ d.id }}</span>
              </template>
              <template #subtitle>
                <div class="mt-1" style="white-space: pre-wrap">{{ d.text }}</div>
              </template>
              <template #append>
                <v-btn
                  icon="mdi-pencil-outline"
                  size="small"
                  variant="text"
                  @click="openEdit(d)"
                />
                <v-btn
                  icon="mdi-delete-outline"
                  size="small"
                  variant="text"
                  color="error"
                  @click="del(d)"
                />
              </template>
            </v-list-item>
            <v-list-item v-if="!docs.length" title="（无匹配知识库条目）" />
          </v-list>
        </v-card>
      </v-col>
    </v-row>

    <v-dialog v-model="editDialog" max-width="520">
      <v-card class="pa-4" rounded="lg">
        <v-card-title>编辑知识条目 #{{ editForm.id }}</v-card-title>
        <v-card-text>
          <v-text-field
            v-model="editForm.namespace"
            label="命名空间"
            density="comfortable"
            variant="outlined"
            class="mb-2"
          />
          <v-textarea v-model="editForm.text" label="内容" rows="5" variant="outlined" />
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn variant="text" @click="editDialog = false">取消</v-btn>
          <v-btn
            color="primary"
            variant="flat"
            :loading="savingEdit"
            :disabled="!editForm.text.trim()"
            @click="saveEdit"
          >
            保存
          </v-btn>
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
import { useToastStore } from '../stores/toast'

const toast = useToastStore()
const confirmRef = ref(null)
const fileInput = ref(null)

const docs = ref([])
const allNamespaces = ref(new Set())
const ns = ref('manual')
const text = ref('')
const filterNs = ref('')
const searchQuery = ref('')
const loading = ref(false)
const adding = ref(false)
const uploading = ref(false)
const editDialog = ref(false)
const savingEdit = ref(false)
const editForm = ref({ id: 0, namespace: '', text: '' })

const namespaceOptions = computed(() => [
  { title: '全部命名空间', value: '' },
  ...[...allNamespaces.value].sort().map((n) => ({ title: n, value: n })),
])

async function load() {
  loading.value = true
  try {
    const params = {}
    if (filterNs.value) params.namespace = filterNs.value
    if (searchQuery.value?.trim()) params.q = searchQuery.value.trim()
    const { data } = await api.get('/kb', { params })
    docs.value = data.docs || []
    if (!params.namespace && !params.q) {
      allNamespaces.value = new Set(docs.value.map((d) => d.namespace).filter(Boolean))
    }
  } finally {
    loading.value = false
  }
}

async function add() {
  if (!text.value.trim()) return
  adding.value = true
  try {
    await api.post('/kb', { text: text.value.trim(), namespace: ns.value.trim() || 'manual' })
    text.value = ''
    toast.success('已写入知识库')
    await load()
  } finally {
    adding.value = false
  }
}

async function onFileSelect(e) {
  const file = e.target.files?.[0]
  e.target.value = ''
  if (!file) return
  uploading.value = true
  try {
    const raw = await file.text()
    const chunks = raw
      .split(/\n{2,}/)
      .map((s) => s.trim())
      .filter((s) => s.length >= 4)
    if (!chunks.length) {
      toast.warning('文件内容为空')
      return
    }
    const targetNs = ns.value.trim() || 'manual'
    for (const chunk of chunks) {
      await api.post('/kb', { text: chunk, namespace: targetNs })
    }
    toast.success(`已导入 ${chunks.length} 个段落到 ${targetNs}`)
    await load()
  } finally {
    uploading.value = false
  }
}

function openEdit(doc) {
  editForm.value = { id: doc.id, namespace: doc.namespace, text: doc.text }
  editDialog.value = true
}

async function saveEdit() {
  savingEdit.value = true
  try {
    await api.put(`/kb/${editForm.value.id}`, {
      namespace: editForm.value.namespace.trim() || 'manual',
      text: editForm.value.text.trim(),
    })
    toast.success('知识条目已更新')
    editDialog.value = false
    await load()
  } finally {
    savingEdit.value = false
  }
}

async function del(doc) {
  const ok = await confirmRef.value.ask({
    title: '删除知识条目',
    message: `确定删除 #${doc.id}（${doc.namespace}）吗？`,
    confirmText: '删除',
  })
  if (!ok) return
  await api.delete('/kb/' + doc.id)
  toast.success('已删除')
  await load()
}

onMounted(load)
</script>
