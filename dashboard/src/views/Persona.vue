<template>
  <v-container fluid class="pa-4 pa-md-6">
    <PageHeader
      title="人设管理"
      subtitle="管理 Bot 人格提示词，并支持按全局 / 群聊 / 用户维度绑定"
      icon="mdi-account-heart-outline"
      show-refresh
      :loading="loading"
      @refresh="load"
    >
      <template #actions>
        <v-btn color="primary" prepend-icon="mdi-plus" @click="openAdd">新建人设</v-btn>
      </template>
    </PageHeader>

    <v-row>
      <v-col cols="12" lg="8">
        <v-row>
          <v-col v-for="p in personas" :key="p.id" cols="12" md="6">
            <v-card rounded="lg" class="h-100 d-flex flex-column">
              <v-card-title class="d-flex align-center justify-space-between">
                <span class="font-weight-bold">{{ p.name }}</span>
                <v-chip
                  v-if="bindings.global === p.id"
                  size="x-small"
                  color="primary"
                  variant="flat"
                >
                  全局默认
                </v-chip>
              </v-card-title>
              <v-card-subtitle><code>{{ p.id }}</code></v-card-subtitle>
              <v-card-text class="flex-grow-1 text-body-2" style="white-space: pre-wrap">
                {{ p.prompt }}
              </v-card-text>
              <v-divider />
              <v-card-actions>
                <v-btn
                  v-if="bindings.global !== p.id"
                  size="small"
                  variant="text"
                  color="primary"
                  @click="bindGlobal(p)"
                >
                  设为全局
                </v-btn>
                <v-spacer />
                <v-btn icon="mdi-pencil-outline" size="small" variant="text" @click="openEdit(p)" />
                <v-btn
                  icon="mdi-delete-outline"
                  size="small"
                  variant="text"
                  color="error"
                  @click="del(p)"
                />
              </v-card-actions>
            </v-card>
          </v-col>

          <v-col v-if="!personas.length" cols="12">
            <v-card rounded="lg" class="pa-8 text-center text-medium-emphasis">
              暂无人设，点击右上角「新建人设」创建
            </v-card>
          </v-col>
        </v-row>
      </v-col>

      <v-col cols="12" lg="4">
        <v-card rounded="lg" class="pa-4 mb-4">
          <v-card-title class="px-0 pt-0">按群聊 / 用户绑定</v-card-title>
          <v-select
            v-model="bindForm.id"
            :items="personas"
            item-title="name"
            item-value="id"
            label="选择人设"
            density="comfortable"
            variant="outlined"
            class="mb-2"
          />
          <v-select
            v-model="bindForm.scope"
            :items="scopeItems"
            label="作用域"
            density="comfortable"
            variant="outlined"
            class="mb-2"
          />
          <v-text-field
            v-if="bindForm.scope !== 'global'"
            v-model="bindForm.target"
            :label="bindForm.scope === 'group' ? '群号' : 'QQ 号'"
            density="comfortable"
            variant="outlined"
            class="mb-2"
          />
          <v-btn
            color="primary"
            block
            :loading="binding"
            :disabled="!bindForm.id || (bindForm.scope !== 'global' && !bindForm.target.trim())"
            @click="bindCustom"
          >
            应用绑定
          </v-btn>
        </v-card>

        <v-card rounded="lg" class="pa-4">
          <v-card-title class="px-0 pt-0 text-subtitle-1">当前绑定生效表</v-card-title>
          <div class="text-body-2 mb-2">
            <span class="text-medium-emphasis">全局：</span>
            <v-chip size="x-small" color="primary" variant="tonal">
              {{ nameOf(bindings.global) || '未设置' }}
            </v-chip>
          </div>
          <div class="text-body-2 mb-2">
            <div class="text-medium-emphasis mb-1">群聊覆盖：</div>
            <v-chip
              v-for="(pid, gid) in bindings.groups || {}"
              :key="gid"
              size="x-small"
              class="ma-1"
              variant="tonal"
              closable
              @click:close="unbind('group', gid)"
            >
              群 {{ gid }} → {{ nameOf(pid) }}
            </v-chip>
            <span v-if="!Object.keys(bindings.groups || {}).length" class="text-caption text-medium-emphasis">无</span>
          </div>
          <div class="text-body-2">
            <div class="text-medium-emphasis mb-1">用户覆盖：</div>
            <v-chip
              v-for="(pid, uid) in bindings.users || {}"
              :key="uid"
              size="x-small"
              class="ma-1"
              variant="tonal"
              closable
              @click:close="unbind('user', uid)"
            >
              用户 {{ uid }} → {{ nameOf(pid) }}
            </v-chip>
            <span v-if="!Object.keys(bindings.users || {}).length" class="text-caption text-medium-emphasis">无</span>
          </div>
        </v-card>
      </v-col>
    </v-row>

    <v-dialog v-model="dialog" max-width="580">
      <v-card class="pa-4" rounded="lg">
        <v-card-title>{{ editing ? '编辑人设' : '新建人设' }}</v-card-title>
        <v-card-text>
          <v-form ref="formRef" @submit.prevent="save">
            <v-text-field
              v-model="form.name"
              label="人设名称"
              density="comfortable"
              variant="outlined"
              :rules="[requiredRule]"
              class="mb-2"
            />
            <v-textarea
              v-model="form.prompt"
              label="人设描述（性格、说话风格、边界规则）"
              rows="6"
              variant="outlined"
              :rules="[requiredRule]"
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
import { onMounted, ref } from 'vue'
import api from '../api'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import PageHeader from '../components/PageHeader.vue'
import { useAppStore } from '../stores/app'
import { useToastStore } from '../stores/toast'

