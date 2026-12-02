export function formatUptime(seconds) {
  const s = Number(seconds) || 0
  if (s < 60) return `${s}s`
  const d = Math.floor(s / 86400)
  const h = Math.floor((s % 86400) / 3600)
  const m = Math.floor((s % 3600) / 60)
  const parts = []
  if (d) parts.push(`${d}d`)
  if (h) parts.push(`${h}h`)
  if (m || !parts.length) parts.push(`${m}m`)
  return parts.join(' ')
}

export function parseEnvText(text) {
  const env = {}
  if (!text) return env
  const entries = text
    .split(/[\n,]/)
    .map((s) => s.trim())
    .filter(Boolean)
  for (const item of entries) {
    const idx = item.indexOf('=')
    if (idx > 0) {
      const key = item.slice(0, idx).trim()
      const val = item.slice(idx + 1).trim()
      if (key) env[key] = val
    }
  }
  return env
}

export function downloadTextFile(filename, content, mime = 'text/plain;charset=utf-8') {
  const blob = new Blob([content], { type: mime })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}
