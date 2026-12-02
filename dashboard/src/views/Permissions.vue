<template>
  <v-container fluid class="pa-4 pa-md-6">
    <PageHeader
      title="权限与访问控制"
      subtitle="分级授权（developer 独占授权工具）、群/用户细粒度工具 ACL 与操作审计日志"
      icon="mdi-shield-account-outline"
      show-refresh
      :loading="loading"
      @refresh="load"
    />

    <v-tabs v-model="tab" color="primary" class="mb-4">
      <v-tab value="roles" prepend-icon="mdi-account-key-outline">角色分级</v-tab>
      <v-tab value="acl" prepend-icon="mdi-tune-variant">细粒度工具 ACL</v-tab>
      <v-tab value="audit" prepend-icon="mdi-history">审计日志 ({{ auditLog.length }})</v-tab>
    </v-tabs>

    <v-tabs-window v-model="tab">
      <!-- 角色分级 -->
      <v-tabs-window-item value="roles">
        <v-card rounded="lg" class="mb-4 pa-4">
          <v-card-title class="px-0 pt-0 text-subtitle-1">授予用户权限</v-card-title>
          <div class="d-flex flex-wrap ga-3 align-center">
            <v-text-field
              v-model="form.user_id"
              label="QQ 号"
              density="comfortable"
              variant="outlined"
              hide-details
              style="min-width: 220px; max-width: 300px"
              @keyup.enter="grant"
            />
            <v-select
              v-model="form.level"
              :items="levelOptions"
              label="权限级别"
              density="comfortable"
              variant="outlined"
              hide-details
              style="min-width: 180px; max-width: 240px"
            />
            <v-btn
              color="primary"
              height="46"
              prepend-icon="mdi-shield-plus-outline"
              :loading="saving"
              :disabled="!form.user_id.trim()"
              @click="grant"
            >
              授予权限
            </v-btn>
          </div>
        </v-card>

        <v-row>
          <v-col v-for="lv in levels" :key="lv.key" cols="12" md="4">
            <v-card rounded="lg" class="h-100">
              <v-card-title class="d-flex align-center justify-space-between">
                <span>{{ lv.title }}</span>
                <v-chip size="x-small" :color="lv.color" variant="tonal">
                  {{ (perms[lv.key] || []).length }} 人
                </v-chip>
              </v-card-title>
              <v-card-subtitle>{{ lv.desc }}</v-card-subtitle>
              <v-divider class="mt-2" />
              <v-card-text>
                <div class="d-flex flex-wrap ga-2">
                  <v-chip
                    v-for="u in perms[lv.key] || []"
                    :key="u"
                    :color="lv.color"
                    variant="tonal"
                    closable
                    @click:close="revoke(u, lv.title)"
                  >
                    {{ u }}
                  </v-chip>
                </div>
                <div v-if="!(perms[lv.key] || []).length" class="text-body-2 text-medium-emphasis">
                  （暂无成员）
                </div>
              </v-card-text>
            </v-card>
          </v-col>
        </v-row>
      </v-tabs-window-item>

      <!-- 细粒度工具 ACL -->
      <v-tabs-window-item value="acl">
        <v-row>
          <!-- 群聊工具策略 -->
          <v-col cols="12" lg="6">
            <v-card rounded="lg" class="pa-4 mb-4">
              <v-card-title class="px-0 pt-0">群聊工具策略 (Group ACL)</v-card-title>
              <v-text-field
                v-model="groupForm.group_id"
                label="QQ 群号"
                density="comfortable"
                variant="outlined"
                class="mb-2"
              />
              <v-combobox
                v-model="groupForm.disabled_tools"
                :items="allToolNames"
                label="该群禁用工具（对非 developer 生效）"
                multiple
                chips
                closable-chips
                density="comfortable"
                variant="outlined"
                class="mb-2"
              />
              <v-combobox
                v-model="groupForm.allowed_risky"
                :items="riskyToolNames"
                label="该群额外放开的风险工具（vip+ 可用）"
                multiple
                chips
                closable-chips
                density="comfortable"
                variant="outlined"
                class="mb-3"
              />
              <v-btn
                color="primary"
                block
                :loading="savingAcl"
                :disabled="!groupForm.group_id.trim()"
                @click="saveGroupPolicy"
              >
                保存群策略
              </v-btn>
            </v-card>

            <v-card rounded="lg">
              <v-card-title class="text-subtitle-1">已配置的群 ACL</v-card-title>
              <v-divider />
              <v-list density="compact">
                <v-list-item v-for="(pol, gid) in groupPolicies" :key="gid">
                  <template #title>群 {{ gid }}</template>
                  <template #subtitle>
                    禁用: {{ (pol.disabled_tools || []).join(', ') || '无' }} ·
                    放开风险: {{ (pol.allowed_risky || []).join(', ') || '无' }}
                  </template>
                  <template #append>
                    <v-btn icon="mdi-pencil-outline" size="small" variant="text" @click="editGroupPolicy(gid, pol)" />
                    <v-btn icon="mdi-delete-outline" size="small" variant="text" color="error" @click="deleteGroupPolicy(gid)" />
                  </template>
                </v-list-item>
                <v-list-item v-if="!Object.keys(groupPolicies).length" title="（暂无群级 ACL）" />
              </v-list>
            </v-card>
          </v-col>

          <!-- 用户工具策略 -->
          <v-col cols="12" lg="6">
            <v-card rounded="lg" class="pa-4 mb-4">
              <v-card-title class="px-0 pt-0">用户工具策略 (User ACL)</v-card-title>
              <v-text-field
                v-model="userForm.user_id"
                label="QQ 号"
                density="comfortable"
                variant="outlined"
                class="mb-2"
              />
              <v-combobox
                v-model="userForm.allowed_tools"
                :items="riskyToolNames"
                label="单独授权的风险工具（无需全局白名单）"
                multiple
                chips
                closable-chips
                density="comfortable"
                variant="outlined"
                class="mb-2"
              />
              <v-combobox
                v-model="userForm.denied_tools"
                :items="allToolNames"
                label="禁止该用户使用的工具"
                multiple
                chips
                closable-chips
                density="comfortable"
                variant="outlined"
                class="mb-3"
              />
              <v-btn
                color="primary"
                block
                :loading="savingAcl"
                :disabled="!userForm.user_id.trim()"
                @click="saveUserPolicy"
              >
                保存用户策略
              </v-btn>
            </v-card>

            <v-card rounded="lg">
              <v-card-title class="text-subtitle-1">已配置的用户 ACL</v-card-title>
              <v-divider />
              <v-list density="compact">
                <v-list-item v-for="(pol, uid) in userPolicies" :key="uid">
                  <template #title>用户 {{ uid }}</template>
                  <template #subtitle>
                    单授: {{ (pol.allowed_tools || []).join(', ') || '无' }} ·
                    禁止: {{ (pol.denied_tools || []).join(', ') || '无' }}
                  </template>
                  <template #append>
                    <v-btn icon="mdi-pencil-outline" size="small" variant="text" @click="editUserPolicy(uid, pol)" />
                    <v-btn icon="mdi-delete-outline" size="small" variant="text" color="error" @click="deleteUserPolicy(uid)" />
                  </template>
                </v-list-item>
                <v-list-item v-if="!Object.keys(userPolicies).length" title="（暂无用户级 ACL）" />
              </v-list>
            </v-card>
          </v-col>
        </v-row>
      </v-tabs-window-item>

      <!-- 审计日志 -->
      <v-tabs-window-item value="audit">
        <v-card rounded="lg">
          <v-list density="compact">
            <v-list-item v-for="(item, idx) in auditLog" :key="idx">
              <template #title>
                <span class="font-weight-medium">{{ item.action }}</span>
                <v-chip size="x-small" color="primary" variant="tonal" class="ml-2">
                  操作者: {{ item.actor }}
                </v-chip>
                <span v-if="item.target" class="ml-2 text-body-2">→ {{ item.target }}</span>
              </template>
              <template #subtitle>
                {{ formatTs(item.ts) }} {{ item.detail ? `· ${item.detail}` : '' }}
              </template>
            </v-list-item>
            <v-list-item v-if="!auditLog.length" title="（暂无审计记录）" />
          </v-list>
        </v-card>
      </v-tabs-window-item>
    </v-tabs-window>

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

