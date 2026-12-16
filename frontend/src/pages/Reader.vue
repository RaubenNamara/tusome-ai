<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import FeedbackButtons from '../components/FeedbackButtons.vue'
import SaveAs from '../components/SaveAs.vue'
import SpeechControls from '../components/SpeechControls.vue'
import SpokenText from '../components/SpokenText.vue'
import { api, auth, isStaff, streamMessage, streamPost, type Message, type NoteDetail, type StreamEvent } from '../lib/api'
import { formatAnswer } from '../lib/format'
import { assistant } from '../lib/assistant'
import { useLesson } from '../lib/lesson'
import { useLiveSpeech } from '../lib/liveSpeech'
import LiveText from '../components/LiveText.vue'
import { useSpeech, VOICES } from '../lib/speech'

type Mode = 'explain' | 'simpler' | 'example' | 'quiz' | 'teach'

const route = useRoute()
const note = ref<NoteDetail | null>(null)
const error = ref('')
const player = useSpeech()
// Speaks text while the AI is still writing it (lesson, and the tutor
// panel when "Speak as it writes" is on).
const live = useLiveSpeech()
const { lesson, start: startLesson, pause: pauseLesson, resume: resumeLesson, goTo, retry, stop: stopLesson, ask } =
  useLesson(live, player)
const SPEAK_KEY = 'tusome_ai_speak_live'
const speakLive = ref(localStorage.getItem(SPEAK_KEY) !== '0')
watch(speakLive, (v) => {
  localStorage.setItem(SPEAK_KEY, v ? '1' : '0')
  if (!v && live.state.owner.startsWith('t-')) live.stop()
})
const lessonPage = ref(1)
const lessonQuestion = ref('')

const pages = computed(() => [...new Set(note.value?.paragraphs.map((p) => p.page) ?? [])])
const lessonStep = computed(() => (lesson.active ? lesson.steps[lesson.current] : null))
const lessonSpeaking = computed(() => live.state.owner.startsWith('lesson-'))

function setVoice(v: string) {
  live.setVoice(v)
  player.setVoice(v)
}
function setRate(r: number) {
  live.setRate(r)
  player.setRate(r)
}

function teachPage() {
  if (!note.value) return
  closePanel()
  startLesson(note.value, lessonPage.value)
}

function stepLabel(k: number) {
  const s = lesson.steps[k]
  if (!s) return ''
  if (s.kind === 'overview') return 'Overview'
  const n = lesson.steps.filter((x) => x.kind === 'part').length
  const at = lesson.steps.slice(0, k + 1).filter((x) => x.kind === 'part').length
  return `Part ${at} of ${n}`
}

function paraInLesson(i: number) {
  const s = lessonStep.value
  return !lesson.finished && !!s && s.kind === 'part' && s.paras.includes(i)
}

function askInLesson() {
  const q = lessonQuestion.value.trim()
  if (!q) return
  lessonQuestion.value = ''
  ask(q)
}

function quizPage() {
  if (!note.value) return
  const idx = note.value.paragraphs.map((p, i) => ({ ...p, i })).filter((p) => p.page === lesson.page)
  const text = idx.map((p) => p.text).join(' ').slice(0, 3000)
  stopLesson()
  explain('quiz', { p: idx[0]?.i ?? 0, text }, true)
}

// Keep the paragraph being taught in view.
watch(
  () => [lesson.active, lesson.current] as const,
  () => {
    const s = lessonStep.value
    if (!s || s.kind !== 'part') return
    nextTick(() => pageEl.value?.querySelector(`[data-para="${s.paras[0]}"]`)?.scrollIntoView({ block: 'center', behavior: 'smooth' }))
  },
)
// Another Listen button took over the audio: treat the lesson as paused.
watch(
  () => player.state.owner,
  (o) => {
    if (o && lesson.active && !lesson.paused) pauseLesson()
    if (o && live.state.owner.startsWith('t-')) live.stop()
  },
)

// Selection toolbar
const pageEl = ref<HTMLElement | null>(null)
const toolbar = ref<{ x: number; y: number; p: number; text: string } | null>(null)

// The passage being explained, and the tutor conversation about it
const focus = ref<{ p: number; text: string } | null>(null)
const conversationId = ref<number | null>(null)
const thread = ref<Message[]>([])
const busy = ref(false)
const followUp = ref('')
const panel = ref<HTMLElement | null>(null)
let abort: AbortController | null = null

