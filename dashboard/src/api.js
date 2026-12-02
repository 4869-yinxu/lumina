import axios from 'axios'
import { useAuthStore } from './stores/auth'
import { useToastStore } from './stores/toast'

const api = axios.create({
  baseURL: '/api',
  timeout: 60000,
})

api.interceptors.request.use((config) => {
  const auth = useAuthStore()
  if (auth.token) {
    config.headers.Authorization = `Bearer ${auth.token}`
  }
  return config
})

api.interceptors.response.use(
  (response) => response,
  (err) => {
    const auth = useAuthStore()
    const toast = useToastStore()
    const status = err.response?.status

    if (status === 401) {
      auth.logout()
      if (window.location.pathname !== '/login') {
        window.location.href = '/login'
      }
    }

    if (!err.config?.silentError) {
      const msg =
        err.response?.data?.detail ||
        err.response?.data?.error ||
        err.response?.data?.message ||
        err.message ||
        '请求失败'
      toast.error(msg)
    }

    return Promise.reject(err)
  },
)

export default api