const tab = ref('roles')
const perms = ref({})
const groupPolicies = ref({})
const userPolicies = ref({})
const auditLog = ref([])
const toolsByCat = ref({})

const loading = ref(false)
const saving = ref(false)
const savingAcl = ref(false)

const form = ref({ user_id: '', level: 'vip' })
const groupForm = ref({ group_id: '', disabled_tools: [], allowed_risky: [] })
const userForm = ref({ user_id: '', allowed_tools: [], denied_tools: [] })

const levels = [
  { key: 'developer', title: '开发者 (developer)', desc: '最高权限：独占授权/撤销/白名单工具', color: 'error' },
  { key: 'svip', title: 'SVIP (svip)', desc: '管理权限：可使用 admin 级工具（无法提权）', color: 'warning' },
  { key: 'vip', title: 'VIP (vip)', desc: '增强权限：可使用已放开的 risky 工具', color: 'primary' },
]

const levelOptions = levels.map((l) => ({ title: l.title, value: l.key }))

const allToolNames = computed(() =>
  Object.values(toolsByCat.value).flat().map((t) => t.name).sort(),
)

const riskyToolNames = computed(() =>
  Object.values(toolsByCat.value)
    .flat()
    .filter((t) => t.risk === 'risky')
    .map((t) => t.name)
    .sort(),
)

