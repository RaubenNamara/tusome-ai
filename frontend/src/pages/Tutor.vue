<script setup lang="ts">
/**
 * The tutor panel shown beside Tusome's eNotes and eLibrary readers (in a frame there).
 *
 * Tusome (the parent page) sends what the person is reading by window.postMessage:
 *   { source: 'tusome', type: 'explain', mode, selection, context, meta: { kind, title, subject, class_level, page }, image? }
 * image: a picture of the page (data: URL), sent when the page has no text of its own (its words
 * are part of a picture); the words are read off it first (/api/tutor/read-page).
 * Messages are accepted only from Tusome's addresses (TUSOME_ORIGINS on the server). The panel
 * tells Tusome it is ready ({ source: 'tusome-ai', type: 'ready' }) and when the person closes it.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import FeedbackButtons from '../components/FeedbackButtons.vue'
import LiveText from '../components/LiveText.vue'
import SaveAs from '../components/SaveAs.vue'
import SpeechControls from '../components/SpeechControls.vue'
import SpokenText from '../components/SpokenText.vue'
import { api, auth, isStaff, streamMessage, streamPost, type Message, type StreamEvent } from '../lib/api'
import { assistant } from '../lib/assistant'
import { formatAnswer } from '../lib/format'
import { useLiveSpeech } from '../lib/liveSpeech'
import { useSpeech } from '../lib/speech'

type Mode = 'explain' | 'simpler' | 'example' | 'quiz' | 'teach' | 'wholepage'
interface Meta { kind: 'enote' | 'library'; title?: string; subject?: string | null; class_level?: string | null; page?: number | null; page_id?: number | null }
interface Request { mode: Mode; selection: string; context: string; meta: Meta }

const player = useSpeech()
const live = useLiveSpeech()
const origins = ref<string[]>([])
const current = ref<Request | null>(null)
const noText = ref(false)
const reading = ref(false) // reading the words off a picture of the page
let readSeq = 0
const conversationId = ref<number | null>(null)
const thread = ref<Message[]>([])
const busy = ref(false)
const error = ref('')
const followUp = ref('')
const panel = ref<HTMLElement | null>(null)
const SPEAK_KEY = 'tusome_ai_speak_live'
const speakLive = ref(localStorage.getItem(SPEAK_KEY) !== '0')
let abort: AbortController | null = null

// Listen: reads the words on the page aloud, as they are, without explaining them.
const PAGE_OWNER = 'tp-page'
const listenText = ref('') // the whole page, when Tusome asked for Listen (it can be longer than an explain request)
const pageMine = computed(() => player.state.owner === PAGE_OWNER)
function listenPage() {
  const text = listenText.value || current.value?.selection || ''
  if (!text) return
  if (pageMine.value && player.state.playing) { player.pause(); return }
  live.stop() // one voice at a time: the explanation stops talking while the page is read
  player.play(PAGE_OWNER, text)
}

// One to three words is a term: shown large at the top like a dictionary entry, and the server
// answers with its meaning (documents.py is_term)
const term = computed(() => {
  const r = current.value
  if (!r || r.mode === 'wholepage') return ''
  const s = r.selection.trim()
  return s.length <= 40 && s.split(/\s+/).length <= 3 && /\p{L}/u.test(s) && !/[\d=+*/^<>]/.test(s) ? s : ''
})

// Its card stands for the first question, which would only say the same word again
const asWord = computed(() => !!term.value && current.value?.mode === 'explain')

