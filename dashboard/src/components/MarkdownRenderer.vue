<template>
  <div class="md-root" @click="onClick" v-html="rendered" />
</template>

<script setup>
import { computed } from 'vue'
import { renderMarkdown } from '../utils/markdown'
import { useToastStore } from '../stores/toast'

const props = defineProps({
  content: { type: String, default: '' },
})

const toast = useToastStore()
const rendered = computed(() => renderMarkdown(props.content))

async function onClick(e) {
  const btn = e.target.closest('.md-copy-btn')
  if (!btn) return
  const code = decodeURIComponent(btn.dataset.code || '')
  try {
    await navigator.clipboard.writeText(code)
    const old = btn.textContent
    btn.textContent = '已复制'
    toast.success('代码已复制到剪贴板')
    setTimeout(() => {
      btn.textContent = old || '复制'
    }, 1500)
  } catch {
    toast.error('复制失败')
  }
}
</script>

<style scoped>
.md-root :deep(.md-p) {
  margin: 0 0 0.5rem;
  line-height: 1.6;
  word-break: break-word;
}
.md-root :deep(.md-p:last-child) {
  margin-bottom: 0;
}
.md-root :deep(.md-h) {
  margin: 0.75rem 0 0.4rem;
  font-weight: 600;
  line-height: 1.3;
}
.md-root :deep(.md-h1) { font-size: 1.25rem; }
.md-root :deep(.md-h2) { font-size: 1.15rem; }
.md-root :deep(.md-h3) { font-size: 1.05rem; }
.md-root :deep(.md-inline-code) {
  background: rgba(128, 128, 128, 0.2);
  padding: 0.1rem 0.35rem;
  border-radius: 4px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 0.85em;
}
.md-root :deep(.md-code-block) {
  margin: 0.5rem 0;
  border-radius: 8px;
  overflow: hidden;
  border: 1px solid rgba(128, 128, 128, 0.25);
  background: rgba(0, 0, 0, 0.35);
}
.md-root :deep(.md-code-header) {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 4px 10px;
  background: rgba(128, 128, 128, 0.15);
  font-size: 12px;
}
.md-root :deep(.md-code-lang) {
  opacity: 0.8;
  text-transform: lowercase;
}
.md-root :deep(.md-copy-btn) {
  background: transparent;
  border: 1px solid rgba(128, 128, 128, 0.4);
  color: inherit;
  border-radius: 4px;
  padding: 1px 8px;
  cursor: pointer;
  font-size: 11px;
}
.md-root :deep(.md-copy-btn:hover) {
  background: rgba(58, 160, 255, 0.2);
}
.md-root :deep(.md-code-block pre) {
  margin: 0;
  padding: 10px 12px;
  overflow-x: auto;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 0.85em;
  line-height: 1.45;
}
.md-root :deep(.md-quote) {
  border-left: 3px solid rgb(var(--v-theme-primary));
  margin: 0.5rem 0;
  padding: 0.25rem 0.75rem;
  opacity: 0.9;
  background: rgba(58, 160, 255, 0.06);
}
.md-root :deep(.md-list) {
  margin: 0.35rem 0;
  padding-left: 1.35rem;
}
.md-root :deep(.md-table-wrap) {
  overflow-x: auto;
  margin: 0.5rem 0;
}
.md-root :deep(.md-table) {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.88em;
}
.md-root :deep(.md-table th),
.md-root :deep(.md-table td) {
  border: 1px solid rgba(128, 128, 128, 0.3);
  padding: 4px 8px;
  text-align: left;
}
.md-root :deep(.md-link) {
  color: rgb(var(--v-theme-primary));
  text-decoration: underline;
}
.md-root :deep(.md-hr) {
  border: none;
  border-top: 1px solid rgba(128, 128, 128, 0.3);
  margin: 0.6rem 0;
}
</style>
