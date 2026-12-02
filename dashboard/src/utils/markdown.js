function escapeHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function renderInline(text) {
  let out = escapeHtml(text)
  // Inline code
  out = out.replace(/`([^`]+)`/g, '<code class="md-inline-code">$1</code>')
  // Bold + italic
  out = out.replace(/\*\*\*([^*]+)\*\*\*/g, '<strong><em>$1</em></strong>')
  out = out.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
  out = out.replace(/\*([^*]+)\*/g, '<em>$1</em>')
  out = out.replace(/~~([^~]+)~~/g, '<del>$1</del>')
  // Safe links (http/https only)
  out = out.replace(
    /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
    '<a href="$2" target="_blank" rel="noopener noreferrer" class="md-link">$1</a>',
  )
  return out
}

export function renderMarkdown(source) {
  if (!source) return ''
  const lines = String(source).replace(/\r\n/g, '\n').split('\n')
  const html = []
  let i = 0

  while (i < lines.length) {
    const line = lines[i]

    // Fenced code block
    const fence = line.match(/^```([\w-]*)\s*$/)
    if (fence) {
      const lang = fence[1] || 'text'
      const codeLines = []
      i += 1
      while (i < lines.length && !/^```\s*$/.test(lines[i])) {
        codeLines.push(lines[i])
        i += 1
      }
      i += 1
      const rawCode = codeLines.join('\n')
      const encoded = encodeURIComponent(rawCode)
      html.push(
        `<div class="md-code-block">` +
          `<div class="md-code-header">` +
            `<span class="md-code-lang">${escapeHtml(lang)}</span>` +
            `<button type="button" class="md-copy-btn" data-code="${encoded}">复制</button>` +
          `</div>` +
          `<pre><code>${escapeHtml(rawCode)}</code></pre>` +
        `</div>`,
      )
      continue
    }

    // Horizontal rule
    if (/^\s*([-*_])\1{2,}\s*$/.test(line)) {
      html.push('<hr class="md-hr" />')
      i += 1
      continue
    }

    // Headings
    const heading = line.match(/^(#{1,6})\s+(.+)$/)
    if (heading) {
      const level = heading[1].length
      html.push(`<h${level} class="md-h md-h${level}">${renderInline(heading[2])}</h${level}>`)
      i += 1
      continue
    }

    // Blockquote
    if (/^>\s?/.test(line)) {
      const quoteLines = []
      while (i < lines.length && /^>\s?/.test(lines[i])) {
        quoteLines.push(lines[i].replace(/^>\s?/, ''))
        i += 1
      }
      html.push(`<blockquote class="md-quote">${quoteLines.map(renderInline).join('<br />')}</blockquote>`)
      continue
    }

    // Unordered list
    if (/^\s*[-*+]\s+/.test(line)) {
      const items = []
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
        items.push(`<li>${renderInline(lines[i].replace(/^\s*[-*+]\s+/, ''))}</li>`)
        i += 1
      }
      html.push(`<ul class="md-list">${items.join('')}</ul>`)
      continue
    }

    // Ordered list
    if (/^\s*\d+\.\s+/.test(line)) {
      const items = []
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(`<li>${renderInline(lines[i].replace(/^\s*\d+\.\s+/, ''))}</li>`)
        i += 1
      }
      html.push(`<ol class="md-list">${items.join('')}</ol>`)
      continue
    }

    // Markdown table
    if (
      line.includes('|') &&
      i + 1 < lines.length &&
      /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(lines[i + 1])
    ) {
      const splitRow = (r) =>
        r
          .trim()
          .replace(/^\|/, '')
          .replace(/\|$/, '')
          .split('|')
          .map((c) => c.trim())
      const headers = splitRow(line)
      i += 2
      const rows = []
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) {
        rows.push(splitRow(lines[i]))
        i += 1
      }
      const thead = `<thead><tr>${headers.map((h) => `<th>${renderInline(h)}</th>`).join('')}</tr></thead>`
      const tbody = `<tbody>${rows
        .map((r) => `<tr>${headers.map((_, idx) => `<td>${renderInline(r[idx] || '')}</td>`).join('')}</tr>`)
        .join('')}</tbody>`
      html.push(`<div class="md-table-wrap"><table class="md-table">${thead}${tbody}</table></div>`)
      continue
    }

    // Empty line
    if (!line.trim()) {
      i += 1
      continue
    }

    // Paragraph
    const para = []
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(```|#{1,6}\s|>\s?|\s*[-*+]\s|\s*\d+\.\s)/.test(lines[i])
    ) {
      para.push(renderInline(lines[i]))
      i += 1
    }
    html.push(`<p class="md-p">${para.join('<br />')}</p>`)
  }

  return html.join('\n')
}
