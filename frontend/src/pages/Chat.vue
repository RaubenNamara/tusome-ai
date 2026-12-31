<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, ApiError, auth, clearSession, embedded, ROLE_LABEL, streamPost, type Conversation, type Message, type StreamEvent } from '../lib/api'
import { theme, toggleDark } from '../lib/theme'
import { assistant } from '../lib/assistant'
import { formatAnswer } from '../lib/format'
import { useLiveSpeech } from '../lib/liveSpeech'
import { useSpeech } from '../lib/speech'
import FeedbackButtons from '../components/FeedbackButtons.vue'
import LiveText from '../components/LiveText.vue'
import ModelPicker from '../components/ModelPicker.vue'
import { models } from '../lib/models'
import { sure } from '../lib/ask'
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
const thread = ref<HTMLElement | null>(null)
const input = ref<HTMLTextAreaElement | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)
const attached = ref<Attached[]>([])
// The chat list: open beside the chat on wide screens (it can be hidden, like other chat apps, and
// that choice is remembered); on phones a drawer that slides in over the chat.
const SIDE_KEY = 'tusome-ai:side'
const narrow = () => window.matchMedia('(max-width: 760px)').matches
const sideOpen = ref(!narrow() && localStorage.getItem(SIDE_KEY) !== 'closed')
function toggleSide() {
  sideOpen.value = !sideOpen.value
  if (!narrow()) localStorage.setItem(SIDE_KEY, sideOpen.value ? 'open' : 'closed')
}
function closeOnPhone() {
  if (narrow()) sideOpen.value = false
}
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
    { title: 'Revise', text: 'Summarise the main points of the water cycle for revision' },
  ],
  teacher: [
    { title: 'Scheme of work', text: 'Draft a Term 1 scheme of work outline for S.2 Biology, 12 teaching weeks' },
    { title: 'Lesson plan', text: 'Write a lesson plan on the structure of the atom for S.1' },
    { title: 'Questions', text: 'Make 10 multiple-choice questions on the water cycle' },
    { title: 'Marking guide', text: 'Write a marking guide for a 10-mark question on photosynthesis' },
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

// Sidebar: grouped by age like a chat app.
const groups = computed(() => {
  const list = conversations.value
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
  try {
    conversations.value = await api<Conversation[]>('/api/conversations?kind=chat')
  } catch (e) {
    if (!error.value) error.value = e instanceof Error ? e.message : 'Could not load your chats'
  }
}

async function loadMessages(id: number | null) {
  typingIdx.value = -1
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
  } catch (e) {
    // gone (deleted, or someone else's): a new chat. Any other trouble is said, and the page stays
    if (e instanceof ApiError && e.status === 404) router.replace('/')
    else error.value = e instanceof Error ? e.message : 'Could not open this chat'
  }
}

// ---- Typing: an answer appears letter by letter as it is written, never in jumps. Parts that come
// whole (a week of a scheme of work, a lesson-plan phase) are typed out too, and a table grows row by
// row with its lines (a half-typed row is closed off so it shows as a row, not as raw text).
const typingIdx = ref(-1)
const typedLen = ref(0)
let typedAcc = 0
let typingRaf = 0
let typingLast = 0
const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches
function startTyping(i: number) {
  if (calm) return
  typingIdx.value = i
  typedLen.value = typedAcc = 0
  typingLast = performance.now()
  if (!typingRaf) typingRaf = requestAnimationFrame(typeTick)
}
function typeTick(now: number) {
  typingRaf = 0
  const m = messages.value[typingIdx.value]
  if (!m) {
    typingIdx.value = -1
    return
  }
  const target = m.content.length
  if (typedAcc > target) typedAcc = target
  const dt = Math.min(0.1, (now - typingLast) / 1000)
  typingLast = now
  const backlog = target - typedAcc
  if (backlog > 0) {
    // Steady when the text keeps pace, quicker when a big part has just arrived.
    typedAcc = Math.min(target, typedAcc + Math.max(70, backlog / 2.2) * dt)
    const n = Math.floor(typedAcc)
    if (n !== typedLen.value) {
      typedLen.value = n
      scrollDown()
    }
  }
  if (typedAcc >= target && !sending.value) {
    typingIdx.value = -1
    return
  }
  typingRaf = requestAnimationFrame(typeTick)
}
/** What is on screen for message i: all of it, or as much as has been typed so far. */
function shownText(m: Message, i: number): string {
  return i === typingIdx.value ? closeTable(m.content.slice(0, typedLen.value)) : m.content
}
/** A table being typed: its last row is closed off with empty cells; before its header line and the
 *  line under it are complete, the table is held back. */
function closeTable(md: string): string {
  const lines = md.split('\n')
  const isRow = (l: string) => l.trimStart().startsWith('|')
  if (!isRow(lines[lines.length - 1])) return md
  let s = lines.length - 1
  while (s > 0 && isRow(lines[s - 1])) s--
  const table = lines.slice(s)
  const pipes = (l: string) => (l.match(/\|/g) ?? []).length
  const cols = pipes(table[0]) - 1
  const sepDone = table.length >= 2 && /^\s*\|(\s*:?-+:?\s*\|)+\s*$/.test(table[1]) && pipes(table[1]) - 1 === cols
  if (cols < 1 || !sepDone) {
    return lines.slice(0, s).join('\n')
  }
  if (table.length > 2) {
    let last = table[table.length - 1].trimEnd()
    if (!last.endsWith('|') || last === '|') last += ' |'
    while (pipes(last) - 1 < cols) last += ' |'
    lines[lines.length - 1] = last
  }
  return lines.join('\n')
}

const currentTitle = computed(() => conversations.value.find((c) => c.id === currentId.value)?.title ?? '')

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

// More than one line typed: the box opens up, the text on top and the buttons under it (as ChatGPT does).
const multi = ref(false)

function grow() {
  const el = input.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, 220)}px`
  if (!draft.value) multi.value = false
  else if (el.scrollHeight > 40 || draft.value.includes('\n')) multi.value = true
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
  startTyping(idx)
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
    if (queued.value) {
      const next = queued.value
      queued.value = null
      nextTick(() => send(next))
    }
  }
}

// A message sent while an answer is still being written waits here and goes when it finishes.
const queued = ref<string | null>(null)

async function send(text?: string) {
  const content = (text ?? draft.value).trim()
  if (content && sending.value && text === undefined && !attached.value.length) {
    queued.value = queued.value ? `${queued.value}\n${content}` : content
    draft.value = ''
    nextTick(grow)
    return
  }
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
  try {
    await navigator.clipboard.writeText(m.content)
  } catch {
    error.value = 'Your browser did not allow copying. Select the text and copy it instead.'
    return
  }
  copied.value = i
  setTimeout(() => (copied.value = null), 1500)
}

function onThreadClick(e: MouseEvent) {
  const btn = (e.target as HTMLElement).closest('.copy-code') as HTMLButtonElement | null
  if (!btn) return
  const code = btn.parentElement?.querySelector('code')?.textContent ?? ''
  navigator.clipboard.writeText(code).catch(() => (btn.textContent = 'Not allowed'))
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
  const old = c.title
  c.title = t
  try {
    await api(`/api/conversations/${c.id}`, { method: 'PATCH', body: JSON.stringify({ title: t }) })
  } catch (e) {
    c.title = old
    error.value = e instanceof Error ? e.message : 'Could not rename the chat'
  }
}

async function remove(c: Conversation) {
  if (!(await sure(`Delete "${c.title}"?`, 'The whole chat goes. This cannot be undone.'))) return
  try {
    await api(`/api/conversations/${c.id}`, { method: 'DELETE' })
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Could not delete the chat'
    return
  }
  if (currentId.value === c.id) router.push('/')
  await loadConversations()
}

function signOut() {
  clearSession()
  router.push('/login')
}

function newChat() {
  closeOnPhone()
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
  input.value?.focus()
})
onBeforeUnmount(() => {
  cancelAnimationFrame(typingRaf)
  stop()
  player.stop()
  live.stop()
})
</script>

<template>
  <div class="chat-layout" :class="{ 'side-closed': !sideOpen }">
    <div class="side-backdrop" @click="sideOpen = false"></div>
    <aside class="sidebar" :inert="!sideOpen" :style="{ '--ai': assistant.info?.color || 'var(--brand)' }">
      <div class="side-top">
        <span class="side-brand">
          <span class="side-mark" :style="{ background: assistant.info?.color }" aria-hidden="true"><svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor"><path d="M12 2l1.8 5.2L19 9l-5.2 1.8L12 16l-1.8-5.2L5 9l5.2-1.8L12 2zm6 11l.9 2.6 2.6.9-2.6.9L18 20l-.9-2.6-2.6-.9 2.6-.9L18 13zM6 15l.7 1.8 1.8.7-1.8.7L6 20l-.7-1.8-1.8-.7 1.8-.7L6 15z" /></svg></span>
          <span class="side-brand-text"><b>{{ assistant.info?.name ?? 'Tusome AI' }}</b><small>Your AI assistant</small></span>
        </span>
        <button class="icon-btn side-hide" title="Hide the side bar" aria-label="Hide the side bar" @click="toggleSide">
          <svg class="side-x" viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
          <svg class="side-panel" viewBox="0 0 24 24" width="19" height="19" aria-hidden="true"><rect x="3.5" y="4.5" width="17" height="15" rx="3" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M9.5 4.5v15" stroke="currentColor" stroke-width="1.8"/></svg>
        </button>
      </div>
      <button class="side-new" @click="newChat">
        <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M12 20h8M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>
        New chat
      </button>
      <nav class="side-nav">
        <RouterLink class="side-item" to="/create">
          <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M12 5v14M5 12h14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>
          Create
        </RouterLink>
        <RouterLink class="side-item" to="/files">
          <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M3 7h7l2 2h9v10H3z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>
          My files
        </RouterLink>
        <RouterLink v-if="auth.user?.role === 'admin' || auth.user?.role === 'hod'" class="side-item" to="/review">
          <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M5 12l4 4 10-10" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>
          Review
        </RouterLink>
        <RouterLink v-if="auth.user?.can_dashboard" class="side-item" to="/admin">
          <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M4 4h7v7H4z M13 4h7v4h-7z M13 10h7v10h-7z M4 13h7v7H4z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>
          Dashboard
        </RouterLink>
        <RouterLink v-if="auth.user?.role === 'admin'" class="side-item" to="/admin/users">
          <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><circle cx="9" cy="9" r="3.2" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M3.5 19c.8-3 3-4.5 5.5-4.5s4.7 1.5 5.5 4.5 M16 6.5a3 3 0 0 1 0 5.5 M18 14.8c1.3.7 2.2 2.1 2.5 4.2" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>
          Users
        </RouterLink>
      </nav>
      <div v-if="groups.length" class="side-label">Chats</div>
      <div class="conv-scroll" @click="(e) => (e.target as HTMLElement).closest('a') && closeOnPhone()">
        <div v-for="g in groups" :key="g.label" class="conv-group">
          <div class="conv-group-label">{{ g.label }}</div>
          <ul class="conv-list">
            <li v-for="c in g.items" :key="c.id" :class="{ active: c.id === currentId }">
              <input
                v-if="renaming === c.id"
                v-model="renameText"
                class="rename-input"
                aria-label="New name of this chat"
                maxlength="200"
                @keydown.enter.prevent="saveRename(c)"
                @keydown.esc="renaming = null"
                @blur="saveRename(c)"
              />
              <RouterLink v-else :to="`/c/${c.id}`" :title="c.title" @dblclick.prevent="startRename(c)"><svg class="conv-ico" viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><path d="M5 5h14a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H10l-4 3.5V16H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg><span class="conv-title">{{ c.title }}</span></RouterLink>
              <span class="conv-actions">
                <button class="mini" title="Rename" :aria-label="`Rename ${c.title}`" @click="startRename(c)">
                  <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16v4z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg>
                </button>
                <button class="mini" title="Delete" :aria-label="`Delete ${c.title}`" @click="remove(c)">
                  <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path d="M5 7h14M10 7V5h4v2M7 7l1 12h8l1-12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>
                </button>
              </span>
            </li>
          </ul>
        </div>
        <p v-if="!groups.length" class="muted small side-empty">Your chats will appear here.</p>
      </div>
      <div v-if="!embedded.on" class="side-foot">
        <RouterLink to="/account" class="side-me" title="Your account">
          <span class="side-avatar">{{ firstName.charAt(0) }}</span>
          <span class="side-me-text"><b>{{ auth.user?.full_name }}</b><small>{{ ROLE_LABEL[auth.user?.role ?? 'student'] }}</small></span>
        </RouterLink>
        <button class="icon-btn" :title="theme.dark ? 'Switch to light' : 'Switch to dark'" :aria-label="theme.dark ? 'Switch to light' : 'Switch to dark'" @click="toggleDark">
          <svg v-if="theme.dark" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><circle cx="12" cy="12" r="4" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>
          <svg v-else viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>
        </button>
        <button class="icon-btn" title="Sign out" aria-label="Sign out" @click="signOut">
          <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3M10 16l-4-4 4-4M6 12h10" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>
        </button>
      </div>
    </aside>

    <section class="chat" :class="{ start: !messages.length }">
      <header class="chat-head">
        <button v-if="!sideOpen" class="icon-btn" title="Show the chat list" aria-label="Show the chat list" @click="toggleSide">
          <svg viewBox="0 0 24 24" width="19" height="19" aria-hidden="true"><rect x="3.5" y="4.5" width="17" height="15" rx="3" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M9.5 4.5v15" stroke="currentColor" stroke-width="1.8"/></svg>
        </button>
        <button v-if="!sideOpen" class="icon-btn" title="New chat" aria-label="New chat" @click="newChat">
          <svg viewBox="0 0 24 24" width="19" height="19" aria-hidden="true"><path d="M12 20h8M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>
        </button>
        <span v-if="currentTitle" class="chat-title">{{ currentTitle }}</span>
      </header>
      <div ref="thread" class="thread" @scroll="onScroll" @click="onThreadClick">
        <div v-if="!messages.length" class="empty">
          <h1 class="hero">
            <span class="hero-mark" :style="{ color: assistant.info?.color }" aria-hidden="true"><svg viewBox="0 0 24 24" width="26" height="26" fill="currentColor"><path d="M12 2l1.8 5.2L19 9l-5.2 1.8L12 16l-1.8-5.2L5 9l5.2-1.8L12 2zm6 11l.9 2.6 2.6.9-2.6.9L18 20l-.9-2.6-2.6-.9 2.6-.9L18 13zM6 15l.7 1.8 1.8.7-1.8.7L6 20l-.7-1.8-1.8-.7 1.8-.7L6 15z" /></svg></span>
            Meet {{ assistant.info?.name ?? 'Tusome AI' }}, your personal AI assistant
          </h1>
        </div>

        <div class="thread-inner">
          <div v-for="(m, i) in messages" :key="i" class="msg" :class="m.sender">
            <template v-if="m.sender === 'user'">
              <div v-if="editing === m.id" class="edit-box">
                <textarea v-model="editText" rows="3" aria-label="Change your question" maxlength="8000" @keydown.enter.exact.prevent="saveEdit(m)" @keydown.esc="editing = null"></textarea>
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
                <button v-if="!sending && m.id > 0" class="mini edit-btn" title="Edit question" aria-label="Edit question" @click="startEdit(m)">
                  <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16v4z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg>
                </button>
              </div>
            </template>

            <template v-else>
              <div class="ai-avatar" :title="assistant.info?.name" :style="{ background: assistant.info?.color }" aria-hidden="true">
                <svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M12 2l1.8 5.2L19 9l-5.2 1.8L12 16l-1.8-5.2L5 9l5.2-1.8L12 2zm6 11l.9 2.6 2.6.9-2.6.9L18 20l-.9-2.6-2.6-.9 2.6-.9L18 13zM6 15l.7 1.8 1.8.7-1.8.7L6 20l-.7-1.8-1.8-.7 1.8-.7L6 15z" /></svg>
              </div>
              <div class="answer">
                <div v-if="!m.content" class="typing-row" role="status">
                  <span class="thinking">Thinking</span>
                  <div class="typing"><span></span><span></span><span></span></div>
                  <span v-if="working && i === messages.length - 1" class="working">{{ working }}</span>
                </div>
                <LiveText v-else-if="live.state.owner === `c-${i}`" :live="live" :text="m.content" />
                <SpokenText v-else-if="player.state.owner === `m-${i}` && player.state.sentences.length" :player="player" />
                <div v-else class="md" :class="{ streaming: (sending && i === messages.length - 1) || i === typingIdx }" v-html="formatAnswer(shownText(m, i))"></div>

                <div v-if="m.id > 0" class="msg-actions">
                  <button class="act" :title="copied === i ? 'Copied' : 'Copy'" :aria-label="copied === i ? 'Copied' : 'Copy the answer'" @click="copyAnswer(m, i)">
                    <svg v-if="copied !== i" viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2" fill="none" stroke="currentColor" stroke-width="2"/></svg>
                    <svg v-else viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><path d="M5 12l5 5L20 7" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>
                  </button>
                  <button v-if="i === lastAssistant && !sending" class="act" title="Write it again" aria-label="Write the answer again" @click="regenerate">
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

      <button v-if="!atBottom && messages.length" class="to-bottom" title="Scroll to the latest" aria-label="Scroll to the latest" @click="scrollDown(true)">
        <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M12 5v14M6 13l6 6 6-6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>
      </button>

      <div class="composer-wrap">
        <p v-if="error" class="error composer-error" role="alert">{{ error }}</p>
        <div v-if="live.state.owner.startsWith('c-')" class="live-bar composer-live">
          <button v-if="live.state.paused" class="sc-play" @click="live.resume()">&#9654; Continue</button>
          <button v-else class="sc-play" @click="live.pause()">&#10074;&#10074; Pause</button>
          <button class="sc-btn" @click="live.stop()">Stop voice</button>
        </div>
        <div v-if="queued" class="queued">
          <span class="q-label">Sends when {{ assistant.info?.name || 'the answer' }} finishes:</span>
          <span class="q-text">{{ queued }}</span>
          <button type="button" class="q-cancel" title="Don't send" @click="draft = queued; queued = null">Edit</button>
        </div>
        <form class="composer-box" :class="{ multi }" @submit.prevent="send()">
          <div v-if="attached.length" class="attach-row">
            <span v-for="a in attached" :key="a.name" class="file-chip" :class="{ bad: a.error }" :title="a.error">
              {{ a.uploading ? 'Reading ' : '' }}{{ a.name }}{{ a.error ? ` (${a.error})` : '' }}
              <button type="button" class="chip-x" title="Remove" :aria-label="`Remove ${a.name}`" @click="removeAttached(a)">&times;</button>
            </span>
          </div>
          <button type="button" class="tool c-plus" title="Attach a PDF, Word or text file" aria-label="Attach a PDF, Word or text file" :disabled="attached.length >= 3" @click="fileInput?.click()">
            <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M12 5v14M5 12h14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
          </button>
          <input ref="fileInput" type="file" accept=".pdf,.docx,.txt,.md,.csv" multiple hidden @change="pickFiles" />
          <textarea
            ref="input"
            v-model="draft"
            class="c-input"
            aria-label="Your question"
            rows="1"
            maxlength="8000"
            :placeholder="`Ask ${assistant.info?.name || 'Tusome AI'}`"
            @input="grow"
            @keydown="onKey"
          ></textarea>
          <div class="c-right">
            <ModelPicker />
            <button type="button" class="tool c-voice" aria-label="Speak answers as they are written" :class="{ on: speakLive }" :aria-pressed="speakLive"
                    :title="speakLive ? 'Speaking answers as they are written (click to stop)' : 'Speak answers as they are written'"
                    @click="speakLive = !speakLive">
              <svg viewBox="0 0 24 24" width="19" height="19" aria-hidden="true"><path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5H4z" fill="currentColor"/><path d="M15.5 9a4 4 0 010 6M18 6.5a7.5 7.5 0 010 11" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>
            </button>
            <button v-if="sending" type="button" class="send-btn stop" title="Stop" aria-label="Stop writing" @click="stop">
              <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor"/></svg>
            </button>
            <button v-else class="send-btn" title="Send" aria-label="Send" :disabled="!draft.trim() || attached.some((a) => a.uploading)">
              <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M12 19V5M6 11l6-6 6 6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>
            </button>
          </div>
        </form>
        <div v-if="!messages.length" class="starter-chips">
          <button v-for="s in starters" :key="s.title" type="button" class="starter-chip" :title="s.text" @click="send(s.text)">{{ s.title }}</button>
        </div>
        <p class="footnote">{{ assistant.info?.name ?? 'Tusome AI' }} can make mistakes. Check important facts with your teacher or notes.</p>
      </div>
    </section>
  </div>
</template>
