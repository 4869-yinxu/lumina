<template>
  <v-layout>
    <v-navigation-drawer
      v-model="drawer"
      :rail="!mobile && app.rail"
      :temporary="mobile"
      :permanent="!mobile"
      width="244"
    >
      <v-list-item
        prepend-icon="mdi-fish"
        :title="app.rail && !mobile ? '' : 'Lumina'"
        :subtitle="app.rail && !mobile ? '' : t('appSubtitle')"
        class="py-3"
      />
      <v-divider />

      <v-list nav density="compact">
        <template v-for="group in navGroups" :key="group.labelKey">
          <v-list-subheader v-if="mobile || !app.rail" class="text-uppercase text-caption">
            {{ t(group.labelKey) }}
          </v-list-subheader>
          <v-list-item
            v-for="item in group.items"
            :key="item.to"
            :to="item.to"
            :prepend-icon="item.icon"
            :title="t(item.titleKey)"
            :value="item.to"
            rounded="lg"
            color="primary"
          />
          <v-divider v-if="!mobile && app.rail" class="my-1" />
        </template>
      </v-list>
    </v-navigation-drawer>

    <v-app-bar elevation="1" density="comfortable">
      <v-app-bar-nav-icon @click="toggleNav" />
      <v-app-bar-title class="font-weight-medium">{{ t('appTitle') }}</v-app-bar-title>

      <v-spacer />

      <v-chip
        v-if="app.status"
        size="small"
        color="success"
        variant="tonal"
        class="mr-2 d-none d-sm-flex"
        prepend-icon="mdi-circle-slice-8"
      >
        {{ app.status.provider || 'default' }} · {{ formatUptime(app.status.uptime_seconds) }}
      </v-chip>

      <v-btn
        :icon="app.theme === 'dark' ? 'mdi-weather-sunny' : 'mdi-weather-night'"
        variant="text"
        title="切换主题"
        @click="app.toggleTheme(vuetifyTheme)"
      />
      <v-btn
        variant="text"
        size="small"
        class="text-caption font-weight-bold"
        @click="app.toggleLocale()"
      >
        {{ app.locale === 'zh' ? '中/EN' : 'EN/中' }}
      </v-btn>
      <v-btn icon="mdi-logout" variant="text" :title="t('logout')" @click="logout" />

      <v-progress-linear
        v-if="app.routeLoading"
        indeterminate
        color="primary"
        height="2"
        absolute
        location="bottom"
      />
    </v-app-bar>

    <v-main>
      <router-view />
    </v-main>
  </v-layout>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useDisplay, useTheme } from 'vuetify'
import { useAppStore } from '../stores/app'
import { useAuthStore } from '../stores/auth'
import { useI18n } from '../utils/i18n'
import { formatUptime } from '../utils/format'

const router = useRouter()
const app = useAppStore()
const auth = useAuthStore()
const vuetifyTheme = useTheme()
const display = useDisplay()
const { t } = useI18n()

const mobile = computed(() => display.mobile.value)
const drawer = ref(!display.mobile.value)

const navGroups = [
  {
    labelKey: 'navGroupCore',
    items: [
      { to: '/', titleKey: 'navOverview', icon: 'mdi-view-dashboard-outline' },
      { to: '/chat', titleKey: 'navChat', icon: 'mdi-chat-processing-outline' },
    ],
  },
  {
    labelKey: 'navGroupAi',
    items: [
      { to: '/providers', titleKey: 'navProviders', icon: 'mdi-server-network' },
      { to: '/personas', titleKey: 'navPersonas', icon: 'mdi-account-heart-outline' },
      { to: '/tools', titleKey: 'navTools', icon: 'mdi-wrench-outline' },
    ],
  },
  {
    labelKey: 'navGroupExt',
    items: [
      { to: '/extensions', titleKey: 'navExtensions', icon: 'mdi-puzzle-outline' },
      { to: '/kb', titleKey: 'navKb', icon: 'mdi-database-search-outline' },
    ],
  },
  {
    labelKey: 'navGroupOps',
    items: [
      { to: '/groups', titleKey: 'navGroups', icon: 'mdi-account-group-outline' },
      { to: '/conversations', titleKey: 'navConversations', icon: 'mdi-message-text-outline' },
      { to: '/reminders', titleKey: 'navReminders', icon: 'mdi-clock-outline' },
      { to: '/permissions', titleKey: 'navPermissions', icon: 'mdi-shield-account-outline' },
      { to: '/logs', titleKey: 'navLogs', icon: 'mdi-console' },
      { to: '/settings', titleKey: 'navSettings', icon: 'mdi-cog-outline' },
    ],
  },
]

function toggleNav() {
  if (mobile.value) {
    drawer.value = !drawer.value
  } else {
    app.rail = !app.rail
  }
}

function logout() {
  auth.logout()
  router.push('/login')
}

onMounted(() => {
  app.fetchStatus()
})
</script>