const LABEL: Record<Mode, string> = {
  explain: 'Explain', simpler: 'Explain more simply', example: 'Give examples of', quiz: 'Quiz me on', teach: 'How do I teach', wholepage: 'Explain the page',
}
// Small line icons for the quick-action chips (24x24 paths)
const CHIP_ICON: Record<Mode, string> = {
  explain: 'M9 18h6M10 22h4M12 2a7 7 0 00-4 12.7V17h8v-2.3A7 7 0 0012 2z',
  wholepage: 'M9 18h6M10 22h4M12 2a7 7 0 00-4 12.7V17h8v-2.3A7 7 0 0012 2z',
  simpler: 'M4 6h16M4 12h10M4 18h6',
  example: 'M12 21s-7-6.1-7-11a7 7 0 0114 0c0 4.9-7 11-7 11zM12 12.5a2.5 2.5 0 100-5 2.5 2.5 0 000 5z',
  quiz: 'M9.1 9a3 3 0 015.8 1c0 2-3 3-3 3M12 17h.01M12 22a10 10 0 100-20 10 10 0 000 20z',
  teach: 'M2 7l10-4 10 4-10 4L2 7zM6 9v5c0 1.7 2.7 3 6 3s6-1.3 6-3V9',
}
const modes = computed(() => {
  const m: { id: Mode; label: string }[] = [
    // On a whole page (the Explain button on each page), Explain goes over the whole page again
    { id: current.value?.mode === 'wholepage' ? 'wholepage' : 'explain', label: 'Explain' }, { id: 'simpler', label: 'Simpler' },
    { id: 'example', label: 'Example' }, { id: 'quiz', label: 'Quiz me' },
  ]
  if (isStaff(auth.user?.role)) m.push({ id: 'teach', label: 'How to teach' })
  return m
})
const sourceLine = computed(() => {
  const m = current.value?.meta
  if (!m) return ''
  const what = m.kind === 'library' ? 'Book' : 'eNote'
  return [`${what}: ${m.title || 'untitled'}`, m.page ? `page ${m.page}` : ''].filter(Boolean).join(' · ')
})

function tell(type: 'ready' | 'close') {
  for (const o of origins.value) window.parent.postMessage({ source: 'tusome-ai', type }, o)
}

function scrollDown() {
  // A word's meaning is short: keep its card in view above it
  if (asWord.value && thread.value.length <= 2) return
  nextTick(() => panel.value?.scrollTo({ top: panel.value.scrollHeight }))
}

async function run(send: (onEvent: (e: StreamEvent) => void, signal: AbortSignal) => Promise<void>, shown: string, intro = '') {
  error.value = ''
  busy.value = true
  player.stop()
  live.stop()
  const now = new Date().toISOString()
  thread.value.push({ id: -1, sender: 'user', content: shown, created_at: now })
  thread.value.push({ id: -2, sender: 'assistant', content: '', created_at: now })
  const reply = thread.value[thread.value.length - 1]
  const owner = `tp-${thread.value.length - 1}`
  if (speakLive.value) {
    live.start(owner, () => live.stop())
    // A short spoken opener, so the voice starts as soon as the button is pressed while the
    // first sentence of the answer is still being written.
    if (intro) live.lead(intro)
  }
  scrollDown()
  abort = new AbortController()
  try {
    await send((e) => {
      if (e.type === 'start') conversationId.value = e.conversation_id
      else if (e.type === 'delta') {
        reply.content += e.text
        if (live.state.owner === owner) live.feed(reply.content, false)
        scrollDown()
      } else if (e.type === 'done') {
        reply.id = e.message_id
        if (live.state.owner === owner) live.feed(reply.content, true)
      } else if (e.type === 'error') {
        error.value = e.message
        thread.value = thread.value.filter((m) => m !== reply)
      }
    }, abort.signal)
  } catch (e) {
    if (!(e instanceof DOMException && e.name === 'AbortError')) error.value = e instanceof Error ? e.message : 'That did not work. Please try again.'
    if (!reply.content) thread.value = thread.value.filter((m) => m !== reply)
    if (live.state.owner === owner) live.feed(reply.content, true)
  } finally {
    busy.value = false
    abort = null
  }
}