const toast = useToastStore()
const app = useAppStore()
const confirmRef = ref(null)
const formRef = ref(null)

const personas = ref([])
const bindings = ref({ global: null, groups: {}, users: {} })
const loading = ref(false)
const saving = ref(false)
const binding = ref(false)
const dialog = ref(false)
const editing = ref(false)
const form = ref({ id: '', name: '', prompt: '' })
const bindForm = ref({ id: '', scope: 'group', target: '' })

const scopeItems = [
  { title: '指定群聊', value: 'group' },
  { title: '指定用户', value: 'user' },
  { title: '全局默认', value: 'global' },
]

const requiredRule = (v) => Boolean(String(v || '').trim()) || '不能为空'

function nameOf(pid) {
  if (!pid) return ''
  return personas.value.find((p) => p.id === pid)?.name || pid
}

async function load() {
  loading.value = true
  try {
    const { data } = await api.get('/personas')
    personas.value = data.personas || []
    bindings.value = data.bindings || { global: null, groups: {}, users: {} }
  } finally {
    loading.value = false
  }
}

function openAdd() {
  editing.value = false
  form.value = { id: '', name: '', prompt: '' }
  dialog.value = true
}

function openEdit(p) {
  editing.value = true
  form.value = { id: p.id, name: p.name, prompt: p.prompt }
  dialog.value = true
}

async function save() {
  const { valid } = await formRef.value.validate()
  if (!valid) return
  saving.value = true
  try {
    if (editing.value) {
      await api.put(`/personas/${encodeURIComponent(form.value.id)}`, form.value)
      toast.success('人设已更新')
    } else {
      await api.post('/personas', form.value)
      toast.success('人设已创建')
    }
    dialog.value = false
    await load()
    await app.fetchStatus()
  } finally {
    saving.value = false
  }
}

async function bindGlobal(p) {
  await api.post('/personas/bind', { id: p.id, scope: 'global', target: null })
  toast.success(`已将「${p.name}」设为全局人设`)
  await load()
}

async function bindCustom() {
  binding.value = true
  try {
    await api.post('/personas/bind', {
      id: bindForm.value.id,
      scope: bindForm.value.scope,
      target: bindForm.value.scope === 'global' ? null : bindForm.value.target.trim(),
    })
    toast.success('绑定已生效')
    bindForm.value.target = ''
    await load()
  } finally {
    binding.value = false
  }
}

async function unbind(scope, target) {
  await api.post('/personas/unbind', { scope, target })
  toast.success('已解除绑定')
  await load()
}

async function del(p) {
  const ok = await confirmRef.value.ask({
    title: '删除人设',
    message: `确定删除人设「${p.name}」吗？相关绑定也会一并解除。`,
    confirmText: '删除',
  })
  if (!ok) return
  await api.delete(`/personas/${encodeURIComponent(p.id)}`)
  toast.success('人设已删除')
  await load()
  await app.fetchStatus()
}

onMounted(load)
</script>
