<template>
  <div class="d-flex flex-wrap align-center justify-space-between ga-3 mb-5">
    <div>
      <div class="d-flex align-center ga-2">
        <v-icon v-if="icon" color="primary" size="26">{{ icon }}</v-icon>
        <h2 class="text-h5 font-weight-bold">{{ title }}</h2>
      </div>
      <div v-if="subtitle" class="text-body-2 text-medium-emphasis mt-1">{{ subtitle }}</div>
    </div>
    <div class="d-flex align-center ga-2">
      <slot name="actions" />
      <v-btn
        v-if="showRefresh"
        variant="tonal"
        prepend-icon="mdi-refresh"
        :loading="loading"
        @click="$emit('refresh')"
      >
        刷新
      </v-btn>
    </div>
  </div>
</template>

<script setup>
defineProps({
  title: { type: String, required: true },
  subtitle: { type: String, default: '' },
  icon: { type: String, default: '' },
  loading: { type: Boolean, default: false },
  showRefresh: { type: Boolean, default: false },
})

defineEmits(['refresh'])
</script>
