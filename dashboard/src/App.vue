<template>
  <v-app>
    <component :is="layoutComponent" />

    <v-snackbar
      v-model="toast.visible"
      :color="toast.color"
      :timeout="toast.timeout"
      location="top right"
      variant="elevated"
    >
      {{ toast.message }}
      <template #actions>
        <v-btn variant="text" size="small" @click="toast.visible = false">关闭</v-btn>
      </template>
    </v-snackbar>
  </v-app>
</template>

<script setup>
import { computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { useTheme } from 'vuetify'
import BlankLayout from './layouts/BlankLayout.vue'
import MainLayout from './layouts/MainLayout.vue'
import { useAppStore } from './stores/app'
import { useToastStore } from './stores/toast'

const route = useRoute()
const toast = useToastStore()
const app = useAppStore()
const vuetifyTheme = useTheme()

const layoutComponent = computed(() =>
  route.meta?.layout === 'blank' ? BlankLayout : MainLayout,
)

onMounted(() => {
  vuetifyTheme.global.name.value = app.theme
})
</script>