const modes = computed(() => {
  const m: { id: Mode; label: string }[] = [
    { id: 'explain', label: 'Explain' },
    { id: 'simpler', label: 'Simpler' },
    { id: 'example', label: 'Example' },
    { id: 'quiz', label: 'Quiz me' },
  ]
  if (isStaff(auth.user?.role)) m.push({ id: 'teach', label: 'How to teach' })
  return m
})

async function load() {
  try {
    note.value = await api<NoteDetail>(`/api/documents/${route.params.id}`)
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Could not open the note'
  }
}

function onSelect() {
  // Wait a tick so the browser has finished updating the selection.
  setTimeout(() => {
    const sel = window.getSelection()
    const text = sel?.toString().trim() ?? ''
    if (!sel || !text || sel.rangeCount === 0 || !pageEl.value) {
      toolbar.value = null
      return
    }
    const range = sel.getRangeAt(0)
    const startEl = (range.startContainer.nodeType === 1 ? range.startContainer : range.startContainer.parentElement) as HTMLElement | null
    const para = startEl?.closest<HTMLElement>('[data-p]')
    if (!para || !pageEl.value.contains(para)) {
      toolbar.value = null
      return
    }
    const box = range.getBoundingClientRect()
    const host = pageEl.value.getBoundingClientRect()
    toolbar.value = {
      x: Math.max(8, box.left - host.left + box.width / 2),
      y: box.top - host.top + pageEl.value.scrollTop - 12,
      p: Number(para.dataset.p),
      text: text.slice(0, 3000),
    }
  })
}

function scrollPanel() {
  nextTick(() => panel.value?.scrollTo({ top: panel.value.scrollHeight }))
}

async function run(send: (onEvent: (e: StreamEvent) => void, signal: AbortSignal) => Promise<void>, shown: string) {
  error.value = ''
  busy.value = true
  player.stop()
  live.stop()
  const now = new Date().toISOString()
  thread.value.push({ id: -1, sender: 'user', content: shown, created_at: now })
  thread.value.push({ id: -2, sender: 'assistant', content: '', created_at: now })
  const reply = thread.value[thread.value.length - 1]
  const liveOwner = `t-${thread.value.length - 1}`
  // When the last sentence has been spoken, show the formatted answer again.
  if (speakLive.value) live.start(liveOwner, () => live.stop())
  scrollPanel()
  abort = new AbortController()
  try {
    await send((e) => {
      if (e.type === 'start') conversationId.value = e.conversation_id
      else if (e.type === 'delta') {
        reply.content += e.text
        if (live.state.owner === liveOwner) live.feed(reply.content, false)
        scrollPanel()
      } else if (e.type === 'done') {
        reply.id = e.message_id
        if (live.state.owner === liveOwner) live.feed(reply.content, true)
      }
      else if (e.type === 'error') {
        error.value = e.message
        thread.value = thread.value.filter((m) => m !== reply)
      }
    }, abort.signal)
  } catch (e) {
    if (!(e instanceof DOMException && e.name === 'AbortError')) error.value = e instanceof Error ? e.message : 'Failed'
    if (!reply.content) thread.value = thread.value.filter((m) => m !== reply)
    if (live.state.owner === liveOwner) live.feed(reply.content, true)
  } finally {
    busy.value = false
    abort = null
  }
}

const LABEL: Record<Mode, string> = {
  explain: 'Explain',
  simpler: 'Explain more simply',
  example: 'Give examples of',
  quiz: 'Quiz me on',
  teach: 'How do I teach',
}

function explain(mode: Mode, target?: { p: number; text: string }, fresh = false) {
  const t = target ?? focus.value
  if (!t || busy.value) return
  if (lesson.active) stopLesson()
  if (fresh || !focus.value || focus.value.text !== t.text) {
    // A new passage starts a new tutor conversation.
    conversationId.value = null
    thread.value = []
  }
  focus.value = { p: t.p, text: t.text }
  toolbar.value = null
  window.getSelection()?.removeAllRanges()
  const short = t.text.length > 140 ? `${t.text.slice(0, 140)}...` : t.text
  run(
    (onEvent, signal) =>
      streamPost(
        `/api/documents/${note.value!.id}/explain`,
        { paragraph_index: t.p, selection: t.text, mode, conversation_id: conversationId.value },
        onEvent,
        signal,
      ),
    `${LABEL[mode]}: "${short}"`,
  )
}