function explain(mode: Mode, fresh = false) {
  const r = current.value
  if (!r || busy.value) return
  if (fresh) {
    conversationId.value = null
    thread.value = []
  }
  const short = r.selection.length > 140 ? `${r.selection.slice(0, 140)}...` : r.selection
  const pageName = r.meta.page ? `page ${r.meta.page}` : 'this page'
  const shown = mode === 'wholepage' ? `Explain ${pageName}`
    : mode === 'explain' && term.value ? `What does "${short}" mean?`
    : `${LABEL[mode]}: "${short}"`
  run(
    (onEvent, signal) =>
      streamPost('/api/tutor/explain', {
        mode, selection: r.selection, context: r.context, conversation_id: conversationId.value,
        source: { kind: r.meta.kind, title: r.meta.title ?? '', subject: r.meta.subject ?? null,
                  class_level: r.meta.class_level ?? null, page: r.meta.page ?? null,
                  page_id: Number.isInteger(r.meta.page_id) && (r.meta.page_id as number) > 0 ? r.meta.page_id : null },
      }, onEvent, signal),
    shown,
    introFor(mode, pageName),
  )
}

const INTROS: Partial<Record<Mode, string[]>> = {
  explain: ['Here is what this means.', 'Let me explain this.', 'Okay, here is the idea.'],
  simpler: ['Let me say it more simply.', 'Here it is in simpler words.'],
  example: ['Here are some examples.', 'Let me give you an example.'],
  quiz: ['Here are some questions for you.', 'Let us test what you know.'],
}
function introFor(mode: Mode, pageName: string): string {
  if (mode === 'explain' && term.value) return `${term.value}.`
  if (mode === 'wholepage') return pick([`Let us go through ${pageName}.`, `Okay, here is ${pageName} explained.`, `Let me take you through ${pageName}.`])
  const list = INTROS[mode]
  return list ? pick(list) : ''
}
function pick(list: string[]): string {
  return list[Math.floor(Math.random() * list.length)]
}

function askFollowUp() {
  const q = followUp.value.trim()
  if (!q || !conversationId.value || busy.value) return
  followUp.value = ''
  const id = conversationId.value
  run((onEvent, signal) => streamMessage(id, q, onEvent, signal), q)
}

function onMessage(e: MessageEvent) {
  if (!origins.value.includes(e.origin)) return // only Tusome may ask
  const d = e.data as Partial<Request & { source: string; type: string; image: string }> | null
  if (!d || d.source !== 'tusome' || d.type !== 'explain') return
  const selection = String(d.selection ?? '').trim().slice(0, 3000)
  const meta = (d.meta ?? { kind: 'enote' }) as Meta
  abort?.abort()
  player.stop()
  live.stop()
  const seq = ++readSeq
  reading.value = false
  const image = typeof d.image === 'string' && d.image.startsWith('data:image/') ? d.image : ''
  if (!selection && image) {
    noText.value = false
    thread.value = []
    current.value = { mode: 'wholepage', selection: '', context: '', meta: { ...meta, kind: meta.kind === 'library' ? 'library' : 'enote' } }
    reading.value = true
    api<{ text: string }>('/api/tutor/read-page', { method: 'POST', body: JSON.stringify({ image }) })
      .then((r) => {
        if (seq !== readSeq) return // something else was asked meanwhile
        reading.value = false
        onMessage(new MessageEvent('message', { origin: e.origin, data: { ...d, image: undefined, selection: r.text, context: r.text } }))
      })
      .catch((err) => {
        if (seq !== readSeq) return
        reading.value = false
        error.value = err instanceof Error ? err.message : 'Could not read the page'
      })
    return
  }
  if (!selection) {
    noText.value = true
    current.value = { mode: 'explain', selection: '', context: '', meta }
    thread.value = []
    return
  }
  noText.value = false
  listenText.value = ''
  if ((d.mode as string) === 'listen') {
    // Listen on the page: read it aloud as written, nothing is explained until asked
    const whole = String(d.context ?? '').trim() || selection
    listenText.value = whole.slice(0, 12000)
    current.value = { mode: 'wholepage', selection: whole.slice(0, 3000), context: whole.slice(0, 8000), meta: { ...meta, kind: meta.kind === 'library' ? 'library' : 'enote' } }
    thread.value = []
    conversationId.value = null
    error.value = ''
    setTimeout(() => { player.stop(); listenPage() }, 0)
    return
  }
  const mode = (['explain', 'simpler', 'example', 'quiz', 'teach', 'wholepage'] as Mode[]).includes(d.mode as Mode) ? (d.mode as Mode) : 'explain'
  current.value = { mode, selection, context: String(d.context ?? '').slice(0, 8000), meta: { ...meta, kind: meta.kind === 'library' ? 'library' : 'enote' } }
  // busy is false after abort's finally runs; wait a tick so the new request is not refused
  setTimeout(() => explain(mode, true), 0)
}

