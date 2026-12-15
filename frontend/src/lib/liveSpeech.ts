import { reactive } from 'vue'
import { api } from './api'
import { mathDisplay } from './mathText'

/**
 * Speaks text while it is still being written. Each sentence is sent to the
 * voice engine as soon as it is complete and played in order, so the voice
 * starts after the first sentence instead of after the whole answer.
 */

export interface LiveSentence {
  text: string
  status: 'pending' | 'ready' | 'done' | 'error'
  url?: string
  lead?: boolean // the spoken opener, not part of the answer
  /** Set when the sentence starts a new line of the answer: what kind of line, so the text
   *  keeps its headings, numbers and bullets while it is written and spoken. */
  line?: LineKind
}

export type LineKind = 'heading' | 'number' | 'bullet' | 'sub-bullet' | 'bold' | 'para'

/** What kind of line a piece of Markdown that starts a line is. */
export function lineKind(raw: string): LineKind {
  const t = raw.replace(/^\n+/, '')
  if (/^\s{0,3}#{1,6}\s/.test(t)) return 'heading'
  if (/^\s*(\*\*)?\d+[.)]\s/.test(t)) return 'number'
  if (/^\s{2,}[-*•]\s/.test(t)) return 'sub-bullet'
  if (/^\s*[-*•]\s/.test(t)) return 'bullet'
  if (/^\s*\*\*[^*]+\*\*:?\s*$/.test(t.trimEnd())) return 'bold'
  return 'para'
}

const ABBREV = new Set(['e.g', 'i.e', 'etc', 'mr', 'mrs', 'ms', 'dr', 'prof', 'fig', 'no', 'vs', 'approx', 'st'])
const VOICE_KEY = 'tusome_ai_voice'
const RATE_KEY = 'tusome_ai_rate'

