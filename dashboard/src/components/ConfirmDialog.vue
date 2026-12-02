<template>
  <v-dialog v-model="open" max-width="420" persistent>
    <v-card>
      <v-card-title class="d-flex align-center">
        <v-icon :color="color" class="mr-2">{{ icon }}</v-icon>
        <span>{{ title }}</span>
      </v-card-title>
      <v-card-text class="text-body-2">{{ message }}</v-card-text>
      <v-card-actions>
        <v-spacer />
        <v-btn variant="text" :disabled="loading" @click="cancel">取消</v-btn>
        <v-btn :color="color" variant="flat" :loading="loading" @click="confirm">
          {{ confirmText }}
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup>
import { ref } from 'vue'

const open = ref(false)
const title = ref('确认操作')
const message = ref('')
const confirmText = ref('确认')
const color = ref('error')
const icon = ref('mdi-alert-circle-outline')
const loading = ref(false)
let resolver = null

function ask(opts = {}) {
  title.value = opts.title || '确认操作'
  message.value = opts.message || '确定要执行该操作吗？'
  confirmText.value = opts.confirmText || '确认'
  color.value = opts.color || 'error'
  icon.value = opts.icon || 'mdi-alert-circle-outline'
  open.value = true
  return new Promise((resolve) => {
    resolver = resolve
  })
}

function confirm() {
  open.value = false
  if (resolver) resolver(true)
  resolver = null
}

function cancel() {
  open.value = false
  if (resolver) resolver(false)
  resolver = null
}

defineExpose({ ask })
</script>