function askFollowUp() {
  const q = followUp.value.trim()
  if (!q || !conversationId.value || busy.value) return
  followUp.value = ''
  const id = conversationId.value
  run((onEvent, signal) => streamMessage(id, q, onEvent, signal), q)
}

function closePanel() {
  if (live.state.owner.startsWith('t-')) live.stop()
  abort?.abort()
  player.stop()
  focus.value = null
  thread.value = []
  conversationId.value = null
}

// Paragraph text with the explained selection marked.
function parts(i: number, text: string) {
  const f = focus.value
  if (!f || f.p !== i) return null
  const at = text.indexOf(f.text)
  if (at === -1) return { before: '', mark: text, after: '' }
  return { before: text.slice(0, at), mark: f.text, after: text.slice(at + f.text.length) }
}

function onKey(e: KeyboardEvent) {
  if (e.key === 'Escape') toolbar.value = null
}

onMounted(() => {
  load()
  document.addEventListener('keydown', onKey)
})
onBeforeUnmount(() => {
  document.removeEventListener('keydown', onKey)
  abort?.abort()
  stopLesson()
  live.stop()
  player.stop()
})
</script>

<template>
  <div class="reader" :class="{ 'with-panel': focus || lesson.active }">
    <section ref="pageEl" class="note-page" @mouseup="onSelect" @keyup="onSelect" @touchend="onSelect">
      <div class="paper-wrap">
      <RouterLink to="/notes" class="back">
        <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="M15 18l-6-6 6-6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>
        All notes
      </RouterLink>
      <p v-if="error && !note" class="error">{{ error }}</p>
      <article v-if="note" class="paper">
        <header class="note-head">
          <div class="tags">
            <span v-if="note.subject" class="tag">{{ note.subject }}</span>
            <span v-if="note.class_level" class="tag">{{ note.class_level }}</span>
            <span class="tag quiet">{{ note.paragraphs.length }} paragraphs</span>
          </div>
          <h1>{{ note.title }}</h1>
          <div class="teach-bar">
            <button class="teach-btn" :disabled="lesson.active && !lesson.finished" @click="teachPage">
              <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M8 5v14l11-7z" fill="currentColor"/></svg>
              {{ lesson.active && !lesson.finished ? 'Lesson in progress' : 'Teach me this page' }}
            </button>
            <label v-if="pages.length > 1" class="inline">
              Page
              <select v-model="lessonPage">
                <option v-for="pg in pages" :key="pg" :value="pg">{{ pg }}</option>
              </select>
            </label>
            <span class="hint">or select any text to have it explained</span>
          </div>
        </header>

        <div
          v-for="(para, i) in note.paragraphs"
          :key="i"
          :data-para="i"
          class="para"
          :class="{
            focused: focus?.p === i,
            reading: player.state.owner === `p-${i}`,
            'lesson-now': paraInLesson(i),
            'lesson-dim': lesson.active && !lesson.finished && para.page === lesson.page && lessonStep?.kind === 'part' && !paraInLesson(i),
          }"
        >
          <div class="para-tools">
            <SpeechControls :player="player" :owner="`p-${i}`" :text="para.text" compact />
            <button class="sc-btn" :disabled="busy" @click="explain('explain', { p: i, text: para.text }, true)">Explain paragraph</button>
            <span v-if="pages.length > 1" class="page-no">p.{{ para.page }}</span>
          </div>
          <SpokenText v-if="player.state.owner === `p-${i}` && player.state.sentences.length" :player="player" />
          <p v-else :data-p="i">
            <template v-if="parts(i, para.text)">{{ parts(i, para.text)!.before }}<mark>{{ parts(i, para.text)!.mark }}</mark>{{ parts(i, para.text)!.after }}</template>
            <template v-else>{{ para.text }}</template>
          </p>
        </div>

        <div v-if="toolbar" class="sel-toolbar" :style="{ left: `${toolbar.x}px`, top: `${toolbar.y}px` }" @mouseup.stop>
          <button v-for="m in modes" :key="m.id" @click="explain(m.id, toolbar!, true)">{{ m.label }}</button>
        </div>
      </article>
      </div>
    </section>

    <aside v-if="lesson.active" class="tutor-panel lesson-panel">
      <div class="panel-head">
        <div>
          <div class="eyebrow">Lesson<span v-if="pages.length > 1"> · page {{ lesson.page }}</span></div>
          <div class="panel-title">{{ note?.title }}</div>
        </div>
        <button class="icon-btn" title="End lesson" @click="stopLesson()">
          <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
        </button>
      </div>
      <div class="progress"><div class="progress-fill" :style="{ width: `${lesson.finished ? 100 : (lesson.current / Math.max(lesson.steps.length, 1)) * 100}%` }"></div></div>

      <div class="steps">
        <button
          v-for="(s, k) in lesson.steps"
          :key="k"
          class="step-dot"
          :class="{ now: k === lesson.current && !lesson.finished, done: k < lesson.current || lesson.finished }"
          :title="stepLabel(k)"
          @click="goTo(k)"
        >{{ s.kind === 'overview' ? 'i' : k + (lesson.steps[0]?.kind === 'overview' ? 0 : 1) }}</button>
      </div>

      <template v-if="!lesson.finished && lessonStep">
        <div class="step-label">{{ stepLabel(lesson.current) }}</div>
        <blockquote v-if="lessonStep.kind === 'part'" class="focus-quote">
          {{ lessonStep.text.length > 220 ? lessonStep.text.slice(0, 220) + '...' : lessonStep.text }}
        </blockquote>
        <div class="answer lesson-text">
          <div v-if="lessonStep.status === 'error'" class="error">
            Could not prepare this part. <button class="link" @click="retry">Try again</button>
          </div>
          <div v-else-if="!lessonStep.explanation" class="typing-row"><span class="thinking">Thinking</span><div class="typing"><span></span><span></span><span></span></div></div>
          <LiveText v-else-if="lessonSpeaking" :live="live" :text="lessonStep.explanation" />
          <div v-else v-html="formatAnswer(lessonStep.explanation)"></div>
          <p v-if="lessonSpeaking && live.state.waiting && !live.state.paused && lessonStep.explanation" class="voice-wait"><span class="spinner"></span>Voice is catching up...</p>
        </div>

        <div class="player-bar">
          <button class="round-btn" title="Previous part" :disabled="lesson.current === 0" @click="goTo(lesson.current - 1)">
            <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M6 6h2v12H6zM9.5 12L18 18V6z" fill="currentColor"/></svg>
          </button>
          <button class="round-btn" title="Replay this sentence" :disabled="!live.state.sentences.length" @click="live.replaySentence()">
            <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M12 5V2L7 6l5 4V7a5 5 0 1 1-5 5H5a7 7 0 1 0 7-7z" fill="currentColor"/></svg>
          </button>
          <button v-if="lesson.paused" class="play-btn" title="Continue" @click="resumeLesson()">
            <svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true"><path d="M8 5v14l11-7z" fill="currentColor"/></svg>
          </button>
          <button v-else class="play-btn" title="Pause" @click="pauseLesson()">
            <svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true"><path d="M7 5h4v14H7zM13 5h4v14h-4z" fill="currentColor"/></svg>
          </button>
          <button class="round-btn" title="Next part" :disabled="lesson.current >= lesson.steps.length - 1" @click="goTo(lesson.current + 1)">
            <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M16 6h2v12h-2zM6 18l8.5-6L6 6z" fill="currentColor"/></svg>
          </button>
        </div>
        <div class="lesson-controls">
          <select :value="live.state.voice" title="Voice" @change="setVoice(($event.target as HTMLSelectElement).value)">
            <option v-for="v in VOICES" :key="v.id" :value="v.id">{{ v.label }}</option>
          </select>
          <select :value="live.state.rate" title="Speed" @change="setRate(Number(($event.target as HTMLSelectElement).value))">
            <option :value="0.75">0.75x</option>
            <option :value="1">1x</option>
            <option :value="1.25">1.25x</option>
            <option :value="1.5">1.5x</option>
          </select>
          <FeedbackButtons v-if="lessonStep.messageId" :key="lessonStep.messageId" :message-id="lessonStep.messageId" />
        </div>
      </template>

      <div v-else-if="lesson.finished" class="lesson-done">
        <p><strong>Lesson finished.</strong> You went through the whole page.</p>
        <div class="row">
          <button class="primary" @click="quizPage">Quiz me on this page</button>
          <button class="secondary" @click="goTo(0)">Start again</button>
        </div>
      </div>

      <div v-for="(m, i) in lesson.followUps" :key="`f${i}`" class="tmsg" :class="m.sender">
        <div v-if="m.sender === 'user'" class="bubble">{{ m.content }}</div>
        <div v-else class="answer">
          <div v-if="!m.content" class="typing-row"><span class="thinking">Thinking</span><div class="typing"><span></span><span></span><span></span></div></div>
          <SpokenText v-else-if="player.state.owner === `lf-${i}` && player.state.sentences.length" :player="player" />
          <div v-else v-html="formatAnswer(m.content)"></div>
          <template v-if="m.id > 0">
            <SpeechControls :player="player" :owner="`lf-${i}`" :text="m.content" />
            <FeedbackButtons :message-id="m.id" />
          </template>
        </div>
      </div>
      <p v-if="lesson.error" class="error">{{ lesson.error }}</p>

      <form class="followup" @submit.prevent="askInLesson">
        <input v-model="lessonQuestion" :disabled="!lesson.conversationId || lesson.asking" maxlength="2000" placeholder="Stuck? Ask the tutor (the lesson pauses)" />
        <button class="primary" :disabled="!lessonQuestion.trim() || lesson.asking">Ask</button>
      </form>
    </aside>

    <aside v-else-if="focus" ref="panel" class="tutor-panel">
      <div class="panel-head">
        <div>
          <div class="eyebrow">{{ assistant.info?.name ?? 'Tutor' }}</div>
          <div class="panel-title">Explanation</div>
        </div>
        <div class="row">
          <label class="switch" title="Read each sentence aloud as soon as it is written">
            <input v-model="speakLive" type="checkbox" />
            <span class="switch-track"><span class="switch-dot"></span></span>
            Speak as it writes
          </label>
          <button class="icon-btn" title="Close" @click="closePanel">
            <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
          </button>
        </div>
      </div>
      <div v-if="live.state.owner.startsWith('t-')" class="live-bar">
        <button v-if="live.state.paused" class="sc-play" @click="live.resume()">&#9654; Continue</button>
        <button v-else class="sc-play" @click="live.pause()">&#10074;&#10074; Pause</button>
        <button class="sc-btn" :disabled="!live.state.sentences.length" @click="live.replaySentence()">Replay sentence</button>
        <button class="sc-btn" @click="live.stop()">Stop voice</button>
        <span v-if="live.state.waiting && !live.state.paused" class="muted small">voice catching up...</span>
      </div>
      <blockquote class="focus-quote">{{ focus.text.length > 300 ? focus.text.slice(0, 300) + '...' : focus.text }}</blockquote>

      <div v-for="(m, i) in thread" :key="i" class="tmsg" :class="m.sender">
        <div v-if="m.sender === 'user'" class="bubble">{{ m.content }}</div>
        <div v-else class="answer">
          <div v-if="!m.content" class="typing-row"><span class="thinking">Thinking</span><div class="typing"><span></span><span></span><span></span></div></div>
          <LiveText v-else-if="live.state.owner === `t-${i}`" :live="live" :text="m.content" />
          <SpokenText v-else-if="player.state.owner === `m-${i}` && player.state.sentences.length" :player="player" />
          <div v-else v-html="formatAnswer(m.content)"></div>
          <template v-if="m.id > 0">
            <SpeechControls :player="player" :owner="`m-${i}`" :text="m.content" />
            <div class="answer-actions"><FeedbackButtons :message-id="m.id" :rating="m.my_rating" /><SaveAs :message-id="m.id" /></div>
          </template>
        </div>
      </div>

      <p v-if="error" class="error">{{ error }}</p>

      <div class="mode-chips">
        <button v-for="m in modes" :key="m.id" class="chip" :disabled="busy" @click="explain(m.id)">{{ m.label }}</button>
      </div>
      <form class="followup" @submit.prevent="askFollowUp">
        <input v-model="followUp" :disabled="!conversationId || busy" maxlength="2000" placeholder="Ask a follow-up question" />
        <button v-if="busy" type="button" class="secondary" @click="abort?.abort()">Stop</button>
        <button v-else class="primary" :disabled="!followUp.trim() || !conversationId">Ask</button>
      </form>
    </aside>
  </div>
</template>