function clean(s: string): string {
  return mathDisplay(s)
    .replace(/`([^`]*)`/g, '$1')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/\*([^*\n]+)\*/g, '$1')
    .replace(/^\s{0,3}#{1,6}\s*/gm, '')
    .replace(/^\s*[-*•]\s+/gm, '')
    .replace(/\s+/g, ' ')
    .trim()
}

/** Complete sentences in `text`, and how many characters they used up.
 *  A sentence counts as complete once something follows its full stop; at
 *  the end of the answer (`final`) the rest counts too. Line breaks (list
 *  items, headings) also end a sentence. */
export function splitComplete(
  text: string,
  final: boolean,
  atLineStart = true,
): { sentences: string[]; lines: (LineKind | undefined)[]; used: number } {
  const sentences: string[] = []
  const lines: (LineKind | undefined)[] = []
  const re = /(\n+)|([.!?]+["')\]]*)(?=\s)/g
  let start = 0
  let lineStart = atLineStart // does the next sentence begin a new line of the answer?
  const add = (seg: string, c: string) => {
    sentences.push(c)
    lines.push(lineStart ? lineKind(seg) : undefined)
  }
  let m: RegExpExecArray | null
  while ((m = re.exec(text))) {
    const end = m.index + m[0].length
    const seg = text.slice(start, end)
    if (!m[1]) {
      const words = seg.trim().split(/\s+/)
      const last = (words[words.length - 1] ?? '').toLowerCase().replace(/[.!?"')\]]+$/, '')
      // "1." or "**1." (a numbered heading in bold) is a list number, not the end of a sentence.
      const isListNumber = words.length === 1 && /^[*_#]*\d+$/.test(last)
      const isInitial = last.length === 1 && /[a-z]/.test(last)
      if (ABBREV.has(last) || isListNumber || isInitial) continue
    }
    const c = clean(seg)
    if (/[A-Za-z0-9]/.test(c)) {
      add(seg, c)
      lineStart = seg.endsWith('\n')
    } else if (seg.endsWith('\n')) lineStart = true
    start = end
  }
  if (final) {
    const seg = text.slice(start)
    const c = clean(seg)
    if (/[A-Za-z0-9]/.test(c)) add(seg, c)
    start = text.length
  }
  return { sentences, lines, used: start }
}

export function useLiveSpeech() {
  const audio = new Audio()
  const state = reactive({
    owner: '',
    sentences: [] as LiveSentence[],
    current: 0, // sentence playing, or waiting to play
    used: 0, // characters of the source turned into sentences
    finalized: false,
    playing: false,
    paused: false,
    waiting: false, // the next sentence's audio is not ready yet
    voice: localStorage.getItem(VOICE_KEY) || 'female_uk',
    rate: Number(localStorage.getItem(RATE_KEY)) || 1,
    error: '',
  })
  let run = 0
  let onDone: (() => void) | null = null
  let synthBusy = false

  audio.addEventListener('ended', () => {
    const s = state.sentences[state.current]
    if (s) s.status = 'done'
    state.playing = false
    state.current += 1
    tryPlay()
  })
  audio.addEventListener('play', () => (state.playing = true))
  audio.addEventListener('pause', () => (state.playing = false))

  function tryPlay() {
    if (state.paused || !state.owner || !audio.paused) return
    const s = state.sentences[state.current]
    if (!s) {
      state.waiting = !state.finalized
      if (state.finalized) {
        const cb = onDone
        onDone = null
        cb?.()
      }
      return
    }
    if (s.status === 'error') {
      state.current += 1 // skip a sentence the voice engine could not read
      tryPlay()
      return
    }
    if (s.status !== 'ready' || !s.url) {
      state.waiting = true
      return
    }
    state.waiting = false
    audio.src = s.url
    audio.playbackRate = state.rate
    audio.play().catch(() => (state.playing = false))
  }

  /** Synthesises pending sentences one at a time, in order. */
  async function synthesize() {
    if (synthBusy) return
    synthBusy = true
    const myRun = run
    try {
      for (;;) {
        if (myRun !== run) return
        const s = state.sentences.find((x) => x.status === 'pending')
        if (!s) return
        try {
          const r = await api<{ audio: string }>('/api/speech', {
            method: 'POST',
            body: JSON.stringify({ text: s.text, voice: state.voice }),
          })
          if (myRun !== run) return
          s.url = r.audio
          s.status = 'ready'
        } catch (e) {
          if (myRun !== run) return
          s.status = 'error'
          state.error = e instanceof Error ? e.message : 'Voice failed'
        }
        tryPlay()
      }
    } finally {
      synthBusy = false
      if (myRun === run && state.sentences.some((x) => x.status === 'pending')) void synthesize()
    }
  }

  /** Begin speaking a new text for `owner`; `done` runs after the last sentence. */
  function start(owner: string, done?: () => void) {
    stop()
    run += 1
    state.owner = owner
    onDone = done ?? null
  }

  /** Speak `text` first, before the answer (a short opener while the answer is being written). */
  function lead(text: string) {
    const t = clean(text)
    if (!state.owner || !t) return
    state.sentences.push({ text: t, status: 'pending', lead: true })
    void synthesize()
  }

  /** Give the text so far; `final` when the answer is complete. */
  function feed(text: string, final: boolean) {
    if (!state.owner || state.finalized) return
    const atLineStart = state.used === 0 || text[state.used - 1] === '\n'
    const { sentences, lines, used } = splitComplete(text.slice(state.used), final, atLineStart)
    state.used += used
    sentences.forEach((t, k) => state.sentences.push({ text: t, status: 'pending', line: lines[k] }))
    if (final) state.finalized = true
    if (sentences.length) void synthesize()
    tryPlay()
  }

  function pause() {
    state.paused = true
    audio.pause()
  }

  function resume() {
    state.paused = false
    if (audio.src && audio.paused && audio.currentTime > 0 && !audio.ended) {
      audio.playbackRate = state.rate
      audio.play().catch(() => undefined)
    } else tryPlay()
  }

  function seek(i: number) {
    const s = state.sentences[i]
    if (!s || s.status !== 'ready') return
    for (let k = 0; k < state.sentences.length; k++) {
      const x = state.sentences[k]
      if (x.status === 'done' || x.status === 'ready') x.status = k < i ? 'done' : 'ready'
    }
    state.current = i
    state.paused = false
    audio.pause()
    audio.removeAttribute('src')
    tryPlay()
  }

  function replaySentence() {
    seek(Math.min(state.current, state.sentences.length - 1))
  }

  function stop() {
    run += 1
    onDone = null
    audio.pause()
    audio.removeAttribute('src')
    audio.load()
    Object.assign(state, { owner: '', sentences: [], current: 0, used: 0, finalized: false, playing: false, paused: false, waiting: false, error: '' })
  }

  function setVoice(v: string) {
    // Sentences not yet turned into audio use the new voice.
    state.voice = v
    localStorage.setItem(VOICE_KEY, v)
  }

  function setRate(r: number) {
    state.rate = r
    localStorage.setItem(RATE_KEY, String(r))
    audio.playbackRate = r
  }

  return { state, start, lead, feed, pause, resume, seek, replaySentence, stop, setVoice, setRate }
}

export type LiveSpeech = ReturnType<typeof useLiveSpeech>
