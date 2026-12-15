<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, auth, streamPost, type Conversation, type Message, type StreamEvent } from '../lib/api'
import { assistant } from '../lib/assistant'
import { formatAnswer } from '../lib/format'
import { useLiveSpeech } from '../lib/liveSpeech'
import { useSpeech } from '../lib/speech'
import FeedbackButtons from '../components/FeedbackButtons.vue'
import LiveText from '../components/LiveText.vue'
import ModelPicker from '../components/ModelPicker.vue'
import { models } from '../lib/models'
import SaveAs from '../components/SaveAs.vue'
import SpeechControls from '../components/SpeechControls.vue'
import SpokenText from '../components/SpokenText.vue'

interface Attached {
  id: number | null
  name: string
  uploading: boolean
  error?: string
}
type ChatMessage = Message & { files?: string[] }

const route = useRoute()
const router = useRouter()
const player = useSpeech()
const live = useLiveSpeech()

const conversations = ref<Conversation[]>([])
const messages = ref<ChatMessage[]>([])
const draft = ref('')
const sending = ref(false)
const error = ref('')
const modelOnline = ref<boolean | null>(null)
const thread = ref<HTMLElement | null>(null)
const input = ref<HTMLTextAreaElement | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)
const attached = ref<Attached[]>([])
const search = ref('')
const renaming = ref<number | null>(null)
const renameText = ref('')
const editing = ref<number | null>(null)
const editText = ref('')
const atBottom = ref(true)
const copied = ref<number | null>(null)
const SPEAK_KEY = 'tusome_ai_speak_live_chat'
const speakLive = ref(localStorage.getItem(SPEAK_KEY) === '1')
let abort: AbortController | null = null

const currentId = computed(() => (route.params.id ? Number(route.params.id) : null))
const firstName = computed(() => auth.user?.full_name.split(' ')[0] ?? '')

const STARTERS: Record<string, { title: string; text: string }[]> = {
  student: [
    { title: 'Explain a topic', text: 'Explain photosynthesis in simple words' },
    { title: 'Practise', text: 'Give me 5 practice questions on simultaneous equations' },
    { title: 'Compare', text: 'Distinguish between weathering and erosion.' },
    { title: 'My notes', text: 'Which notes do I have?' },
  ],
  teacher: [
    { title: 'Scheme of work', text: 'Draft a Term 1 scheme of work outline for S.2 Biology, 12 teaching weeks' },
    { title: 'Lesson plan', text: 'Write a lesson plan on the structure of the atom for S.1' },
    { title: 'Questions', text: 'Make 10 multiple-choice questions on the water cycle' },
    { title: 'My notes', text: 'Which notes do I have?' },
  ],
  hod: [
    { title: 'Review queue', text: 'How many answers are waiting for review?' },
    { title: 'Scheme review', text: "What should I look for when reviewing a teacher's scheme of work?" },
    { title: 'Department report', text: 'Suggest a format for a termly departmental report' },
    { title: 'Meeting', text: 'Draft an agenda for a department meeting on improving results' },
  ],
  admin: [
    { title: 'Usage', text: 'How many students and teachers are registered on Tusome?' },
    { title: 'Security', text: 'Summarise the failed sign-ins and password changes this week' },
    { title: 'Accounts', text: 'List all the users' },
    { title: 'Notice', text: 'Write a short notice to parents about the start of term' },
  ],
}
const starters = computed(() => STARTERS[auth.user?.role ?? 'student'] ?? STARTERS.student)

// Sidebar: search, then group by age like a chat app.
const groups = computed(() => {
  const q = search.value.trim().toLowerCase()
  const list = conversations.value.filter((c) => !q || c.title.toLowerCase().includes(q))
  const now = new Date()
  const startOfDay = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const day = 864e5
  const out: { label: string; items: Conversation[] }[] = [
    { label: 'Today', items: [] },
    { label: 'Yesterday', items: [] },
    { label: 'Previous 7 days', items: [] },
    { label: 'Older', items: [] },
  ]
  for (const c of list) {
    const t = new Date(c.updated_at).getTime()
    const g = t >= startOfDay ? 0 : t >= startOfDay - day ? 1 : t >= startOfDay - 7 * day ? 2 : 3
    out[g].items.push(c)
  }
  return out.filter((g) => g.items.length)
})

