<template>
  <div class="stats-chart">
    <div v-if="!days.length" class="text-body-2 text-medium-emphasis py-8 text-center">
      暂无历史统计数据（处理群聊/私聊消息后将自动记录）
    </div>
    <div v-else>
      <div class="d-flex align-center justify-end ga-4 text-caption mb-2">
        <span class="d-flex align-center ga-1">
          <span class="legend-dot" style="background: #3aa0ff" /> 消息数
        </span>
        <span class="d-flex align-center ga-1">
          <span class="legend-dot" style="background: #22c55e" /> 动态/说说
        </span>
      </div>
      <svg viewBox="0 0 600 180" class="w-100" style="max-height: 200px">
        <line
          v-for="tick in 4"
          :key="tick"
          x1="36"
          :y1="20 + (tick - 1) * 40"
          x2="588"
          :y2="20 + (tick - 1) * 40"
          stroke="currentColor"
          stroke-opacity="0.1"
        />
        <g v-for="(d, idx) in bars" :key="d.date">
          <rect
            :x="d.x"
            :y="d.msgY"
            :width="d.barW"
            :height="d.msgH"
            rx="3"
            fill="#3aa0ff"
            opacity="0.88"
          >
            <title>{{ d.date }} 消息: {{ d.messages }}</title>
          </rect>
          <rect
            :x="d.x + d.barW + 2"
            :y="d.postY"
            :width="d.barW"
            :height="d.postH"
            rx="3"
            fill="#22c55e"
            opacity="0.88"
          >
            <title>{{ d.date }} 动态: {{ d.posts }}</title>
          </rect>
          <text
            v-if="days.length <= 8 || idx % 2 === 0 || idx === days.length - 1"
            :x="d.x + d.barW"
            y="168"
            text-anchor="middle"
            font-size="10"
            fill="currentColor"
            opacity="0.65"
          >
            {{ d.shortDate }}
          </text>
        </g>
      </svg>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  history: { type: Object, default: () => ({}) },
})

const days = computed(() =>
  Object.keys(props.history || {})
    .sort()
    .map((date) => ({
      date,
      shortDate: date.slice(5),
      messages: Number(props.history[date]?.messages || 0),
      posts: Number(props.history[date]?.posts || 0),
    })),
)

const bars = computed(() => {
  const list = days.value
  if (!list.length) return []
  const maxVal = Math.max(1, ...list.map((d) => Math.max(d.messages, d.posts)))
  const chartW = 540
  const slotW = chartW / list.length
  const barW = Math.min(18, Math.max(6, (slotW - 8) / 2))
  return list.map((d, idx) => {
    const x = 44 + idx * slotW + (slotW - barW * 2 - 2) / 2
    const msgH = Math.max(2, Math.round((d.messages / maxVal) * 120))
    const postH = Math.max(2, Math.round((d.posts / maxVal) * 120))
    return {
      ...d,
      x,
      barW,
      msgH,
      postH,
      msgY: 145 - msgH,
      postY: 145 - postH,
    }
  })
})
</script>

<style scoped>
.legend-dot {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 3px;
}
</style>