function formatTs(ts) {
  if (!ts) return ''
  return new Date(ts * 1000).toLocaleString()
}

async function load() {
  loading.value = true
  try {
    const [permRes, toolsRes] = await Promise.all([
      api.get('/permissions'),
      api.get('/tools'),
    ])
    perms.value = permRes.data.permissions || {}
    groupPolicies.value = permRes.data.group_policies || {}
    userPolicies.value = permRes.data.user_policies || {}
    auditLog.value = permRes.data.audit_log || []
    toolsByCat.value = toolsRes.data.categories || {}
  } finally {
    loading.value = false
  }
}

async function grant() {
  const uid = form.value.user_id.trim()
  if (!uid) return
  saving.value = true
  try {
    await api.post('/permissions', { user_id: uid, level: form.value.level })
    toast.success(`已授予 ${uid} ${form.value.level} 权限`)
    form.value.user_id = ''
    await load()
  } finally {
    saving.value = false
  }
}

async function revoke(uid, levelTitle) {
  const ok = await confirmRef.value.ask({
    title: '撤销权限',
    message: `确定撤销用户 ${uid} 的「${levelTitle}」权限吗？`,
    confirmText: '撤销',
  })
  if (!ok) return
  await api.post('/permissions/revoke', { user_id: uid })
  toast.success(`已撤销 ${uid} 的权限`)
  await load()
}

function editGroupPolicy(gid, pol) {
  groupForm.value = {
    group_id: gid,
    disabled_tools: [...(pol.disabled_tools || [])],
    allowed_risky: [...(pol.allowed_risky || [])],
  }
}

async function saveGroupPolicy() {
  savingAcl.value = true
  try {
    await api.post('/permissions/group-policy', groupForm.value)
    toast.success(`群 ${groupForm.value.group_id} ACL 已保存`)
    groupForm.value = { group_id: '', disabled_tools: [], allowed_risky: [] }
    await load()
  } finally {
    savingAcl.value = false
  }
}

async function deleteGroupPolicy(gid) {
  const ok = await confirmRef.value.ask({
    title: '删除群 ACL',
    message: `确定移除群 ${gid} 的工具策略吗？`,
    confirmText: '删除',
  })
  if (!ok) return
  await api.delete(`/permissions/group-policy/${encodeURIComponent(gid)}`)
  toast.success('群 ACL 已删除')
  await load()
}

function editUserPolicy(uid, pol) {
  userForm.value = {
    user_id: uid,
    allowed_tools: [...(pol.allowed_tools || [])],
    denied_tools: [...(pol.denied_tools || [])],
  }
}

async function saveUserPolicy() {
  savingAcl.value = true
  try {
    await api.post('/permissions/user-policy', userForm.value)
    toast.success(`用户 ${userForm.value.user_id} ACL 已保存`)
    userForm.value = { user_id: '', allowed_tools: [], denied_tools: [] }
    await load()
  } finally {
    savingAcl.value = false
  }
}

async function deleteUserPolicy(uid) {
  const ok = await confirmRef.value.ask({
    title: '删除用户 ACL',
    message: `确定移除用户 ${uid} 的工具策略吗？`,
    confirmText: '删除',
  })
  if (!ok) return
  await api.delete(`/permissions/user-policy/${encodeURIComponent(uid)}`)
  toast.success('用户 ACL 已删除')
  await load()
}

onMounted(load)
</script>
