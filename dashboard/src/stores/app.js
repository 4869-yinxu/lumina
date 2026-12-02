import { ref } from 'vue'
import { defineStore } from 'pinia'
import api from '../api'

const THEME_KEY = 'lumina_theme'
const LOCALE_KEY = 'lumina_locale'

export const useAppStore = defineStore('app', () => {
  const theme = ref(localStorage.getItem(THEME_KEY) || 'dark')
  const locale = ref(localStorage.getItem(LOCALE_KEY) || 'zh')
  const rail = ref(false)
  const routeLoading = ref(false)
  const status = ref(null)

  function toggleTheme(vuetifyTheme) {
    theme.value = theme.value === 'dark' ? 'light' : 'dark'
    localStorage.setItem(THEME_KEY, theme.value)
    if (vuetifyTheme) {
      vuetifyTheme.global.name.value = theme.value
    }
  }

  function toggleLocale() {
    locale.value = locale.value === 'zh' ? 'en' : 'zh'
    localStorage.setItem(LOCALE_KEY, locale.value)
  }

  async function fetchStatus() {
    try {
      const { data } = await api.get('/status', { silentError: true })
      status.value = data
      return data
    } catch {
      return null
    }
  }

  return {
    theme,
    locale,
    rail,
    routeLoading,
    status,
    toggleTheme,
    toggleLocale,
    fetchStatus,
  }
})
