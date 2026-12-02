import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

const TOKEN_KEY = 'lumina_token'

export const useAuthStore = defineStore('auth', () => {
  const token = ref(localStorage.getItem(TOKEN_KEY) || '')
  const isAuthenticated = computed(() => Boolean(token.value))

  function setToken(nextToken) {
    token.value = nextToken || ''
    if (token.value) {
      localStorage.setItem(TOKEN_KEY, token.value)
    } else {
      localStorage.removeItem(TOKEN_KEY)
    }
  }

  function logout() {
    setToken('')
  }

  return { token, isAuthenticated, setToken, logout }
})
