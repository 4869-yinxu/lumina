<template>
  <v-card rounded="lg">
    <v-card-title class="d-flex align-center justify-space-between">
      <div class="d-flex align-center ga-2">
        <v-icon color="primary">mdi-account-voice</v-icon>
        <span>专属音色 & 轻量语音合成 (Sherpa-ONNX 18音色 / GPT-SoVITS v2)</span>
      </div>
      <v-btn icon="mdi-close" variant="text" @click="$emit('close')" />
    </v-card-title>
    <v-divider />

    <v-card-text>
      <v-alert
        :type="health.online ? 'success' : 'warning'"
        variant="tonal"
        density="compact"
        class="mb-4"
      >
        <div class="d-flex align-center justify-space-between flex-wrap ga-2">
          <span>
            当前引擎：<strong>{{ cfg.engine === 'sherpa' ? 'Sherpa-ONNX 离线 18 音色' : 'GPT-SoVITS v2 音色克隆' }}</strong>
            · {{ health.online ? `就绪 (${health.latency_ms}ms)` : `未就绪 (${health.error || '请检查配置'})` }}
          </span>
          <v-btn size="x-small" variant="tonal" :loading="checking" @click="checkHealth">
            刷新状态
          </v-btn>
        </div>
      </v-alert>

      <v-row>
        <v-col cols="12" md="6">
          <v-select
            v-model="cfg.engine"
            label="默认语音引擎"
            :items="[
              { title: 'Sherpa-ONNX 18 音色（容器内免样本、秒级响应）', value: 'sherpa' },
              { title: 'GPT-SoVITS v2（5秒音频克隆大肥鱼声音）', value: 'gpt-sovits' },
            ]"
            density="compact"
            variant="outlined"
          />
        </v-col>
        <v-col cols="12" md="3">
          <v-text-field
            v-model.number="cfg.speed_factor"
            label="默认语速 (0.5~2.0)"
            type="number"
            step="0.05"
            density="compact"
            variant="outlined"
          />
        </v-col>
        <v-col cols="12" md="3">
          <v-select
            v-model="cfg.text_lang"
            label="合成语言"
            :items="['zh', 'en', 'ja', 'yue']"
            density="compact"
            variant="outlined"
          />
        </v-col>
      </v-row>

      <template v-if="cfg.engine === 'sherpa'">
        <v-row>
          <v-col cols="12" md="8">
            <v-select
              v-model="cfg.sherpa_model"
              label="选择 Sherpa-ONNX 音色（首次使用自动从 hf-mirror 下载）"
              :items="sherpaModelItems"
              density="compact"
              variant="outlined"
            />
          </v-col>
          <v-col cols="12" md="4">
            <v-text-field
              v-model.number="cfg.sherpa_sid"
              label="说话人编号 sid (多说话人模型适用)"
              type="number"
              min="0"
              density="compact"
              variant="outlined"
            />
          </v-col>
        </v-row>
      </template>

      <template v-else>
        <v-row>
          <v-col cols="12" md="12">
            <v-text-field
              v-model="cfg.api_url"
              label="GPT-SoVITS API 地址"
              hint="Docker 容器访问宿主机请填 http://host.docker.internal:9880"
              persistent-hint
              density="compact"
              variant="outlined"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-text-field
              v-model="cfg.ref_audio_path"
              label="日常说话参考音频路径 (宿主机路径)"
              hint="例如 .../gpt-sovits-gateway/references/default.wav"
              persistent-hint
              density="compact"
              variant="outlined"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-text-field
              v-model="cfg.prompt_text"
              label="日常参考音频对应的台词 (prompt_text)"
              density="compact"
              variant="outlined"
            />
          </v-col>
        </v-row>
      </template>

      <v-divider class="my-4" />
      <div class="text-subtitle-2 mb-2">在线试听测试</div>
      <v-row align="center">
        <v-col cols="12" md="9">
          <v-text-field
            v-model="testText"
            label="输入测试台词"
            placeholder="你好呀，今天过得怎么样？"
            density="compact"
            variant="outlined"
            hide-details
          />
        </v-col>
        <v-col cols="12" md="3">
          <v-btn color="primary" block :loading="testing" @click="runTest">
            生成并试听
          </v-btn>
        </v-col>
      </v-row>

      <div v-if="audioUrl" class="mt-3">
        <audio :src="audioUrl" controls autoplay style="width: 100%" />
      </div>
    </v-card-text>

    <v-divider />
    <v-card-actions>
      <v-spacer />
      <v-btn variant="text" @click="$emit('close')">关闭</v-btn>
      <v-btn color="primary" variant="flat" :loading="saving" @click="saveConfig">保存配置</v-btn>
    </v-card-actions>
  </v-card>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import api from '../api'
import { useToastStore } from '../stores/toast'

defineEmits(['close'])
const toast = useToastStore()

const cfg = ref({
  engine: 'sherpa',
  sherpa_model: 'theresa',
  sherpa_sid: 0,
  api_url: 'http://host.docker.internal:9880',
  ref_audio_path: '',
  prompt_text: '',
  prompt_lang: 'zh',
  text_lang: 'zh',
  speed_factor: 1.0,
  sherpa_models: [],
})
const health = ref({ online: false, latency_ms: 0, error: '' })
const checking = ref(false)
const saving = ref(false)
const testing = ref(false)
const testText = ref('你好呀，今天过得怎么样？')
const audioUrl = ref('')

const sherpaModelItems = computed(() =>
  (cfg.value.sherpa_models || []).map((m) => ({
    title: `${m.label}${m.downloaded ? ' [已缓存]' : ''}`,
    value: m.id,
  }))
)

async function loadConfig() {
  const { data } = await api.get('/tts/config')
  cfg.value = { ...cfg.value, ...data }
}

async function checkHealth() {
  checking.value = true
  try {
    const { data } = await api.get('/tts/health')
    health.value = data
  } finally {
    checking.value = false
  }
}

async function saveConfig() {
  saving.value = true
  try {
    const { data } = await api.put('/tts/config', cfg.value)
    cfg.value = { ...cfg.value, ...data }
    toast.success('TTS 配置已保存')
    await checkHealth()
  } catch (e) {
    toast.error(e.response?.data?.error || '保存失败')
  } finally {
    saving.value = false
  }
}

async function runTest() {
  testing.value = true
  try {
    const { data } = await api.post(
      '/tts/test',
      {
        text: testText.value,
        mode: 'talk',
      },
      { timeout: 180000 }
    )
    if (data.audio_base64) {
      audioUrl.value = `data:audio/wav;base64,${data.audio_base64}`
    }
  } catch (e) {
    toast.error(e.response?.data?.error || e.message || '语音合成失败')
  } finally {
    testing.value = false
  }
}

onMounted(async () => {
  await loadConfig()
  await checkHealth()
})
</script>