watch(speakLive, (v) => {
  localStorage.setItem(SPEAK_KEY, v ? '1' : '0')
  if (!v && live.state.owner.startsWith('tp-')) live.stop()
})
watch(() => player.state.owner, (o) => { if (o) live.stop() })

onMounted(async () => {
  window.addEventListener('message', onMessage)
  try {
    origins.value = (await api<{ origins: string[] }>('/api/auth/tusome')).origins ?? []
  } catch {
    origins.value = []
  }
  tell('ready')
})
onBeforeUnmount(() => {
  window.removeEventListener('message', onMessage)
  abort?.abort()
  player.stop()
  live.stop()
})
</script>

<template>
  <div class="tutor-page tp">
    <!-- Header: who is explaining, the voice switch, close -->
    <header class="tp-head">
      <div class="tp-id">
        <span class="tp-avatar" :class="{ speaking: live.state.playing, busy }" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor"><path d="M12 2l1.8 5.2L19 9l-5.2 1.8L12 16l-1.8-5.2L5 9l5.2-1.8L12 2zm6 11l.9 2.6 2.6.9-2.6.9L18 20l-.9-2.6-2.6-.9 2.6-.9L18 13zM6 15l.7 1.8 1.8.7-1.8.7L6 20l-.7-1.8-1.8-.7 1.8-.7L6 15z" /></svg>
        </span>
        <div class="tp-id-text">
          <div class="tp-name">{{ assistant.info?.name ?? 'Tutor' }}</div>
          <div class="tp-role"><span class="tp-dot" :class="{ on: busy || live.state.playing }"></span>{{ busy ? 'Writing...' : live.state.playing ? 'Speaking' : 'AI Explainer' }}</div>
        </div>
      </div>
      <div class="tp-head-actions">
        <button
          class="tp-icon"
          :class="{ active: speakLive }"
          :title="speakLive ? 'Voice on: reads each sentence as it is written' : 'Voice off'"
          :aria-pressed="speakLive"
          aria-label="Read answers aloud"
          @click="speakLive = !speakLive"
        >
          <svg v-if="speakLive" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11 5L6 9H2v6h4l5 4V5z" /><path d="M15.5 8.5a5 5 0 010 7M18.5 5.5a9 9 0 010 13" /></svg>
          <svg v-else viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11 5L6 9H2v6h4l5 4V5z" /><path d="M22 9l-6 6M16 9l6 6" /></svg>
        </button>
        <button class="tp-icon" title="Close" aria-label="Close" @click="tell('close')">
          <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="2" stroke-linecap="round" /></svg>
        </button>
      </div>
    </header>

    <!-- What is being read -->
    <div v-if="current && sourceLine" class="tp-source">
      <span class="tp-source-icon" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 4h7a3 3 0 013 3v13a2 2 0 00-2-2H2zM22 4h-7a3 3 0 00-3 3v13a2 2 0 012-2h8z" /></svg>
      </span>
      <span class="tp-source-title">{{ current.meta.title || 'Untitled' }}</span>
      <span v-if="current.meta.page" class="tp-page">Page {{ current.meta.page }}</span>
      <button
        v-if="current.selection && !reading && !term"
        class="tp-listen"
        :class="{ on: pageMine && player.state.playing }"
        :disabled="pageMine && player.state.loading"
        :title="pageMine && player.state.playing ? 'Pause reading the page' : 'Listen: read the words on this page aloud'"
        @click="listenPage"
      >
        <svg v-if="pageMine && player.state.playing" viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true"><path d="M7 5h4v14H7zM13 5h4v14h-4z" /></svg>
        <svg v-else viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 5L6 9H2v6h4l5 4V5z" /><path d="M15.5 8.5a5 5 0 010 7" /></svg>
        {{ pageMine && player.state.loading ? 'Preparing...' : pageMine && player.state.playing ? 'Pause' : pageMine && player.state.sentences.length ? 'Resume' : 'Listen' }}
      </button>
    </div>
    <!-- Reading the page aloud: the words light up as they are read -->
    <div v-if="current && !term && pageMine && player.state.sentences.length" class="tp-pageread">
      <div class="tp-pageread-head">
        <span>Reading this page aloud</span>
        <button class="tp-vbtn" title="Replay sentence" aria-label="Replay sentence" @click="player.replaySentence()">
          <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12a9 9 0 103-6.7L3 8" /><path d="M3 3v5h5" /></svg>
        </button>
        <button class="tp-vbtn" title="Stop" aria-label="Stop" @click="player.stop()">
          <svg viewBox="0 0 24 24" width="13" height="13" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="2" /></svg>
        </button>
      </div>
      <div class="tp-pageread-text"><SpokenText :player="player" /></div>
    </div>

    <!-- Voice: now speaking -->
    <Transition name="tp-drop">
    <div v-if="live.state.owner.startsWith('tp-')" class="tp-voice">
      <span class="tp-eq" :class="{ paused: live.state.paused || !live.state.playing }" aria-hidden="true"><i></i><i></i><i></i><i></i></span>
      <span class="tp-voice-text">{{ live.state.paused ? 'Paused' : live.state.playing ? 'Reading aloud' : 'Getting ready...' }}</span>
      <div class="tp-voice-btns">
        <button v-if="live.state.paused" class="tp-vbtn main" title="Continue" aria-label="Continue" @click="live.resume()">
          <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor"><path d="M7 5v14l12-7z" /></svg>
        </button>
        <button v-else class="tp-vbtn main" title="Pause" aria-label="Pause" @click="live.pause()">
          <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor"><path d="M7 5h4v14H7zM13 5h4v14h-4z" /></svg>
        </button>
        <button class="tp-vbtn" title="Replay sentence" aria-label="Replay sentence" :disabled="!live.state.sentences.length" @click="live.replaySentence()">
          <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12a9 9 0 103-6.7L3 8" /><path d="M3 3v5h5" /></svg>
        </button>
        <button class="tp-vbtn" title="Stop voice" aria-label="Stop voice" @click="live.stop()">
          <svg viewBox="0 0 24 24" width="13" height="13" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="2" /></svg>
        </button>
      </div>
    </div>
    </Transition>

    <!-- The conversation -->
    <main ref="panel" class="tp-body">
      <div v-if="!current" class="tp-empty">
        <span class="tp-empty-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="26" height="26" fill="currentColor"><path d="M12 2l1.8 5.2L19 9l-5.2 1.8L12 16l-1.8-5.2L5 9l5.2-1.8L12 2zm6 11l.9 2.6 2.6.9-2.6.9L18 20l-.9-2.6-2.6-.9 2.6-.9L18 13z" /></svg>
        </span>
        <h2>Ask me about what you are reading</h2>
        <ul class="tp-how">
          <li><strong>A word</strong><span>Double-click it, or press and hold it on a phone, then choose Explain this word.</span></li>
          <li><strong>A statement</strong><span>Select it, then choose Explain this, Simpler or Example.</span></li>
          <li><strong>A whole eNote page</strong><span>Press AI Explainer at the top of the page.</span></li>
        </ul>
      </div>

      <template v-else>
        <div v-if="term && !reading" class="tp-term">
          <span class="tp-term-word">{{ term }}</span>
          <button class="tp-term-say" :aria-label="`Hear ${term}`" :disabled="pageMine && player.state.loading" @click="listenPage">
            <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 5L6 9H2v6h4l5 4V5z" /><path d="M15.5 8.5a5 5 0 010 7" /></svg>
          </button>
        </div>
        <details v-else-if="current.selection && !reading" class="tp-quote">
          <summary>
            <span class="tp-quote-label">{{ current.mode === 'wholepage' ? 'Text on this page' : 'Selected text' }}</span>
            <span class="tp-quote-peek">{{ current.selection.slice(0, 140) }}</span>
          </summary>
          <p>{{ current.selection.length > 1500 ? current.selection.slice(0, 1500) + '...' : current.selection }}</p>
        </details>

        <div v-if="reading" class="tp-status">
          <span class="tp-scan" aria-hidden="true"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M3 7V5a2 2 0 012-2h2M17 3h2a2 2 0 012 2v2M21 17v2a2 2 0 01-2 2h-2M7 21H5a2 2 0 01-2-2v-2M7 12h10" /></svg></span>
          Reading the words on this page...
        </div>
        <div v-else-if="noText" class="tp-warn">
          This page has no text the tutor can read: it is probably a picture. Try another page, or type your question about it below.
        </div>

        <div v-for="(m, i) in thread" :key="i" class="tp-msg" :class="[m.sender, { 'tp-msg-none': i === 0 && asWord, 'tp-msg-word': i === 1 && asWord }]">
          <div v-if="m.sender === 'user'" class="tp-ask">{{ m.content }}</div>
          <div v-else class="tp-answer" :class="{ live: live.state.owner === `tp-${i}` }">
            <div class="tp-answer-head">
              <span class="tp-mini" aria-hidden="true"><svg viewBox="0 0 24 24" width="11" height="11" fill="currentColor"><path d="M12 2l1.8 5.2L19 9l-5.2 1.8L12 16l-1.8-5.2L5 9l5.2-1.8L12 2z" /></svg></span>
              {{ assistant.info?.name ?? 'Tutor' }}
            </div>
            <div v-if="!m.content" class="tp-thinking" aria-label="Thinking">
              <span class="tp-thinking-label">Thinking<span class="tp-ellipsis"><i>.</i><i>.</i><i>.</i></span></span>
              <span class="tp-skel" style="width: 92%"></span>
              <span class="tp-skel" style="width: 78%"></span>
              <span class="tp-skel" style="width: 55%"></span>
            </div>
            <LiveText v-else-if="live.state.owner === `tp-${i}`" :live="live" :text="m.content" />
            <SpokenText v-else-if="player.state.owner === `tpm-${i}` && player.state.sentences.length" :player="player" />
            <div v-else class="tp-md" v-html="formatAnswer(m.content)"></div>
            <div v-if="m.id > 0" class="tp-answer-foot">
              <SpeechControls :player="player" :owner="`tpm-${i}`" :text="m.content" />
              <div class="answer-actions"><FeedbackButtons :message-id="m.id" /><SaveAs :message-id="m.id" /></div>
            </div>
          </div>
        </div>
        <p v-if="error" class="tp-warn" role="alert">{{ error }}</p>
      </template>
    </main>

    <!-- Quick actions and a follow-up question -->
    <footer class="tp-foot">
      <div v-if="current && !noText && !reading" class="tp-chips">
        <button v-for="(m, k) in modes" :key="m.id" class="tp-chip" :style="{ animationDelay: `${k * 50}ms` }" :disabled="busy" @click="explain(m.id)">
          <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="CHIP_ICON[m.id]" /></svg>
          {{ m.label }}
        </button>
      </div>
      <form class="tp-compose" @submit.prevent="askFollowUp">
        <input v-model="followUp" aria-label="Follow-up question" :disabled="!conversationId || busy" maxlength="2000" :placeholder="conversationId ? 'Ask a follow-up question...' : 'Ask after the first explanation'" />
        <button class="tp-send" :disabled="!followUp.trim() || !conversationId || busy" title="Ask" aria-label="Ask">
          <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5M6 11l6-6 6 6" /></svg>
        </button>
      </form>
    </footer>
  </div>
</template>
