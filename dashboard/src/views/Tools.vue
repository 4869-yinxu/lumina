<template>
  <v-container fluid class="pa-4 pa-md-6">
    <PageHeader
      title="工具安全与能力目录"
      subtitle="按分类浏览已注册工具，控制高风险动作的全局白名单开关"
      icon="mdi-wrench-outline"
      show-refresh
      :loading="loading"
      @refresh="load"
    />

    <v-card rounded="lg" class="pa-3 mb-4">
      <div class="d-flex flex-wrap align-center ga-3">
        <v-text-field
          v-model="query"
          placeholder="搜索工具名或描述..."
          prepend-inner-icon="mdi-magnify"
          density="compact"
          variant="outlined"
          hide-details
          clearable
          style="min-width: 240px; max-width: 340px"
        />
        <v-chip-group v-model="riskFilter" mandatory color="primary">
          <v-chip value="all" variant="tonal" size="small">全部</v-chip>
          <v-chip value="safe" variant="tonal" size="small" color="success">安全</v-chip>
          <v-chip value="risky" variant="tonal" size="small" color="warning">需开启</v-chip>
          <v-chip value="forbidden" variant="tonal" size="small" color="error">禁用</v-chip>
        </v-chip-group>
      </div>
    </v-card>

    <v-expansion-panels v-model="openPanels" multiple>
      <v-expansion-panel v-for="(items, cat) in filteredCategories" :key="cat" :value="cat">
        <v-expansion-panel-title>
          <span class="font-weight-medium">{{ cat }}</span>
          <v-chip size="x-small" class="ml-2" variant="tonal">{{ items.length }}</v-chip>
        </v-expansion-panel-title>
        <v-expansion-panel-text>
          <v-list density="compact">
            <v-list-item v-for="t in items" :key="t.name">
              <template #title>
                <span>{{ t.description || t.name }}</span>
                <v-chip size="x-small" :color="riskColor(t.risk)" variant="tonal" class="ml-2">
                  {{ riskZh(t.risk) }}
                </v-chip>
              </template>
              <template #subtitle>
                <code class="text-caption">{{ t.name }}</code>
              </template>
              <template #append>
                <v-switch
                  v-if="t.risk === 'risky'"
                  :model-value="t.enabled"
                  :loading="toggling === t.name"
                  :disabled="Boolean(toggling)"
                  color="warning"
                  density="compact"
                  hide-details
                  inset
                  @update:model-value="(v) => toggle(t.name, v)"
                />
              </template>
            </v-list-item>
          </v-list>
        </v-expansion-panel-text>
      </v-expansion-panel>
    </v-expansion-panels>

    <v-card v-if="!Object.keys(filteredCategories).length && !loading" rounded="lg" class="pa-8 text-center text-medium-emphasis">
      没有匹配的工具
    </v-card>
  </v-container>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import api from '../api'
import PageHeader from '../components/PageHeader.vue'
import { useAppStore } from '../stores/app'
import { useToastStore } from '../stores/toast'

const toast = useToastStore()
const app = useAppStore()

const categories = ref({})
const loading = ref(false)
const toggling = ref('')
const query = ref('')
const riskFilter = ref('all')
const openPanels = ref([])

const filteredCategories = computed(() => {
  const q = (query.value || '').trim().toLowerCase()
  const out = {}
  for (const [cat, items] of Object.entries(categories.value)) {
    const matched = items.filter((t) => {
      if (riskFilter.value !== 'all' && t.risk !== riskFilter.value) return false
      if (!q) return true
      return (
        (t.name || '').toLowerCase().includes(q) ||
        (t.description || '').toLowerCase().includes(q)
      )
    })
    if (matched.length) out[cat] = matched
  }
  return out
})

function riskColor(risk) {
  return { safe: 'success', risky: 'warning', forbidden: 'error' }[risk] || 'secondary'
}

function riskZh(risk) {
  return { safe: '安全', risky: '需开启', forbidden: '禁用' }[risk] || risk
}

async function load() {
  loading.value = true
  try {
    const { data } = await api.get('/tools')
    categories.value = data.categories || {}
    if (!openPanels.value.length) {
      openPanels.value = Object.keys(categories.value).slice(0, 2)
    }
  } finally {
    loading.value = false
  }
}

async function toggle(name, on) {
  toggling.value = name
  try {
    const { data } = await api.get('/status')
    const cur = new Set(data.allow_risky || [])
    if (on) cur.add(name)
    else cur.delete(name)
    await api.post('/allowlist', { allow: [...cur] })
    toast.success(`${name} 已${on ? '放开' : '收起'}`)
    await load()
    await app.fetchStatus()
  } finally {
    toggling.value = ''
  }
}

onMounted(load)
</script>