const lastAssistant = computed(() => {
  for (let i = messages.value.length - 1; i >= 0; i--) if (messages.value[i].sender === 'assistant') return i
  return -1
})

async function loadConversations() {
  conversations.value = await api<Conversation[]>('/api/conversations?kind=chat')
}

async function loadMessages(id: number | null) {
  player.stop()
  live.stop()
  messages.value = []
  error.value = ''
  editing.value = null
  if (id === null) return
  try {
    const c = await api<Conversation & { messages: Message[] }>(`/api/conversations/${id}`)
    messages.value = c.messages
    scrollDown(true)
  } catch {
    router.replace('/')
  }
}

async function checkModel() {
  try {
    modelOnline.value = (await api<{ model: { online: boolean } }>('/api/health')).model.online
  } catch {
    modelOnline.value = false
  }
}

function onScroll() {
  const el = thread.value
  if (el) atBottom.value = el.scrollHeight - el.scrollTop - el.clientHeight < 80
}

function scrollDown(force = false) {
  nextTick(() => {
    const el = thread.value
    if (el && (force || atBottom.value)) el.scrollTo({ top: el.scrollHeight, behavior: force ? 'auto' : 'smooth' })
  })
}

function grow() {
  const el = input.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, 220)}px`
}

/** Streams one answer: optionally shows the user's message first. */
/** What the assistant is doing during a long job (such as filling in a scheme of work). */
const working = ref('')

async function runStream(path: string, body: unknown, userText: string | null, files: string[] = []) {
  error.value = ''
  sending.value = true
  player.stop()
  live.stop()
  const now = new Date().toISOString()
  if (userText !== null) messages.value.push({ id: -1, sender: 'user', content: userText, created_at: now, files })
  const userMsg = userText !== null ? messages.value[messages.value.length - 1] : null
  messages.value.push({ id: -2, sender: 'assistant', content: '', created_at: now })
  const reply = messages.value[messages.value.length - 1]
  const idx = messages.value.length - 1
  const liveOwner = `c-${idx}`
  if (speakLive.value) live.start(liveOwner, () => live.stop())
  atBottom.value = true
  scrollDown(true)
  abort = new AbortController()
  try {
    await streamPost(
      path,
      body,
      (e: StreamEvent) => {
        if (e.type === 'start') {
          if (userMsg) userMsg.id = e.user_message_id
        } else if (e.type === 'status') {
          working.value = e.text
        } else if (e.type === 'replace') {
          reply.content = e.text
          if (live.state.owner === liveOwner) live.feed(reply.content, false)
        } else if (e.type === 'delta') {
          working.value = ''
          reply.content += e.text
          if (live.state.owner === liveOwner) live.feed(reply.content, false)
          scrollDown()
        } else if (e.type === 'done') {
          reply.id = e.message_id
          if (live.state.owner === liveOwner) live.feed(reply.content, true)
        } else if (e.type === 'title') {
          const c = conversations.value.find((x) => x.id === currentId.value)
          if (c) c.title = e.title
        } else if (e.type === 'error') {
          error.value = e.message
          messages.value = messages.value.filter((m) => m !== reply)
        }
      },
      abort.signal,
    )
  } catch (e) {
    if (!(e instanceof DOMException && e.name === 'AbortError')) error.value = e instanceof Error ? e.message : 'Could not send'
    if (!reply.content) messages.value = messages.value.filter((m) => m !== reply)
    if (live.state.owner === liveOwner) live.feed(reply.content, true)
  } finally {
    sending.value = false
    working.value = ''
    abort = null
    loadConversations()
    checkModel()
  }
}

async function send(text?: string) {
  const content = (text ?? draft.value).trim()
  if (!content || sending.value || attached.value.some((a) => a.uploading)) return
  let id = currentId.value
  if (id === null) {
    // Busy before the address changes, so the route change does not reload
    // (and wipe) the messages that are about to stream in.
    sending.value = true
    try {
      const c = await api<Conversation>('/api/conversations', { method: 'POST' })
      id = c.id
      conversations.value.unshift(c)
      await router.push(`/c/${id}`)
    } catch (e) {
      sending.value = false
      error.value = e instanceof Error ? e.message : 'Could not start a chat'
      return
    }
  }
  const files = attached.value.filter((a) => a.id !== null)
  draft.value = ''
  attached.value = []
  nextTick(grow)
  await runStream(
    `/api/conversations/${id}/messages`,
    { content, attachment_ids: files.map((f) => f.id), model: models.picked },
    content,
    files.map((f) => f.name),
  )
}

function stop() {
  abort?.abort()
}

async function regenerate() {
  if (sending.value || currentId.value === null) return
  const i = lastAssistant.value
  if (i >= 0) messages.value.splice(i, 1)
  await runStream(`/api/conversations/${currentId.value}/regenerate`, { model: models.picked }, null)
}

function startEdit(m: ChatMessage) {
  editing.value = m.id
  editText.value = m.content
}

async function saveEdit(m: ChatMessage) {
  const text = editText.value.trim()
  if (!text || currentId.value === null || m.id < 0) return
  const i = messages.value.indexOf(m)
  messages.value.splice(i) // the question and everything after it are replaced
  editing.value = null
  await runStream(`/api/conversations/${currentId.value}/messages/${m.id}/edit`, { content: text, model: models.picked }, text)
}

async function copyAnswer(m: ChatMessage, i: number) {
  await navigator.clipboard.writeText(m.content)
  copied.value = i
  setTimeout(() => (copied.value = null), 1500)
}

function onThreadClick(e: MouseEvent) {
  const btn = (e.target as HTMLElement).closest('.copy-code') as HTMLButtonElement | null
  if (!btn) return
  const code = btn.parentElement?.querySelector('code')?.textContent ?? ''
  navigator.clipboard.writeText(code)
  btn.textContent = 'Copied'
  setTimeout(() => (btn.textContent = 'Copy'), 1500)
}

async function pickFiles(e: Event) {
  const files = Array.from((e.target as HTMLInputElement).files ?? [])
  ;(e.target as HTMLInputElement).value = ''
  for (const file of files.slice(0, 3 - attached.value.length)) {
    const item: Attached = { id: null, name: file.name, uploading: true }
    attached.value.push(item)
    const a = attached.value[attached.value.length - 1]
    const fd = new FormData()
    fd.set('file', file)
    try {
      const r = await api<{ id: number }>('/api/attachments', { method: 'POST', body: fd })
      a.id = r.id
    } catch (err) {
      a.error = err instanceof Error ? err.message : 'Could not read the file'
    } finally {
      a.uploading = false
    }
  }
}

function removeAttached(a: Attached) {
  attached.value = attached.value.filter((x) => x !== a)
}

function startRename(c: Conversation) {
  renaming.value = c.id
  renameText.value = c.title
}

async function saveRename(c: Conversation) {
  const t = renameText.value.trim()
  renaming.value = null
  if (!t || t === c.title) return
  c.title = t
  await api(`/api/conversations/${c.id}`, { method: 'PATCH', body: JSON.stringify({ title: t }) })
}

async function remove(c: Conversation) {
  if (!confirm(`Delete "${c.title}"?`)) return
  await api(`/api/conversations/${c.id}`, { method: 'DELETE' })
  if (currentId.value === c.id) router.push('/')
  await loadConversations()
}

function newChat() {
  router.push('/')
  nextTick(() => input.value?.focus())
}

function onKey(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault()
    send()
  }
}

watch(speakLive, (v) => {
  localStorage.setItem(SPEAK_KEY, v ? '1' : '0')
  if (!v) live.stop()
})
watch(currentId, (id) => {
  if (!sending.value) loadMessages(id)
})
// Starting another voice stops live speaking (and the reverse).
watch(
  () => player.state.owner,
  (o) => {
    if (o) live.stop()
  },
)
onMounted(() => {
  loadConversations()
  loadMessages(currentId.value)
  checkModel()
  input.value?.focus()
})
onBeforeUnmount(() => {
  stop()
  player.stop()
  live.stop()
})
</script>

<template>
  <div class="chat-layout">
    <aside class="sidebar">
      <button class="new-chat" @click="newChat">
        <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M12 5v14M5 12h14" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
        New chat
      </button>
      <input v-model="search" class="side-search" type="search" placeholder="Search chats" />
      <div class="conv-scroll">
        <div v-for="g in groups" :key="g.label" class="conv-group">
          <div class="conv-group-label">{{ g.label }}</div>
          <ul class="conv-list">
            <li v-for="c in g.items" :key="c.id" :class="{ active: c.id === currentId }">
              <input
                v-if="renaming === c.id"
                v-model="renameText"
                class="rename-input"
                maxlength="200"
                @keydown.enter.prevent="saveRename(c)"
                @keydown.esc="renaming = null"
                @blur="saveRename(c)"
              />
              <RouterLink v-else :to="`/c/${c.id}`" :title="c.title" @dblclick.prevent="startRename(c)">{{ c.title }}</RouterLink>
              <span class="conv-actions">
                <button class="mini" title="Rename" @click="startRename(c)">
                  <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16v4z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg>
                </button>
                <button class="mini" title="Delete" @click="remove(c)">
                  <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path d="M5 7h14M10 7V5h4v2M7 7l1 12h8l1-12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>
                </button>
              </span>
            </li>
          </ul>
        </div>
        <p v-if="!groups.length" class="muted small side-empty">{{ search ? 'No chats match.' : 'No chats yet.' }}</p>
      </div>
      <nav class="side-links">
        <RouterLink to="/notes">
          <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><path d="M5 4h10l4 4v12H5z M15 4v4h4 M8 12h8 M8 16h6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>
          Notes
        </RouterLink>
        <RouterLink to="/create">
          <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><path d="M12 5v14M5 12h14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>
          Create
        </RouterLink>
        <RouterLink to="/files">
          <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><path d="M3 7h7l2 2h9v10H3z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>
          My files
        </RouterLink>
        <RouterLink v-if="auth.user?.role === 'admin' || auth.user?.role === 'hod'" to="/review">
          <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><path d="M5 12l4 4 10-10" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>
          Review
        </RouterLink>
        <RouterLink v-if="auth.user?.can_dashboard" to="/admin">
          <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><path d="M4 4h7v7H4z M13 4h7v4h-7z M13 10h7v10h-7z M4 13h7v7H4z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>
          Dashboard
        </RouterLink>
        <RouterLink v-if="auth.user?.role === 'admin'" to="/admin/users">
          <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><circle cx="9" cy="9" r="3.2" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M3.5 19c.8-3 3-4.5 5.5-4.5s4.7 1.5 5.5 4.5 M16 6.5a3 3 0 0 1 0 5.5 M18 14.8c1.3.7 2.2 2.1 2.5 4.2" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>
          Users
        </RouterLink>
      </nav>
      <div class="model-status" :data-online="modelOnline">
        <span class="dot"></span>
        {{ modelOnline === null ? 'Checking model...' : modelOnline ? 'AI models online' : 'Models offline' }}
      </div>
    </aside>

    <section class="chat">
      <div ref="thread" class="thread" @scroll="onScroll" @click="onThreadClick">
        <div v-if="!messages.length" class="empty">
          <div class="empty-logo" :style="{ background: assistant.info?.color, boxShadow: `inset 0 0 0 12px ${assistant.info?.color}, inset 0 0 0 22px #fff` }"></div>
          <h2>Hi {{ firstName }}, I'm {{ assistant.info?.name ?? 'Tusome AI' }}</h2>
          <div class="starter-grid">
            <button v-for="s in starters" :key="s.title" class="starter-card" @click="send(s.text)">
              <strong>{{ s.title }}</strong>
              <span>{{ s.text }}</span>
            </button>
          </div>
        </div>

        <div class="thread-inner">
          <div v-for="(m, i) in messages" :key="i" class="msg" :class="m.sender">
            <template v-if="m.sender === 'user'">
              <div v-if="editing === m.id" class="edit-box">
                <textarea v-model="editText" rows="3" maxlength="8000" @keydown.enter.exact.prevent="saveEdit(m)" @keydown.esc="editing = null"></textarea>
                <div class="row">
                  <button class="secondary" @click="editing = null">Cancel</button>
                  <button class="primary" :disabled="!editText.trim()" @click="saveEdit(m)">Send</button>
                </div>
              </div>
              <div v-else class="user-wrap">
                <div v-if="m.files?.length" class="file-chips">
                  <span v-for="f in m.files" :key="f" class="file-chip">{{ f }}</span>
                </div>
                <div class="bubble">{{ m.content }}</div>
                <button v-if="!sending && m.id > 0" class="mini edit-btn" title="Edit question" @click="startEdit(m)">
                  <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16v4z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg>
                </button>
              </div>
            </template>

            <template v-else>
              <div class="ai-avatar" :title="assistant.info?.name" :style="{ background: assistant.info?.color, boxShadow: `inset 0 0 0 8px ${assistant.info?.color}, inset 0 0 0 14px #fff` }" aria-hidden="true"></div>
              <div class="answer">
                <div v-if="!m.content" class="typing-row">
                  <div class="typing"><span></span><span></span><span></span></div>
                  <span v-if="working && i === messages.length - 1" class="working">{{ working }}</span>
                </div>
                <LiveText v-else-if="live.state.owner === `c-${i}`" :live="live" :text="m.content" />
                <SpokenText v-else-if="player.state.owner === `m-${i}` && player.state.sentences.length" :player="player" />
                <div v-else class="md" :class="{ streaming: sending && i === messages.length - 1 }" v-html="formatAnswer(m.content)"></div>

                <div v-if="m.id > 0" class="msg-actions">
                  <button class="act" :title="copied === i ? 'Copied' : 'Copy'" @click="copyAnswer(m, i)">
                    <svg v-if="copied !== i" viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2" fill="none" stroke="currentColor" stroke-width="2"/></svg>
                    <svg v-else viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><path d="M5 12l5 5L20 7" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>
                  </button>
                  <button v-if="i === lastAssistant && !sending" class="act" title="Regenerate" @click="regenerate">
                    <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><path d="M20 11a8 8 0 1 0-2.3 5.7M20 5v6h-6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>
                  </button>
                  <SpeechControls :player="player" :owner="`m-${i}`" :text="m.content" compact />
                  <FeedbackButtons :message-id="m.id" :rating="m.my_rating" />
                  <SaveAs :message-id="m.id" />
                </div>
              </div>
            </template>
          </div>
        </div>
      </div>

      <button v-if="!atBottom && messages.length" class="to-bottom" title="Scroll to the latest" @click="scrollDown(true)">
        <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M12 5v14M6 13l6 6 6-6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>
      </button>

      <div class="composer-wrap">
        <p v-if="error" class="error composer-error">{{ error }}</p>
        <div v-if="live.state.owner.startsWith('c-')" class="live-bar composer-live">
          <button v-if="live.state.paused" class="sc-play" @click="live.resume()">&#9654; Continue</button>
          <button v-else class="sc-play" @click="live.pause()">&#10074;&#10074; Pause</button>
          <button class="sc-btn" @click="live.stop()">Stop voice</button>
        </div>
        <form class="composer-box" @submit.prevent="send()">
          <div v-if="attached.length" class="attach-row">
            <span v-for="a in attached" :key="a.name" class="file-chip" :class="{ bad: a.error }" :title="a.error">
              {{ a.uploading ? 'Reading ' : '' }}{{ a.name }}{{ a.error ? ` (${a.error})` : '' }}
              <button type="button" class="chip-x" title="Remove" @click="removeAttached(a)">&times;</button>
            </span>
          </div>
          <textarea
            ref="input"
            v-model="draft"
            rows="1"
            maxlength="8000"
