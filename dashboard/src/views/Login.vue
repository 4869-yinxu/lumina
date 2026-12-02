<template>
  <v-card width="420" class="pa-6" elevation="6" rounded="xl">
    <div class="text-center mb-4">
      <v-avatar color="primary" variant="tonal" size="56" class="mb-3">
        <v-icon size="32">mdi-fish</v-icon>
      </v-avatar>
      <h2 class="text-h5 font-weight-bold">Lumina 管理台</h2>
      <div class="text-body-2 text-medium-emphasis mt-1">请输入管理员密码以继续</div>
    </div>

    <v-alert v-if="errorMsg" type="error" variant="tonal" density="compact" class="mb-4">
      {{ errorMsg }}
    </v-alert>

    <v-text-field
      v-model="password"
      :type="showPassword ? 'text' : 'password'"
      label="管理员密码"
      prepend-inner-icon="mdi-lock-outline"
      :append-inner-icon="showPassword ? 'mdi-eye-off' : 'mdi-eye'"
      variant="outlined"
      density="comfortable"
      autofocus
      @click:append-inner="showPassword = !showPassword"
      @keyup.enter="login"
    />

    <v-btn
      block
      color="primary"
      size="large"
      class="mt-2"
      :loading="loading"
      @click="login"
    >
      登录
    </v-btn>
  </v-card>
</template>

<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import api from '../api'
import { useAuthStore } from '../stores/auth'
import { useToastStore } from '../stores/toast'

const password = ref('')
const showPassword = ref(false)
const loading = ref(false)
const errorMsg = ref('')
const router = useRouter()
const auth = useAuthStore()
const toast = useToastStore()

async function login() {
  errorMsg.value = ''
  loading.value = true
  try {
    const { data } = await api.post('/login', { password: password.value }, { silentError: true })
    auth.setToken(data.token)
    toast.success('登录成功')
    router.push('/')
  } catch (e) {
    errorMsg.value = e.response?.status === 401 ? '管理员密码错误' : '无法连接到服务'
  } finally {
    loading.value = false
  }
}
</script>
