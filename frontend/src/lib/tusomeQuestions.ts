/**
 * The multiple-choice questions in a question paper the AI wrote (Markdown), in the plain-text form
 * Tusome's "Import questions" reads (eSpace frontend/src/utils/mcqImport.ts):
 *
 *   1. What is the SI unit of length?
 *   A. Kilogram
 *   B. Metre
 *   Answer: B
 *
 * Section A holds the questions; the answers come from the "Marking guide" after all the questions
 * ("1. B", "1 - (b) Metre", a table row "| 1 | B |"). A question with no answer found is still
 * sent: the teacher picks its answer in Tusome, where every question is checked before it is added.
 */

export interface McqHandoff {
  text: string
  count: number
}

const GUIDE_WORDS = /\b(?:marking\s+(?:guide|scheme)|answer\s+key|answers)\b/i
/** The marking guide starts at a heading (or a bold line) naming it, or a line that is only its
 * name - never at an instruction such as "Answer all questions" */
function isGuideStart(line: string): boolean {
  const t = line.trim()
  if (/^(?:#{1,6}\s|\*\*|__)/.test(t)) return GUIDE_WORDS.test(t)
  return /^(?:marking\s+(?:guide|scheme)|answer\s+key|answers)\s*:?\s*$/i.test(t)
}
const SECTION = /^(?:#{1,6}\s*|\*\*|__)?\s*section\s+([a-z])\b/i
const QUESTION = /^(?:q(?:uestion)?\s*)?(\d{1,3})\s*[.):]\s*(.+)$/i
const OPTION = /^\(?([a-f])\s*[.)]\s*(.+)$/i
// several options on one line: "A. Proton   B. Electron   C. Neutron   D. Nucleus"
// (capital letters only, so "a. " inside an option's own words never splits it)
const INLINE_SPLIT = /\s+(?=\(?[B-F]\s*[.)]\s)/
const ANSWER = /^(?:q(?:uestion)?\s*)?(\d{1,3})\s*[.):\-]?\s+(?:answer\s*[:\-]?\s*)?\(?([a-f])\)?(?=$|[\s.):,\-])/i

/** One line without Markdown: bold, italics, a list bullet, a heading's #, table pipes */
function plain(line: string): string {
  return line
    .replace(/^\s*#{1,6}\s+/, '')
    .replace(/^\s*[-*+]\s+(?=\S)/, '')
    .replace(/\*\*|__/g, '')
    .replace(/(^|\s)[*_](\S[^*_]*\S|\S)[*_](?=\s|$|[.,;:])/g, '$1$2')
    .replace(/\|/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

export function questionsForTusome(markdown: string): McqHandoff {
  const lines = markdown.split(/\r?\n/)

  // questions part / marking guide part
  let guideAt = lines.findIndex(isGuideStart)
  if (guideAt < 0) guideAt = lines.length
  const paper = lines.slice(0, guideAt)
  const guide = lines.slice(guideAt + 1)

  // Section A when the paper has sections (Section B's structured questions are not multiple choice)
  const sections = paper.map((l, i) => ({ i, m: SECTION.exec(l.trim()) })).filter((x) => x.m)
  let from = 0
  let to = paper.length
  if (sections.length) {
    const a = sections.find((s) => s.m![1].toLowerCase() === 'a')
    if (a) {
      from = a.i + 1
      const next = sections.find((s) => s.i > a.i)
      if (next) to = next.i
    }
  }

  type Q = { n: number; text: string[]; options: { letter: string; text: string }[] }
  const qs: Q[] = []
  let cur: Q | null = null
  for (const raw of paper.slice(from, to)) {
    const line = plain(raw)
    if (!line) continue
    const opt = OPTION.exec(line)
    if (cur && opt) {
      for (const part of line.split(INLINE_SPLIT)) {
        const o = OPTION.exec(part.trim())
        if (o) cur.options.push({ letter: o[1].toUpperCase(), text: o[2].trim() })
      }
      continue
    }
    const q = QUESTION.exec(line)
    if (q) {
      cur = { n: Number(q[1]), text: [q[2].trim()], options: [] }
      qs.push(cur)
      continue
    }
    // a question running over more lines (before its first choice)
    if (cur && !cur.options.length) cur.text.push(line)
  }

  const answers = new Map<number, string>()
  for (const raw of guide) {
    if (SECTION.test(raw.trim()) && !/section\s+a\b/i.test(raw)) {
      // the guide's Section B (structured answers) can't hold a multiple-choice answer
      if (answers.size) break
      continue
    }
    const m = ANSWER.exec(plain(raw))
    if (m && !answers.has(Number(m[1]))) answers.set(Number(m[1]), m[2].toUpperCase())
  }

  const mcqs = qs.filter((q) => q.options.length >= 2)
  const text = mcqs
    .map((q, i) => {
      const out = [`${i + 1}. ${q.text.join(' ')}`, ...q.options.map((o) => `${o.letter}. ${o.text}`)]
      const a = answers.get(q.n)
      if (a && q.options.some((o) => o.letter === a)) out.push(`Answer: ${a}`)
      return out.join('\n')
    })
    .join('\n\n')
  return { text, count: mcqs.length }
}
