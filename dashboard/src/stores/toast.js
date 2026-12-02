import { ref } from 'vue'
import { defineStore } from 'pinia'

export const useToastStore = defineStore('toast', () => {
  const visible = ref(false)
  const message = ref('')
  const color = ref('info')
  const timeout = ref(3000)

  function show(msg, type = 'info', duration = 3000) {
    message.value = msg
    color.value = type
    timeout.value = duration
    visible.value = true
  }

  const success = (msg) => show(msg, 'success', 2500)
  const error = (msg) => show(msg, 'error', 4500)
  const warning = (msg) => show(msg, 'warning', 3500)
  const info = (msg) => show(msg, 'info', 2500)

  return { visible, message, color, timeout, show, success, error, warning, info }
})