:placeholder="`Message ${assistant.info?.name ?? 'Tusome AI'}`"
            @input="grow"
            @keydown="onKey"
          ></textarea>
          <div class="composer-tools">
            <button type="button" class="tool" title="Attach a PDF, Word or text file" :disabled="attached.length >= 3" @click="fileInput?.click()">
              <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M20 11.5l-8.2 8.2a5 5 0 0 1-7.1-7.1l8.5-8.5a3.3 3.3 0 0 1 4.7 4.7l-8.5 8.5a1.7 1.7 0 0 1-2.4-2.4l7.8-7.8" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>
            </button>
            <input ref="fileInput" type="file" accept=".pdf,.docx,.txt,.md,.csv" multiple hidden @change="pickFiles" />
            <ModelPicker />
            <label class="switch" title="Read the answer aloud while it is being written">
              <input v-model="speakLive" type="checkbox" />
              <span class="switch-track"><span class="switch-dot"></span></span>
              Speak as it writes
            </label>
            <span class="spacer"></span>
            <button v-if="sending" type="button" class="send-btn stop" title="Stop" @click="stop">
              <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor"/></svg>
            </button>
            <button v-else class="send-btn" title="Send" :disabled="!draft.trim() || attached.some((a) => a.uploading)">
              <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M12 19V5M6 11l6-6 6 6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>
            </button>
          </div>
        </form>
        <p class="footnote">{{ assistant.info?.name ?? 'Tusome AI' }} can make mistakes. Check important facts with your teacher or notes.</p>
      </div>
    </section>
  </div>
</template>
