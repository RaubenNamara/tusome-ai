/**
 * Markdown formatter for model answers: headings, lists, tables, quotes,
 * code blocks (with a Copy button) and maths (KaTeX).
 * All model text is HTML-escaped first, so nothing it writes can inject
 * markup; maths is rendered by KaTeX, which produces its own safe HTML.
 */
import katex from 'katex'

function escapeHtml(s: string): string {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
}

function inline(s: string): string {
  return s
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>')
}

// The tutor's answer parts always show their label in bold, even when the
// model left out the ** marks.
const LABELS =
  /(^|<br>)(Put simply|In short|The main idea|What it means|Basically|In simple words|Why|How it works|The reason|Why it happens|Behind it|Example|For example|In real life|Think of it like this|You can see this when):(?!<\/strong>)/g

/** Takes maths out of the text (outside code fences), leaving placeholders. */
function extractMath(text: string): { text: string; math: { tex: string; display: boolean }[] } {
  const math: { tex: string; display: boolean }[] = []
  const hold = (tex: string, display: boolean) => {
    math.push({ tex: tex.trim(), display })
    return `\u0000M${math.length - 1}\u0000`
  }
  const parts = text.split(/(```[\s\S]*?(?:```|$))/)
  for (let i = 0; i < parts.length; i += 2) {
    parts[i] = parts[i]
      .replace(/\$\$([\s\S]+?)\$\$/g, (_, t) => hold(t, true))
      .replace(/\\\[([\s\S]+?)\\\]/g, (_, t) => hold(t, true))
      .replace(/\\\(([\s\S]+?)\\\)/g, (_, t) => hold(t, false))
      // $...$ only when it looks like maths, so prices like "$5 and $10" stay text.
      .replace(/\$([^\s$](?:[^$\n]*?[^\s$])?)\$/g, (m, t: string) =>
        /[\\^_=]|[a-zA-Z][0-9]|[0-9][a-zA-Z]|^[a-zA-Z]$|^\(?-?\d[\d\s,.\-]*\)?$/.test(t) && !/^\d+(\.\d+)?$/.test(t) ? hold(t, false) : m,
      )
  }
  return { text: parts.join(''), math }
}

function renderMath(html: string, math: { tex: string; display: boolean }[]): string {
  return html.replace(/\u0000M(\d+)\u0000/g, (_, i) => {
    const m = math[Number(i)]
    try {
      return katex.renderToString(m.tex, { displayMode: m.display, throwOnError: false, output: 'html' })
    } catch {
      return escapeHtml(m.tex)
    }
  })
}

export function formatAnswer(text: string): string {
  const { text: plain, math } = extractMath(text)
  const lines = escapeHtml(plain).split('\n')
  const out: string[] = []
  let list: 'ul' | 'ol' | null = null
  let para: string[] = []
  let quote: string[] = []
  let code: string[] | null = null

  const flushPara = () => {
    if (para.length) out.push(`<p>${inline(para.join('<br>')).replace(LABELS, '$1<strong>$2:</strong>')}</p>`)
    para = []
  }
  const flushQuote = () => {
    if (quote.length) out.push(`<blockquote>${inline(quote.join('<br>'))}</blockquote>`)
    quote = []
  }
  const closeList = () => {
    if (list) out.push(`</${list}>`)
    list = null
  }
  const codeBlock = (lines: string[]) =>
    `<div class="code-block"><button type="button" class="copy-code">Copy</button><pre><code>${lines.join('\n')}</code></pre></div>`

  // A line break inside a cell (a scheme's list of methods) is written <br>: the only tag let through.
  const cells = (l: string) => l.trim().replace(/^\||\|$/g, '').split('|').map((c) => inline(c.trim()).replace(/&lt;br\s*\/?&gt;/g, '<br>'))
  const isSep = (l: string) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l)

  for (let n = 0; n < lines.length; n++) {
    const raw = lines[n]
    const line = raw.trimEnd()
    if (line.trim().startsWith('```')) {
      if (code) {
        out.push(codeBlock(code))
        code = null
      } else {
        flushPara()
        flushQuote()
        closeList()
        code = []
      }
      continue
    }
    if (code) {
      code.push(raw)
      continue
    }
    // Markdown table: a header row, a --- row, then body rows.
    if (line.includes('|') && n + 1 < lines.length && isSep(lines[n + 1])) {
      flushPara()
      flushQuote()
      closeList()
      const head = cells(line)
      const body: string[][] = []
      n += 2
      while (n < lines.length && lines[n].includes('|') && lines[n].trim()) body.push(cells(lines[n++]))
      n--
      out.push(
        `<div class="table-wrap"><table><thead><tr>${head.map((c) => `<th>${c}</th>`).join('')}</tr></thead><tbody>` +
          body.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join('')}</tr>`).join('') +
          '</tbody></table></div>',
      )
      continue
    }
    const heading = /^(#{1,4})\s+(.*)$/.exec(line)
    const bullet = /^\s*[-*•]\s+(.*)$/.exec(line)
    const numbered = /^\s*(\d+)[.)]\s+(.*)$/.exec(line)
    const quoted = /^&gt;\s?(.*)$/.exec(line.trim())
    if (/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
      flushPara()
      flushQuote()
      closeList()
      out.push('<hr>')
    } else if (heading) {
      flushPara()
      flushQuote()
      closeList()
      const tag = heading[1].length <= 2 ? 'h3' : 'h4'
      out.push(`<${tag}>${inline(heading[2])}</${tag}>`)
    } else if (quoted) {
      flushPara()
      closeList()
      quote.push(quoted[1])
    } else if (bullet || numbered) {
      flushPara()
      flushQuote()
      const kind = bullet ? 'ul' : 'ol'
      if (list !== kind) {
        closeList()
        // Keep the numbers the model wrote when a list is split by other text.
        out.push(kind === 'ol' && numbered && numbered[1] !== '1' ? `<ol start="${Number(numbered[1])}">` : `<${kind}>`)
        list = kind
      }
      out.push(`<li>${inline(bullet ? bullet[1] : numbered![2]).replace(LABELS, '$1<strong>$2:</strong>')}</li>`)
    } else if (!line.trim()) {
      flushPara()
      flushQuote()
      closeList()
    } else {
      closeList()
      flushQuote()
      para.push(line)
    }
  }
  if (code) out.push(codeBlock(code))
  flushPara()
  flushQuote()
  closeList()
  return renderMath(out.join(''), math)
}
