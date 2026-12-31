<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, auth, ROLE_LABEL, type Role } from '../lib/api'
import { askText, sure } from '../lib/ask'

type Tab = 'overview' | 'training' | 'library' | 'answers' | 'say' | 'try' | 'models'

type Audience = 'everyone' | 'staff' | 'hod' | 'admin'
/** Who may be given a file or answer: checked before anything reaches a model, whichever model answers */
const AUDIENCE: { key: Audience; label: string; short: string }[] = [
  { key: 'everyone', label: 'everyone (students and staff)', short: 'Everyone' },
  { key: 'staff', label: 'staff only (teachers, HODs, admins)', short: 'Staff only' },
  { key: 'hod', label: 'HODs and admins only', short: 'HODs and admins' },
  { key: 'admin', label: 'admins only', short: 'Admins only' },
]
const audienceName = (a: Audience) => AUDIENCE.find((x) => x.key === a)?.short ?? a

interface ModelRow {
  key: string
  name: string
  description: string
  default: boolean
  enabled: boolean
  model: string
  base_url: string
  available?: boolean
  loaded?: boolean
}
interface Run {
  id: number
  state: 'running' | 'done' | 'failed'
  full: boolean
  total: number
  done: number
  files: number
  error: string | null
  started_at: string
  finished_at: string | null
}
interface Training {
  pieces: number
  trained: number
  waiting: number
  running: { id: number; done: number; total: number } | null
  runs: Run[]
  model?: string
  method?: string
}
interface Overview {
  people: Partial<Record<Role, number>>
  questions_today: number
  questions_week: number
  people_week: number
  answers_by_model: { name: string; answers: number }[]
  library: { files: number; states: Record<string, number>; pieces: number; answers: number }
  school_facts: { cards: number; updated: string | null }
  training: Training
  models: ModelRow[]
}
interface LibFile {
  id: number
  title: string
  filename: string
  type: string
  size: number
  audience: Audience
  enabled: boolean
  state: 'reading' | 'ready' | 'failed'
  error: string | null
  chars: number
  pieces: number
  note: string
  created_at: string
}
interface Taught {
  id: number
  question: string
  answer: string
  audience: Audience
  enabled: boolean
  from_file: string | null
}
interface Uploading {
  name: string
  error?: string
  done?: boolean
}

const TABS: { key: Tab; label: string; icon: string }[] = [
  { key: 'overview', label: 'Overview', icon: 'M4 4h7v7H4z M13 4h7v4h-7z M13 10h7v10h-7z M4 13h7v7H4z' },
  { key: 'training', label: 'Training', icon: 'M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z M18.5 15.5l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8z' },
  { key: 'library', label: 'Library', icon: 'M4 5a2 2 0 0 1 2-2h4v18H6a2 2 0 0 1-2-2z M10 3h8a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-8 M14 8h3 M14 12h3' },
  { key: 'answers', label: 'Taught answers', icon: 'M5 5h14v10H9l-4 4z M9 9h6 M9 12h4' },
  { key: 'say', label: 'Pronunciation', icon: 'M4 9v6h4l5 4V5L8 9z M16.5 8.5a5 5 0 0 1 0 7 M19 6a8.5 8.5 0 0 1 0 12' },
  { key: 'try', label: 'Try a question', icon: 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14z M20 20l-4-4' },
  { key: 'models', label: 'Models', icon: 'M12 3l8 4.5v9L12 21l-8-4.5v-9z M12 12l8-4.5 M12 12v9 M12 12L4 7.5' },
]
const ACCEPT = '.pdf,.docx,.doc,.odt,.rtf,.xlsx,.xlsm,.xls,.ods,.csv,.pptx,.ppt,.odp,.txt,.md,.html,.htm'

const route = useRoute()
const router = useRouter()
const tab = ref<Tab>((TABS.find((t) => t.key === route.query.tab)?.key ?? 'overview') as Tab)
watch(tab, (t) => router.replace({ query: t === 'overview' ? {} : { tab: t } }))

const error = ref('')
const notice = ref('')
function fail(e: unknown) {
  error.value = e instanceof Error ? e.message : 'Something went wrong'
}
function say(text: string) {
  notice.value = text
  error.value = ''
  setTimeout(() => notice.value === text && (notice.value = ''), 4000)
}

// ------------------------------------------------------------------ the sliding tab marker
const tabEls = ref<HTMLElement[]>([])
const marker = ref({ left: 0, width: 0 })
function placeMarker() {
  const i = TABS.findIndex((t) => t.key === tab.value)
  const el = tabEls.value[i]
  if (el) marker.value = { left: el.offsetLeft, width: el.offsetWidth }
}
watch(tab, () => nextTick(placeMarker))

// ------------------------------------------------------------------ numbers that count up
const shown = ref<Record<string, number>>({})
function countTo(key: string, to: number) {
  const from = shown.value[key] ?? 0
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches || from === to) {
    shown.value[key] = to
    return
  }
  const start = performance.now()
  const step = (now: number) => {
    const t = Math.min(1, (now - start) / 700)
    shown.value[key] = Math.round(from + (to - from) * (1 - Math.pow(1 - t, 3)))
    if (t < 1) requestAnimationFrame(step)
  }
  requestAnimationFrame(step)
}

// ------------------------------------------------------------------ overview
const ov = ref<Overview | null>(null)
async function loadOverview() {
  try {
    ov.value = await api<Overview>('/api/admin/overview')
    training.value = ov.value.training
    countTo('today', ov.value.questions_today)
    countTo('week', ov.value.questions_week)
    countTo('files', ov.value.library.files)
    countTo('answers', ov.value.library.answers)
  } catch (e) {
    fail(e)
  }
}
const peopleTotal = computed(() => Object.values(ov.value?.people ?? {}).reduce((a, b) => a + (b ?? 0), 0))
const modelMax = computed(() => Math.max(1, ...(ov.value?.answers_by_model ?? []).map((m) => m.answers)))

// ------------------------------------------------------------------ training
const training = ref<Training | null>(null)
const starting = ref(false)
let trainPoll: number | undefined

async function loadTraining() {
  try {
    training.value = await api<Training>('/api/admin/training')
  } catch (e) {
    fail(e)
  }
  clearTimeout(trainPoll)
  if (training.value?.running) trainPoll = window.setTimeout(loadTraining, 1000)
  else if (startedRun.value && training.value?.runs[0]?.id === startedRun.value) {
    const r = training.value.runs[0]
    say(r.state === 'done' ? `Training finished: ${r.done} pieces learned` : 'Training stopped. See the message below.')
    startedRun.value = null
  }
}
const startedRun = ref<number | null>(null)

async function train(full = false) {
  if (full && !(await sure('Train every piece of every file again?', 'This takes longer.', 'Train again', false))) return
  starting.value = true
  try {
    training.value = await api<Training>('/api/admin/training', { method: 'POST', body: JSON.stringify({ full }) })
    startedRun.value = training.value.runs[0]?.id ?? null
    tab.value = 'training'
    loadTraining()
  } catch (e) {
    fail(e)
  } finally {
    starting.value = false
  }
}

const runningNow = computed(() => training.value?.running ?? null)
const ringPct = computed(() => {
  const t = training.value
  if (!t) return 0
  if (t.running) return t.running.total ? t.running.done / t.running.total : 0
  return t.pieces ? t.trained / t.pieces : 0
})
const RING = 2 * Math.PI * 54
const lastRun = computed(() => training.value?.runs[0] ?? null)
function took(r: Run) {
  if (!r.finished_at) return ''
  const s = Math.max(1, Math.round((new Date(r.finished_at).getTime() - new Date(r.started_at).getTime()) / 1000))
  return s < 60 ? `${s} s` : `${Math.round(s / 60)} min`
}

// ------------------------------------------------------------------ fine-tuning
interface FtRun {
  id: number; kind: 'prepare' | 'train'; base: string; state: 'running' | 'done' | 'failed' | 'stopped'; stage: string
  examples: number; epochs: number; step: number; total_steps: number; loss: number | null; first_loss: number | null
  seconds_left: number | null; active: boolean; error: string | null; out_file: string | null; started_at: string; finished_at: string | null
}
interface FtModel { key: string; name: string; trainable: boolean; why_not: string | null; what: string; ready: boolean; step_s: number | null; batch: number | null; trained_run: number | null; serving: boolean }
interface FtStatus { examples: number; by_source: Record<string, number>; models: FtModel[]; runs: FtRun[] }
interface FtExample { id: number; question: string; answer: string; source: string; source_title: string; enabled: boolean }
const ft = ref<FtStatus | null>(null)
const ftEpochs = ref(3)
const ftLibrary = ref(true)
const ftBusy = ref(false)
const ftExamples = ref<FtExample[]>([])
const ftTotal = ref(0)
const ftSearch = ref('')
const ftShow = ref(false)
const ftNew = ref({ question: '', answer: '' })
let ftPoll: number | undefined
const ftRunning = computed(() => ft.value?.runs.find((r) => r.state === 'running') ?? null)
const ftBase = ref('swift')
const ftModel = computed(() => ft.value?.models.find((m) => m.key === ftBase.value) ?? null)
const ftAnyTrained = computed(() => ft.value?.models.some((m) => m.trained_run) ?? false)
const modelName = (key: string) => ft.value?.models.find((m) => m.key === key)?.name ?? key
const SOURCE: Record<string, string> = { taught: 'Taught answers', staff: 'Staff page', library: 'Library', admin: 'Added by hand' }
const STAGE: Record<string, string> = {
  writing: 'Writing questions from your library', starting: 'Starting', loading: 'Loading the original model',
  training: 'Training the model', merging: 'Putting what it learned into the model', converting: 'Saving the new model file', done: 'Done',
}
async function loadFt() {
  try {
    ft.value = await api<FtStatus>('/api/admin/finetune')
  } catch (e) {
    fail(e)
  }
  clearTimeout(ftPoll)
  if (ftRunning.value) ftPoll = window.setTimeout(() => { loadFt(); if (ftShow.value) loadFtExamples() }, 2000)
}
async function loadFtExamples() {
  try {
    const r = await api<{ total: number; examples: FtExample[] }>(`/api/admin/finetune/examples?q=${encodeURIComponent(ftSearch.value)}`)
    ftExamples.value = r.examples
    ftTotal.value = r.total
  } catch (e) {
    fail(e)
  }
}
async function ftPost(path: string, body: object = {}, done?: string) {
  ftBusy.value = true
  try {
    ft.value = await api<FtStatus>(path, { method: 'POST', body: JSON.stringify(body) })
    if (done) say(done)
    loadFt()
  } catch (e) {
    fail(e)
  } finally {
    ftBusy.value = false
  }
}
async function ftPrepare() {
  if ((ft.value?.examples ?? 0) && !(await sure('Make the examples again?', 'Examples you added by hand are kept; the others are written again.', 'Make them again', false))) return
  ftPost('/api/admin/finetune/prepare', { library: ftLibrary.value }, 'Writing examples. This takes about 10 seconds for each library piece.')
}
async function ftTrain() {
  if (!(await sure(`Train ${ftModel.value?.name} on ${ft.value?.examples} examples?`, `It runs in the background (about ${ftEstimate.value}). When it ends, ${ftModel.value?.name} answers everyone with the trained version; you can go back to the original at any time.`, 'Start training', false))) return
  ftPost('/api/admin/finetune/train', { epochs: ftEpochs.value, base: ftBase.value }, 'Training started')
}
const ftEstimate = computed(() => {
  const m = ftModel.value
  // About half the questions are also trained misspelt ("phyiscs"), so about 1.5 times the examples.
  const steps = Math.ceil(((ft.value?.examples ?? 0) * 1.5) / (m?.batch ?? 4)) * ftEpochs.value
  const min = Math.max(3, Math.round((steps * (m?.step_s ?? 18)) / 60) + 3)
  return min < 60 ? `${min} minutes` : `${(min / 60).toFixed(1)} hours`
})
async function ftPatch(e: FtExample, change: Partial<FtExample>) {
  try {
    Object.assign(e, await api<FtExample>(`/api/admin/finetune/examples/${e.id}`, { method: 'PATCH', body: JSON.stringify(change) }))
    loadFt()
  } catch (err) {
    fail(err)
  }
}
async function ftDelete(e: FtExample) {
  try {
    await api(`/api/admin/finetune/examples/${e.id}`, { method: 'DELETE' })
    ftExamples.value = ftExamples.value.filter((x) => x.id !== e.id)
    loadFt()
  } catch (err) {
    fail(err)
  }
}
async function ftAdd() {
  try {
    const e = await api<FtExample>('/api/admin/finetune/examples', { method: 'POST', body: JSON.stringify(ftNew.value) })
    ftExamples.value.unshift(e)
    ftNew.value = { question: '', answer: '' }
    loadFt()
  } catch (err) {
    fail(err)
  }
}
function mins(sec: number | null) {
  if (sec == null) return ''
  return sec < 90 ? `${sec} s left` : `about ${Math.round(sec / 60)} min left`
}
watch(ftShow, (v) => v && loadFtExamples())

// ------------------------------------------------------------------ library
const files = ref<LibFile[]>([])
const filesLoaded = ref(false)
const uploads = ref<Uploading[]>([])
const audience = ref<Audience>('everyone')
const dragging = ref(false)
const picker = ref<HTMLInputElement | null>(null)
const opened = ref<number | null>(null)
const openedText = ref<{ pieces: { heading: string; text: string }[]; answers: { question: string; answer: string }[] } | null>(null)
const libSearch = ref('')
let poll: number | undefined

async function loadFiles() {
  try {
    files.value = await api<LibFile[]>('/api/admin/library')
    filesLoaded.value = true
  } catch (e) {
    fail(e)
  }
  clearTimeout(poll)
  if (files.value.some((f) => f.state === 'reading')) poll = window.setTimeout(loadFiles, 2000)
  else api<Training>('/api/admin/training').then((t) => (training.value = t)).catch(() => {})
}

const shownFiles = computed(() => {
  const q = libSearch.value.trim().toLowerCase()
  return q ? files.value.filter((f) => `${f.title} ${f.filename} ${f.note}`.toLowerCase().includes(q)) : files.value
})

async function addFiles(list: FileList | File[] | null) {
  if (!list) return
  for (const file of Array.from(list)) {
    uploads.value.unshift({ name: file.name })
    const u = uploads.value[0]
    const fd = new FormData()
    fd.append('file', file)
    fd.append('audience', audience.value)
    try {
      await api('/api/admin/library', { method: 'POST', body: fd })
      u.done = true
    } catch (e) {
      u.error = e instanceof Error ? e.message : 'Could not add it'
    }
    await loadFiles()
  }
  setTimeout(() => (uploads.value = uploads.value.filter((x) => !x.done)), 2500)
}
function onDrop(e: DragEvent) {
  dragging.value = false
  addFiles(e.dataTransfer?.files ?? null)
}

async function patchFile(f: LibFile, change: Partial<LibFile>) {
  try {
    Object.assign(f, await api<LibFile>(`/api/admin/library/${f.id}`, { method: 'PATCH', body: JSON.stringify(change) }))
  } catch (e) {
    fail(e)
  }
}

async function renameFile(f: LibFile) {
  const t = (await askText('Name of this file in the library', f.title))?.trim()
  if (t && t !== f.title) await patchFile(f, { title: t })
}

const failedRuns = computed(() => (training.value?.runs ?? []).filter((r) => r.state !== 'done' && r.state !== 'running').length)

async function clearRun(id?: number, which: 'all' | 'failed' = 'all') {
  const ask = id ? 'Clear this run from the list?'
    : which === 'failed' ? 'Clear every run that stopped?' : 'Clear the whole list of training runs?'
  if (!(await sure(ask, 'Only the record goes. What Tusome AI has learned stays.', 'Clear'))) return
  try {
    training.value = await api<Training>(id ? `/api/admin/training/runs/${id}` : `/api/admin/training/runs?which=${which}`,
      { method: 'DELETE' })
    say(id ? 'Run cleared' : which === 'failed' ? 'Stopped runs cleared' : 'List cleared')
  } catch (e) {
    fail(e)
  }
}

async function removeFile(f: LibFile) {
  if (!(await sure(`Remove "${f.title}" from the library?`, 'The assistants will stop using it.', 'Remove'))) return
  try {
    await api(`/api/admin/library/${f.id}`, { method: 'DELETE' })
    files.value = files.value.filter((x) => x.id !== f.id)
    say(`Removed "${f.title}"`)
  } catch (e) {
    fail(e)
  }
}

async function reread(f: LibFile) {
  try {
    Object.assign(f, await api<LibFile>(`/api/admin/library/${f.id}/reread`, { method: 'POST' }))
    loadFiles()
  } catch (e) {
    fail(e)
  }
}

async function toggleOpen(f: LibFile) {
  if (opened.value === f.id) {
    opened.value = null
    return
  }
  opened.value = f.id
  openedText.value = null
  try {
    openedText.value = await api(`/api/admin/library/${f.id}/pieces`)
  } catch (e) {
    fail(e)
  }
}

async function download(f: LibFile) {
  const r = await fetch(`/api/admin/library/${f.id}/file`, { headers: { Authorization: `Bearer ${auth.token}` } })
  if (!r.ok) return fail(new Error('The file could not be downloaded'))
  const url = URL.createObjectURL(await r.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = f.filename
  a.click()
  URL.revokeObjectURL(url)
}

function size(n: number) {
  return n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`
}
function when(iso: string | null) {
  return iso ? new Date(iso).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : 'never'
}

// ------------------------------------------------------------------ taught answers
const taught = ref<Taught[]>([])
const answersLoaded = ref(false)
const newAnswer = ref({ question: '', answer: '', audience: 'everyone' as Audience })
const editingAnswer = ref<number | null>(null)
const editAnswer = ref({ question: '', answer: '' })
const answerSearch = ref('')

async function loadAnswers() {
  try {
    taught.value = await api<Taught[]>('/api/admin/answers')
    answersLoaded.value = true
  } catch (e) {
    fail(e)
  }
}
const shownAnswers = computed(() => {
  const q = answerSearch.value.trim().toLowerCase()
  return q ? taught.value.filter((a) => `${a.question} ${a.answer}`.toLowerCase().includes(q)) : taught.value
})

async function teach() {
  try {
    const a = await api<Taught>('/api/admin/answers', { method: 'POST', body: JSON.stringify(newAnswer.value) })
    taught.value.unshift(a)
    newAnswer.value = { question: '', answer: '', audience: newAnswer.value.audience }
    say('Answer saved. Ask it in a chat to see it used.')
  } catch (e) {
    fail(e)
  }
}

async function patchAnswer(a: Taught, change: Partial<Taught>) {
  try {
    Object.assign(a, await api<Taught>(`/api/admin/answers/${a.id}`, { method: 'PATCH', body: JSON.stringify(change) }))
    editingAnswer.value = null
  } catch (e) {
    fail(e)
  }
}

function startEditAnswer(a: Taught) {
  editingAnswer.value = a.id
  editAnswer.value = { question: a.question, answer: a.answer }
}

async function removeAnswer(a: Taught) {
  if (!(await sure(`Delete the answer to "${a.question}"?`))) return
  try {
    await api(`/api/admin/answers/${a.id}`, { method: 'DELETE' })
    taught.value = taught.value.filter((x) => x.id !== a.id)
  } catch (e) {
    fail(e)
  }
}

// ------------------------------------------------------------------ try a question
const tryQ = ref('')
const tryRole = ref<Role>('student')
const tried = ref<{
  taught: { question: string; answer: string } | null
  related: { question: string; answer: string }[]
  pieces: { title: string; heading: string; text: string; how: 'words' | 'meaning' | 'both'; score: number }[]
} | null>(null)
const trying = ref(false)
const HOW: Record<string, string> = { words: 'Found by its words', meaning: 'Found by meaning', both: 'Words and meaning' }

async function runTry() {
  if (!tryQ.value.trim()) return
  trying.value = true
  try {
    tried.value = await api('/api/admin/library/try', { method: 'POST', body: JSON.stringify({ question: tryQ.value, role: tryRole.value }) })
  } catch (e) {
    fail(e)
  } finally {
    trying.value = false
  }
}

// ------------------------------------------------------------------ pronunciation
interface Say { id: number; written: string; spoken: string; match_case: boolean; enabled: boolean }
const says = ref<Say[]>([])
const saysLoaded = ref(false)
const newSay = ref({ written: '', spoken: '', match_case: false })
const editingSay = ref<number | null>(null)
const editSay = ref({ written: '', spoken: '', match_case: false })
const saySearch = ref('')
const listenText = ref("Welcome to ST. MARK'S COLLEGE NAMAGOMA. S.4 students see the HOD.")
const listenVoice = ref('female_uk')
const listening = ref<string | null>(null)
const heard = ref('')
let player: HTMLAudioElement | null = null

const localNames = ref<{ on: boolean; names: { name: string; said: string; fixed: boolean }[] } | null>(null)
const nameSearch = ref('')
const shownNames = computed(() => {
  const q = nameSearch.value.trim().toLowerCase()
  const list = localNames.value?.names ?? []
  return q ? list.filter((n) => n.name.toLowerCase().includes(q)) : list
})
/** The admin's own rule for a name, when there is one */
function ownRule(name: string) {
  return says.value.find((x) => x.written.toLowerCase() === name.toLowerCase())
}
/** Opens the admin's own rule for this name for editing, in the list below */
function editOwn(name: string) {
  const x = ownRule(name)
  if (!x) return
  saySearch.value = ''
  startEditSay(x)
  nextTick(() => {
    const el = document.querySelector(`[data-say="${x.id}"]`)
    el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    el?.querySelectorAll<HTMLInputElement>('input')[1]?.focus()
  })
}
function fixName(n: { name: string; said: string }) {
  newSay.value = { written: n.name, spoken: n.said, match_case: false }
  nextTick(() => document.querySelector<HTMLInputElement>('.say-add input[placeholder="Saint"]')?.focus())
  document.querySelector('.say-add')?.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

async function loadSays() {
  api<NonNullable<typeof localNames.value>>('/api/admin/pronunciations/names').then((r) => (localNames.value = r)).catch(() => {})
  try {
    says.value = await api<Say[]>('/api/admin/pronunciations')
    saysLoaded.value = true
  } catch (e) {
    fail(e)
  }
}
const shownSays = computed(() => {
  const q = saySearch.value.trim().toLowerCase()
  return q ? says.value.filter((x) => `${x.written} ${x.spoken}`.toLowerCase().includes(q)) : says.value
})
async function addSay() {
  try {
    const x = await api<Say>('/api/admin/pronunciations', { method: 'POST', body: JSON.stringify(newSay.value) })
    says.value.unshift(x)
    say(`Saved: "${x.written}" is now said "${x.spoken}"`)
    const n = localNames.value?.names.find((y) => y.name.toLowerCase() === x.written.toLowerCase())
    if (n) n.fixed = true
    listenText.value = `${x.written}`
    newSay.value = { written: '', spoken: '', match_case: false }
  } catch (e) {
    fail(e)
  }
}
async function patchSay(x: Say, change: Partial<Say>) {
  try {
    Object.assign(x, await api<Say>(`/api/admin/pronunciations/${x.id}`, { method: 'PATCH', body: JSON.stringify(change) }))
    editingSay.value = null
    // a name taken off the list (switched off) is read the automatic way again
    const n = localNames.value?.names.find((y) => y.name.toLowerCase() === x.written.toLowerCase())
    if (n) n.fixed = x.enabled
  } catch (e) {
    fail(e)
  }
}
function startEditSay(x: Say) {
  editingSay.value = x.id
  editSay.value = { written: x.written, spoken: x.spoken, match_case: x.match_case }
}
async function removeSay(x: Say) {
  if (!(await sure(`Remove "${x.written}" from the list?`, 'The voice will read it as written again.', 'Remove'))) return
  try {
    await api(`/api/admin/pronunciations/${x.id}`, { method: 'DELETE' })
    says.value = says.value.filter((y) => y.id !== x.id)
    const n = localNames.value?.names.find((y) => y.name.toLowerCase() === x.written.toLowerCase())
    if (n) n.fixed = false
  } catch (e) {
    fail(e)
  }
}
async function listen(text: string, key = 'box') {
  if (!text.trim()) return
  player?.pause()
  listening.value = key
  try {
    const r = await api<{ audio: string; said: string }>('/api/admin/pronunciations/listen', {
      method: 'POST', body: JSON.stringify({ text, voice: listenVoice.value }),
    })
    heard.value = r.said
    const blob = await fetch(r.audio).then((x) => x.blob())
    player = new Audio(URL.createObjectURL(blob))
    player.onended = () => (listening.value = null)
    await player.play()
  } catch (e) {
    listening.value = null
    fail(e)
  }
}

// ------------------------------------------------------------------ models
const modelRows = ref<ModelRow[]>([])
const modelEdit = ref<Record<string, { name: string; description: string; model: string; base_url: string }>>({})

async function loadModels() {
  try {
    modelRows.value = await api<ModelRow[]>('/api/admin/models')
    modelEdit.value = Object.fromEntries(
      modelRows.value.map((m) => [m.key, { name: m.name, description: m.description, model: m.model, base_url: m.base_url }]),
    )
  } catch (e) {
    fail(e)
  }
}

async function patchModel(m: ModelRow, change: Record<string, unknown>, done?: string) {
  try {
    await api(`/api/admin/models/${m.key}`, { method: 'PATCH', body: JSON.stringify(change) })
    await loadModels()
    if (done) say(done)
  } catch (e) {
    fail(e)
  }
}

function saveModel(m: ModelRow) {
  const e = modelEdit.value[m.key]
  patchModel(m, { name: e.name, description: e.description, model: e.model, base_url: e.base_url }, `Saved ${e.name}`)
}

// ------------------------------------------------------------------
function loadTab(t: Tab) {
  error.value = ''
  if (t === 'overview') loadOverview()
  if (t === 'training') { loadTraining(); loadFt() }
  if (t === 'library') loadFiles()
  if (t === 'answers') loadAnswers()
  if (t === 'say') loadSays()
  if (t === 'models') loadModels()
}
watch(tab, loadTab)
onMounted(() => {
  loadTab(tab.value)
  if (tab.value !== 'training') loadTraining()
  nextTick(placeMarker)
  window.addEventListener('resize', placeMarker)
})
onBeforeUnmount(() => {
  clearTimeout(poll)
  clearTimeout(trainPoll)
  clearTimeout(ftPoll)
  player?.pause()
  window.removeEventListener('resize', placeMarker)
})
</script>

<template>
  <div class="page dash">
    <!-- ------------------------------------------------------------ header -->
    <header class="dash-head">
      <div class="head-id">
        <span class="head-badge" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="22" height="22"><path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z" fill="currentColor"/></svg>
        </span>
        <div>
          <h1>AI Dashboard</h1>
          <p class="muted">Feed Tusome AI your school's material, train it, and choose the models people use.</p>
        </div>
      </div>
      <div class="head-actions">
        <button class="train-btn" :class="{ busy: runningNow, waiting: (training?.waiting ?? 0) > 0 }" :disabled="starting || !!runningNow || !training?.waiting" :title="!runningNow && !training?.waiting ? 'Nothing new to train. Add files in the Library first.' : undefined" @click="train(false)">
          <span class="train-spark" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="17" height="17"><path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z" fill="currentColor"/></svg>
          </span>
          <template v-if="runningNow">Training {{ runningNow.done }}/{{ runningNow.total }}</template>
          <template v-else>Train</template>
          <span v-if="!runningNow && (training?.waiting ?? 0) > 0" class="train-count" :title="`${training?.waiting} new pieces to learn`">{{ training?.waiting }}</span>
        </button>
        <RouterLink to="/" class="secondary-link">Chat</RouterLink>
      </div>
    </header>

    <!-- ------------------------------------------------------------ tabs -->
    <nav class="dtabs" role="tablist">
      <span class="dtab-marker" :style="{ transform: `translateX(${marker.left}px)`, width: `${marker.width}px` }" aria-hidden="true"></span>
      <button
        v-for="t in TABS"
        :key="t.key"
        ref="tabEls"
        role="tab"
        :aria-selected="tab === t.key"
        :class="{ on: tab === t.key }"
        @click="tab = t.key"
      >
        <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path :d="t.icon" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>
        {{ t.label }}
        <span v-if="t.key === 'training' && (training?.waiting ?? 0) > 0 && !runningNow" class="dot-new" aria-label="new pieces to train"></span>
      </button>
    </nav>

    <Transition name="pop">
      <p v-if="error" class="flash bad" role="alert">{{ error }} <button class="link" @click="error = ''">Close</button></p>
    </Transition>
    <Transition name="pop">
      <p v-if="notice" class="flash good" role="status">{{ notice }}</p>
    </Transition>

    <Transition name="swap" mode="out-in">
      <!-- ------------------------------------------------------------ overview -->
      <section v-if="tab === 'overview'" key="overview">
        <div v-if="!ov" class="stats">
          <div v-for="i in 4" :key="i" class="stat skel"></div>
        </div>
        <template v-else>
          <div class="stats">
            <div class="stat" style="--i: 0">
              <span class="stat-icon s1"><svg viewBox="0 0 24 24" width="18" height="18"><path d="M5 5h14v10H9l-4 4z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg></span>
              <span class="stat-n">{{ shown.today ?? 0 }}</span><span class="stat-l">questions in the last 24 hours</span>
            </div>
            <div class="stat" style="--i: 1">
              <span class="stat-icon s2"><svg viewBox="0 0 24 24" width="18" height="18"><path d="M4 19V9M10 19V5M16 19v-7M22 19H2" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg></span>
              <span class="stat-n">{{ shown.week ?? 0 }}</span><span class="stat-l">this week, from {{ ov.people_week }} {{ ov.people_week === 1 ? 'person' : 'people' }}</span>
            </div>
            <div class="stat" style="--i: 2">
              <span class="stat-icon s3"><svg viewBox="0 0 24 24" width="18" height="18"><path d="M4 5a2 2 0 0 1 2-2h4v18H6a2 2 0 0 1-2-2z M10 3h8a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-8" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg></span>
              <span class="stat-n">{{ shown.files ?? 0 }}</span><span class="stat-l">library files, {{ ov.library.pieces }} pieces</span>
            </div>
            <div class="stat" style="--i: 3">
              <span class="stat-icon s4"><svg viewBox="0 0 24 24" width="18" height="18"><path d="M5 12l4 4 10-10" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg></span>
              <span class="stat-n">{{ shown.answers ?? 0 }}</span><span class="stat-l">taught answers</span>
            </div>
          </div>

          <div class="grid2">
            <div class="card lift" style="--i: 4">
              <h2 class="card-title">AI knowledge</h2>
              <div class="know">
                <div class="know-bar"><span :style="{ width: `${Math.round(ringPct * 100)}%` }"></span></div>
                <p class="small">
                  <b>{{ Math.round(ringPct * 100) }}%</b> of the library is trained
                  ({{ training?.trained ?? 0 }} of {{ training?.pieces ?? 0 }} pieces).
                  <template v-if="(training?.waiting ?? 0) > 0">{{ training?.waiting }} new pieces are waiting.</template>
                </p>
              </div>
              <button class="link small" @click="tab = 'training'">Open training</button>
            </div>
            <div class="card lift" style="--i: 5">
              <h2 class="card-title">Answers this week, by model</h2>
              <p v-if="!ov.answers_by_model.length" class="muted small">No answers yet this week.</p>
              <ul class="bars">
                <li v-for="(m, i) in ov.answers_by_model" :key="m.name" :style="{ '--i': i }">
                  <span class="bar-label">{{ m.name }}</span>
                  <span class="bar"><span :style="{ width: `${(m.answers / modelMax) * 100}%` }"></span></span>
                  <b>{{ m.answers }}</b>
                </li>
              </ul>
            </div>
            <div class="card lift" style="--i: 6">
              <h2 class="card-title">Models</h2>
              <ul class="kv">
                <li v-for="m in ov.models" :key="m.key">
                  <span><span class="mp-dot" :data-key="m.key"></span>{{ m.name }}<span v-if="m.default" class="tag">Default</span><span v-if="!m.enabled" class="tag off">Hidden</span></span>
                  <span class="state" :data-on="m.available"><i class="pulse" v-if="m.loaded"></i>{{ m.loaded ? 'Loaded' : m.available ? 'Ready' : 'Not running' }}</span>
                </li>
              </ul>
              <button class="link small" @click="tab = 'models'">Change models</button>
            </div>
            <div class="card lift" style="--i: 7">
              <h2 class="card-title">People</h2>
              <p class="muted small">{{ peopleTotal }} active accounts</p>
              <ul class="kv">
                <li v-for="r in (['student', 'teacher', 'hod', 'admin'] as Role[])" :key="r"><span>{{ ROLE_LABEL[r] }}</span><b>{{ ov.people[r] ?? 0 }}</b></li>
              </ul>
            </div>
            <div class="card lift" style="--i: 8">
              <h2 class="card-title">School website facts</h2>
              <p class="small">{{ ov.school_facts.cards }} fact cards from the school's public website, last read {{ when(ov.school_facts.updated) }}. They refresh by themselves.</p>
              <p class="muted small">Staff lists, fees, term dates, clubs and news come from there. Add anything else in the Library.</p>
            </div>
          </div>
        </template>
      </section>

      <!-- ------------------------------------------------------------ training -->
      <section v-else-if="tab === 'training'" key="training">
        <div class="train-hero card">
          <div class="ring-wrap" :class="{ spinning: runningNow }">
            <svg viewBox="0 0 120 120" width="148" height="148" aria-hidden="true">
              <circle cx="60" cy="60" r="54" class="ring-bg" />
              <circle cx="60" cy="60" r="54" class="ring-fg" :style="{ strokeDasharray: RING, strokeDashoffset: RING * (1 - ringPct) }" />
            </svg>
            <div class="ring-text">
              <b>{{ Math.round(ringPct * 100) }}%</b>
              <span>{{ runningNow ? 'training' : 'trained' }}</span>
            </div>
          </div>
          <div class="train-main">
            <h2>{{ runningNow ? 'Tusome AI is learning your library' : (training?.waiting ?? 0) > 0 ? 'New material to learn' : training?.pieces ? 'Up to date' : 'Nothing to train yet' }}</h2>
            <p class="muted">
              <template v-if="runningNow">Reading piece {{ runningNow.done }} of {{ runningNow.total }}. You can leave this page; it carries on.</template>
              <template v-else-if="(training?.waiting ?? 0) > 0">{{ training?.waiting }} pieces from new files have not been learned yet. Until then they are found by their words only.</template>
              <template v-else-if="training?.pieces">All {{ training?.pieces }} pieces are learned. Add files in the Library, then train again.</template>
              <template v-else>Add files in the Library first, then press Train.</template>
            </p>
            <div class="train-buttons">
              <button class="primary big" :disabled="starting || !!runningNow || !(training?.waiting)" @click="train(false)">
                {{ runningNow ? 'Training...' : `Train ${training?.waiting ?? 0} new pieces` }}
              </button>
              <button class="secondary" :disabled="starting || !!runningNow || !training?.pieces" @click="train(true)">Train everything again</button>
            </div>
            <div class="train-nums">
              <span><b>{{ training?.pieces ?? 0 }}</b> pieces</span>
              <span><b>{{ training?.trained ?? 0 }}</b> learned</span>
              <span><b>{{ training?.waiting ?? 0 }}</b> waiting</span>
            </div>
          </div>
        </div>

        <!-- fine-tuning: the model's own weights -->
        <div class="card ft">
          <div class="ft-head">
            <span class="ft-badge" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="20" height="20"><path d="M12 2a4 4 0 0 1 4 4v1a3 3 0 0 1 2 5 3 3 0 0 1-2 5v1a4 4 0 0 1-8 0v-1a3 3 0 0 1-2-5 3 3 0 0 1 2-5V6a4 4 0 0 1 4-4z M12 6v12" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg>
            </span>
            <div>
              <h2 class="card-title">Fine-tune the models</h2>
              <p class="muted small">Puts your school's knowledge into the models themselves: Tusome Swift and Tusome Classic are trained
                on your questions and answers (LoRA), and from then on everyone who picks them gets the trained version. The original
                files are kept, so you can go back at any time. About half the questions are also trained misspelt ("phyiscs",
                "scheem of work"), so the models learn to read questions typed in a hurry.</p>
              <p class="ft-safe small">
                <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>
                <span>Only material for <b>everyone</b> is trained in. Staff-only files and answers (marking guides, answer keys) are never put
                into a model, because anything in a model can come out for anyone; they reach only the people allowed, by search.</span>
              </p>
            </div>
          </div>

          <ol class="ft-steps">
            <li :class="{ ok: (ft?.examples ?? 0) >= 5 }">
              <span class="ft-n">1</span>
              <div class="ft-body">
                <b>Prepare examples</b>
                <p class="muted small">Questions with their answers: your taught answers, the staff page, and questions the AI writes from each library piece. Check them and switch off any that are wrong.</p>
                <div class="ft-row">
                  <span class="ft-count"><b>{{ ft?.examples ?? 0 }}</b> examples</span>
                  <span v-for="(n, k) in ft?.by_source ?? {}" :key="k" class="tag off">{{ SOURCE[k] ?? k }}: {{ n }}</span>
                </div>
                <div class="ft-row">
                  <label class="inline small check"><input v-model="ftLibrary" type="checkbox" /> Write questions from the library too</label>
                  <button class="secondary" :disabled="ftBusy || !!ftRunning" @click="ftPrepare">{{ ft?.examples ? 'Make them again' : 'Prepare examples' }}</button>
                  <button class="link" @click="ftShow = !ftShow">{{ ftShow ? 'Hide examples' : 'See and check examples' }}</button>
                </div>
              </div>
            </li>
            <li :class="{ ok: ftAnyTrained }">
              <span class="ft-n">2</span>
              <div class="ft-body">
                <b>Train a model</b>
                <div class="ft-models">
                  <button v-for="m in ft?.models ?? []" :key="m.key" type="button" class="ft-model" :class="{ on: ftBase === m.key, off: !m.trainable }"
                    :disabled="!m.trainable" :title="m.why_not ?? ''" @click="ftBase = m.key">
                    <span class="mp-dot" :data-key="m.key"></span>
                    <span class="ft-model-txt"><b>{{ m.name }}</b><span>{{ m.what }}</span>
                      <span v-if="m.trained_run" class="tag">Trained (run {{ m.trained_run }})</span>
                      <span v-else-if="!m.trainable" class="tag off">By search only</span>
                      <span v-else-if="!m.ready" class="tag off">Weights downloading</span>
                    </span>
                  </button>
                </div>
                <p v-if="ft?.models.find((m) => !m.trainable)" class="muted small">{{ ft?.models.find((m) => !m.trainable)?.why_not }}</p>
                <p class="muted small">Runs in the background on this computer; chat keeps working. {{ ftModel?.name }}: about {{ ftEstimate }} for {{ ft?.examples ?? 0 }} examples.</p>
                <div class="ft-row">
                  <label class="inline small">Rounds over the examples
                    <select v-model.number="ftEpochs"><option v-for="n in [1, 2, 3, 4, 5, 6, 8, 10]" :key="n" :value="n">{{ n }}</option></select>
                  </label>
                  <button class="primary" :disabled="ftBusy || !!ftRunning || (ft?.examples ?? 0) < 5 || !ftModel?.ready || !ftModel?.trainable" @click="ftTrain">Train {{ ftModel?.name ?? '' }}</button>
                  <button v-if="ftRunning" class="link danger" @click="ftPost('/api/admin/finetune/stop', {}, 'Stopping...')">Stop</button>
                </div>
                <p v-if="ftModel && ftModel.trainable && !ftModel.ready" class="bad small">{{ ftModel.name }}'s original weights for training are not here yet (models/hf).</p>
              </div>
            </li>
            <li :class="{ ok: ftAnyTrained }">
              <span class="ft-n">3</span>
              <div class="ft-body">
                <b>In use</b>
                <p class="muted small">When training ends, that model answers everyone with its trained version by itself. Nothing new appears under the message box.</p>
                <ul class="ft-inuse">
                  <li v-for="m in ft?.models ?? []" :key="m.key">
                    <span class="mp-dot" :data-key="m.key"></span><b>{{ m.name }}</b>
                    <span v-if="m.trained_run" class="small">trained version (run {{ m.trained_run }})<template v-if="!m.serving"> · starting...</template></span>
                    <span v-else class="muted small">original{{ m.trainable ? '' : ', with your library by search' }}</span>
                    <button v-if="m.trained_run" class="link" @click="ftPost(`/api/admin/finetune/models/${m.key}/original`, {}, `${m.name} uses the original again`)">Use the original</button>
                  </li>
                </ul>
              </div>
            </li>
          </ol>

          <Transition name="pop">
            <div v-if="ftRunning" class="ft-live">
              <div class="ft-live-top">
                <span class="pulse"></span>
                <b>{{ STAGE[ftRunning.stage] ?? ftRunning.stage }}</b>
                <span class="muted small" v-if="ftRunning.kind === 'train' && ftRunning.stage === 'training'">
                  step {{ ftRunning.step }} of {{ ftRunning.total_steps }} · {{ mins(ftRunning.seconds_left) }}
                </span>
                <span class="muted small" v-else-if="ftRunning.kind === 'prepare'">piece {{ ftRunning.step }} of {{ ftRunning.total_steps }} · {{ ftRunning.examples }} examples</span>
              </div>
              <div class="run-bar big"><span :style="{ width: `${ftRunning.total_steps ? (ftRunning.step / ftRunning.total_steps) * 100 : 3}%` }"></span></div>
              <p v-if="ftRunning.loss != null" class="small muted">
                Error on the examples (loss): {{ ftRunning.first_loss }} at the start, <b>{{ ftRunning.loss }}</b> now. Lower means it has learned more.
              </p>
            </div>
          </Transition>

          <Transition name="expand">
            <div v-if="ftShow" class="ft-examples">
              <div class="toolbar">
                <input v-model="ftSearch" type="search" placeholder="Search examples" aria-label="Search examples" @input="loadFtExamples" />
                <span class="muted small">{{ ftTotal }} examples</span>
              </div>
              <form class="ft-add" @submit.prevent="ftAdd">
                <input v-model="ftNew.question" required minlength="3" placeholder="Add a question" aria-label="Question" />
                <input v-model="ftNew.answer" required placeholder="and its correct answer" aria-label="Its correct answer" />
                <button class="secondary">Add</button>
              </form>
              <ul>
                <li v-for="e in ftExamples" :key="e.id" :class="{ off: !e.enabled }">
                  <div class="ft-q"><b>{{ e.question }}</b><span class="tag off">{{ SOURCE[e.source] ?? e.source }}</span></div>
                  <p>{{ e.answer }}</p>
                  <div class="ft-ex-foot">
                    <span class="muted small">{{ e.source_title }}</span>
                    <span class="spacer"></span>
                    <label class="switch small">
                      <input type="checkbox" :checked="e.enabled" @change="ftPatch(e, { enabled: ($event.target as HTMLInputElement).checked })" />
                      <span class="switch-track"><span class="switch-dot"></span></span>{{ e.enabled ? 'Use' : 'Skip' }}
                    </label>
                    <button class="link danger" @click="ftDelete(e)">Delete</button>
                  </div>
                </li>
              </ul>
            </div>
          </Transition>

          <ul v-if="ft?.runs.some((r) => r.kind === 'train')" class="runs ft-runs">
            <li v-for="r in ft.runs.filter((x) => x.kind === 'train')" :key="r.id" class="run" :data-state="r.state">
              <span class="run-dot"></span>
              <div class="run-main">
                <b>{{ modelName(r.base) }}, run {{ r.id }}<span v-if="r.active" class="tag">In use</span></b>
                <span class="muted small">{{ when(r.started_at) }} · {{ r.examples }} examples, {{ r.epochs }} rounds<template v-if="r.loss != null"> · loss {{ r.first_loss }} to {{ r.loss }}</template> · {{ r.state }}</span>
                <span v-if="r.error" class="bad small">{{ r.error }}</span>
              </div>
              <button v-if="r.state === 'done' && !r.active" class="secondary" @click="ftPost(`/api/admin/finetune/runs/${r.id}/use`, {}, 'Switched to that trained version')">Use this one</button>
            </li>
          </ul>
        </div>

        <h2 class="sec-title">How Tusome AI learns</h2>
        <div class="steps">
          <div class="step card lift" style="--i: 0">
            <span class="step-n">1</span>
            <h3>Read</h3>
            <p>Every file you add is read (scanned pages too) and cut into pieces of about 1,100 characters.</p>
          </div>
          <div class="step card lift" style="--i: 1">
            <span class="step-n">2</span>
            <h3>Train</h3>
            <p>A search model, BGE-small, turns each piece into 384 numbers that stand for its meaning (an embedding).</p>
          </div>
          <div class="step card lift" style="--i: 2">
            <span class="step-n">3</span>
            <h3>Find</h3>
            <p>A question gets numbers the same way. Pieces that mean the same (cosine similarity) or share its rare words (TF-IDF) are picked.</p>
          </div>
          <div class="step card lift" style="--i: 3">
            <span class="step-n">4</span>
            <h3>Answer</h3>
            <p>The chosen model answers from those pieces, with their names and figures exactly as written.</p>
          </div>
        </div>
        <p class="muted small note">
          This search works for all three models and for every file, staff-only ones included (each person only gets what their
          role allows). A file can be corrected or removed at any time and the answers change at once. Fine-tuning, above, also
          puts the material for everyone into Swift and Classic themselves.
        </p>

        <div class="runs-head">
          <h2 class="sec-title">Training runs</h2>
          <div v-if="training?.runs.some((r) => r.state !== 'running')" class="runs-clear">
            <button v-if="failedRuns" class="link danger" @click="clearRun(undefined, 'failed')">Clear stopped runs ({{ failedRuns }})</button>
            <button class="link danger" @click="clearRun(undefined, 'all')">Clear all</button>
          </div>
        </div>
        <p v-if="!training?.runs.length" class="muted">No training yet.</p>
        <ul class="runs">
          <li v-for="(r, i) in training?.runs ?? []" :key="r.id" class="run" :data-state="r.state" :style="{ '--i': i }">
            <span class="run-dot"></span>
            <div class="run-main">
              <b>{{ r.state === 'running' ? 'Training now' : r.state === 'done' ? (r.full ? 'Trained everything again' : 'Trained new pieces') : 'Training stopped' }}</b>
              <span class="muted small">
                {{ when(r.started_at) }} · {{ r.done }} of {{ r.total }} pieces from {{ r.files }} {{ r.files === 1 ? 'file' : 'files' }}<template v-if="took(r)"> · {{ took(r) }}</template>
              </span>
              <span v-if="r.error" class="bad small">{{ r.error }}</span>
            </div>
            <div v-if="r.state === 'running'" class="run-bar"><span :style="{ width: `${r.total ? (r.done / r.total) * 100 : 0}%` }"></span></div>
            <button v-else class="link danger run-x" title="Clear this run from the list" @click="clearRun(r.id)">Clear</button>
          </li>
        </ul>
      </section>

      <!-- ------------------------------------------------------------ library -->
      <section v-else-if="tab === 'library'" key="library">
        <div
          class="drop card"
          :class="{ over: dragging }"
          @dragover.prevent="dragging = true"
          @dragleave.prevent="dragging = false"
          @drop.prevent="onDrop"
        >
          <span class="drop-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="28" height="28"><path d="M12 16V4M7 9l5-5 5 5M5 20h14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>
          </span>
          <p class="drop-title">Drop files here, or <button class="link" @click="picker?.click()">choose files</button></p>
          <p class="muted small">PDF (scanned pages too), Word, Excel, PowerPoint, CSV or text, up to 40 MB each. An Excel sheet with "Question" and "Answer" columns becomes taught answers. Press Train afterwards.</p>
          <label class="inline small">For
            <select v-model="audience">
              <option v-for="a in AUDIENCE" :key="a.key" :value="a.key">{{ a.label }}</option>
            </select>
          </label>
          <input ref="picker" type="file" :accept="ACCEPT" multiple hidden @change="addFiles(($event.target as HTMLInputElement).files); ($event.target as HTMLInputElement).value = ''" />
        </div>
        <TransitionGroup name="list" tag="ul" class="uploads">
          <li v-for="u in uploads" :key="u.name" :class="{ bad: u.error, done: u.done }">
            <span>{{ u.error ? `${u.name}: ${u.error}` : u.done ? `${u.name} added` : `Adding ${u.name}...` }}</span>
            <span v-if="!u.error && !u.done" class="up-bar"><span></span></span>
          </li>
        </TransitionGroup>

        <div v-if="(training?.waiting ?? 0) > 0 && !runningNow" class="train-nudge">
          <span>{{ training?.waiting }} new pieces are not trained yet.</span>
          <button class="primary" @click="train(false)">Train now</button>
        </div>

        <div class="toolbar">
          <input v-model="libSearch" type="search" placeholder="Search the library" aria-label="Search the library" />
          <span class="muted small">{{ files.length }} {{ files.length === 1 ? 'file' : 'files' }}</span>
        </div>
        <div v-if="!filesLoaded" class="files"><div v-for="i in 3" :key="i" class="file skel-row"></div></div>
        <p v-else-if="!files.length" class="empty-note">No files yet. Add the school's handbook, rules, programmes, past circulars or notes, then press Train.</p>
        <TransitionGroup name="list" tag="ul" class="files">
          <li v-for="(f, i) in shownFiles" :key="f.id" class="file" :class="{ off: !f.enabled }" :style="{ '--i': i }">
            <div class="file-row">
              <span class="ftype" :data-type="f.type">{{ f.type }}</span>
              <div class="file-main">
                <button class="file-title" @click="toggleOpen(f)">{{ f.title }}</button>
                <span class="muted small">
                  {{ f.filename }} · {{ size(f.size) }} ·
                  <template v-if="f.state === 'reading'"><span class="reading"><i class="pulse"></i>Reading...</span></template>
                  <template v-else-if="f.state === 'failed'"><span class="bad">Could not read: {{ f.error }}</span></template>
                  <template v-else>{{ f.pieces }} pieces, {{ f.chars.toLocaleString() }} characters</template>
                </span>
                <span v-if="f.note" class="file-note small">{{ f.note }}</span>
              </div>
              <select :value="f.audience" title="Who the assistants use it for" @change="patchFile(f, { audience: ($event.target as HTMLSelectElement).value as LibFile['audience'] })">
                <option v-for="a in AUDIENCE" :key="a.key" :value="a.key">{{ a.short }}</option>
              </select>
              <label class="switch" :title="f.enabled ? 'In use: switch off to stop using it' : 'Switched off'">
                <input type="checkbox" :checked="f.enabled" @change="patchFile(f, { enabled: ($event.target as HTMLInputElement).checked })" />
                <span class="switch-track"><span class="switch-dot"></span></span>
              </label>
              <div class="file-actions">
                <button class="link" @click="renameFile(f)">Rename</button>
                <button class="link" @click="download(f)">Download</button>
                <button v-if="f.state !== 'reading'" class="link" @click="reread(f)">Read again</button>
                <button class="link danger" @click="removeFile(f)">Remove</button>
              </div>
            </div>
            <Transition name="expand">
              <div v-if="opened === f.id" class="file-text">
                <p v-if="!openedText" class="muted small">Loading...</p>
                <template v-else>
                  <p class="muted small">What the assistants read from this file:</p>
                  <div v-for="(a, j) in openedText.answers" :key="`a${j}`" class="piece">
                    <b>Q: {{ a.question }}</b>
                    <p>{{ a.answer }}</p>
                  </div>
                  <div v-for="(p, j) in openedText.pieces" :key="j" class="piece">
                    <b v-if="p.heading">{{ p.heading }}</b>
                    <p>{{ p.text }}</p>
                  </div>
                </template>
              </div>
            </Transition>
          </li>
        </TransitionGroup>
      </section>

      <!-- ------------------------------------------------------------ taught answers -->
      <section v-else-if="tab === 'answers'" key="answers">
        <form class="card teach" @submit.prevent="teach">
          <p class="muted small">
            When someone asks this question (in any order, with small differences), Tusome AI gives your answer word for word.
            Questions close to it get your answer as material for the reply. Taught answers work at once, no training needed.
          </p>
          <label>Question<input v-model="newAnswer.question" required minlength="3" maxlength="500" placeholder="When does Term II begin?" /></label>
          <label>Answer<textarea v-model="newAnswer.answer" required rows="3" maxlength="6000" placeholder="Term II begins on Monday 26 May 2026. Students report by 5:00 pm."></textarea></label>
          <div class="teach-foot">
            <label class="inline small">For
              <select v-model="newAnswer.audience">
                <option v-for="a in AUDIENCE" :key="a.key" :value="a.key">{{ a.short.toLowerCase() }}</option>
              </select>
            </label>
            <button class="primary">Save answer</button>
          </div>
        </form>
        <div class="toolbar">
          <input v-model="answerSearch" type="search" placeholder="Search answers" aria-label="Search answers" />
          <span class="muted small">{{ taught.length }} {{ taught.length === 1 ? 'answer' : 'answers' }}</span>
        </div>
        <p v-if="answersLoaded && !taught.length" class="empty-note">No taught answers yet.</p>
        <TransitionGroup name="list" tag="ul" class="answers">
          <li v-for="(a, i) in shownAnswers" :key="a.id" class="answer card lift" :class="{ off: !a.enabled }" :style="{ '--i': i }">
            <template v-if="editingAnswer === a.id">
              <label>Question<input v-model="editAnswer.question" maxlength="500" /></label>
              <label>Answer<textarea v-model="editAnswer.answer" rows="3" maxlength="6000"></textarea></label>
              <div class="teach-foot">
                <button class="secondary" @click="editingAnswer = null">Cancel</button>
                <button class="primary" @click="patchAnswer(a, editAnswer)">Save</button>
              </div>
            </template>
            <template v-else>
              <p class="q">{{ a.question }}</p>
              <p class="a">{{ a.answer }}</p>
              <div class="answer-foot">
                <span class="muted small">{{ audienceName(a.audience) }}<template v-if="a.from_file"> · from {{ a.from_file }}</template></span>
                <span class="spacer"></span>
                <label class="switch small">
                  <input type="checkbox" :checked="a.enabled" @change="patchAnswer(a, { enabled: ($event.target as HTMLInputElement).checked })" />
                  <span class="switch-track"><span class="switch-dot"></span></span>
                  {{ a.enabled ? 'In use' : 'Off' }}
                </label>
                <template v-if="!a.from_file">
                  <select class="mini" :value="a.audience" title="Who may get this answer" @change="patchAnswer(a, { audience: ($event.target as HTMLSelectElement).value as Audience })">
                    <option v-for="x in AUDIENCE" :key="x.key" :value="x.key">{{ x.short }}</option>
                  </select>
                  <button class="link" @click="startEditAnswer(a)">Edit</button>
                  <button class="link danger" @click="removeAnswer(a)">Delete</button>
                </template>
              </div>
            </template>
          </li>
        </TransitionGroup>
      </section>

      <!-- ------------------------------------------------------------ pronunciation -->
      <section v-else-if="tab === 'say'" key="say">
        <div class="card say-test">
          <p class="muted small">
            Teach the voice how to say words. Type a word as it is written and how it should sound: "ST" said as "Saint".
            Only the sound changes; the text on screen stays as written. Works at once in every read-aloud, no training needed.
          </p>
          <div class="say-row">
            <input v-model="listenText" maxlength="500" placeholder="Type a sentence to hear it" aria-label="Sentence to hear" @keydown.enter.prevent="listen(listenText)" />
            <select v-model="listenVoice" title="Voice">
              <option value="female_uk">Female (UK)</option>
              <option value="male_uk">Male (UK)</option>
              <option value="female_us">Female (US)</option>
              <option value="male_us">Male (US)</option>
            </select>
            <button class="primary listen-btn" :class="{ on: listening === 'box' }" :disabled="!!listening" @click="listen(listenText)">
              <span class="wave" aria-hidden="true"><i></i><i></i><i></i></span>{{ listening === 'box' ? 'Speaking...' : 'Listen' }}
            </button>
          </div>
          <Transition name="pop"><p v-if="heard" class="heard small">The voice was given: <b>{{ heard }}</b></p></Transition>
        </div>

        <form class="card say-add" @submit.prevent="addSay">
          <label>Written as<input v-model="newSay.written" required maxlength="80" placeholder="ST." /></label>
          <span class="say-arrow" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="20" height="20"><path d="M5 12h14M13 6l6 6-6 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>
          </span>
          <label>Say it as<input v-model="newSay.spoken" required maxlength="200" placeholder="Saint" /></label>
          <label class="inline small check"><input v-model="newSay.match_case" type="checkbox" /> Match capitals exactly</label>
          <button type="button" class="secondary" :disabled="!newSay.spoken.trim() || !!listening" @click="listen(newSay.spoken, 'new')">Hear it</button>
          <button class="primary">Add</button>
        </form>
        <p class="muted small">
          "Match capitals exactly" keeps a rule to that spelling only: "PRO" (the public relations officer) is spelled out,
          but "pro" stays a word. A rule never changes part of a longer word ("St" is not touched in "first").
        </p>

        <div v-if="localNames" class="card names">
          <div class="names-head">
            <h2 class="card-title">Local names <span class="tag">{{ localNames.on ? 'Read the local way' : 'Off' }}</span></h2>
            <input v-model="nameSearch" type="search" placeholder="Find a name" aria-label="Find a name" />
          </div>
          <p class="muted small">
            The voices are English, so Ugandan names are respelled for them by sound: every vowel pure (a "ah", e "eh", i "ee",
            o "oh", u "oo"), one syllable at a time. These {{ localNames.names.length }} names from the staff page, and other
            local names in answers, are read this way. If one still sounds wrong, press Fix and change how it is said.
          </p>
          <ul class="name-grid">
            <li v-for="n in shownNames" :key="n.name" :class="{ fixed: n.fixed }">
              <span class="nm">{{ n.name }}</span>
              <span class="nm-said">{{ n.fixed ? `yours: ${ownRule(n.name)?.spoken ?? '...'}` : n.said }}</span>
              <span class="nm-actions">
                <button class="link" :disabled="!!listening" @click="listen(n.name, 'n' + n.name)">{{ listening === 'n' + n.name ? '...' : 'Listen' }}</button>
                <button v-if="!n.fixed" class="link" @click="fixName(n)">Fix</button>
                <button v-else class="link" @click="editOwn(n.name)">Edit</button>
              </span>
            </li>
          </ul>
        </div>

        <div class="toolbar">
          <input v-model="saySearch" type="search" placeholder="Search the list" aria-label="Search the list" />
          <span class="muted small">{{ says.length }} {{ says.length === 1 ? 'word' : 'words' }}</span>
        </div>
        <div v-if="!saysLoaded" class="files"><div v-for="i in 3" :key="i" class="file skel-row"></div></div>
        <TransitionGroup name="list" tag="ul" class="says">
          <li v-for="(x, i) in shownSays" :key="x.id" :data-say="x.id" class="say-item" :class="{ off: !x.enabled }" :style="{ '--i': Math.min(i, 12) }">
            <template v-if="editingSay === x.id">
              <input v-model="editSay.written" maxlength="80" />
              <span class="say-arrow">→</span>
              <input v-model="editSay.spoken" maxlength="200" />
              <label class="inline small check"><input v-model="editSay.match_case" type="checkbox" /> Capitals</label>
              <span class="spacer"></span>
              <button class="link" @click="editingSay = null">Cancel</button>
              <button class="primary" @click="patchSay(x, editSay)">Save</button>
            </template>
            <template v-else>
              <code class="say-w">{{ x.written }}</code>
              <span class="say-arrow">→</span>
              <span class="say-s">"{{ x.spoken }}"</span>
              <span v-if="x.match_case" class="tag off" title="Only this exact spelling">Aa</span>
              <span class="spacer"></span>
              <button class="link" :disabled="!!listening" @click="listen(x.written, 'r' + x.id)">{{ listening === 'r' + x.id ? 'Speaking...' : 'Listen' }}</button>
              <label class="switch" :title="x.enabled ? 'In use' : 'Off'">
                <input type="checkbox" :checked="x.enabled" @change="patchSay(x, { enabled: ($event.target as HTMLInputElement).checked })" />
                <span class="switch-track"><span class="switch-dot"></span></span>
              </label>
              <button class="link" @click="startEditSay(x)">Edit</button>
              <button class="link danger" @click="removeSay(x)">Remove</button>
            </template>
          </li>
        </TransitionGroup>
      </section>

      <!-- ------------------------------------------------------------ try -->
      <section v-else-if="tab === 'try'" key="try">
        <form class="card try" @submit.prevent="runTry">
          <p class="muted small">See what Tusome AI would read before answering a question: your taught answer, or the library text it is given, and how it was found.</p>
          <div class="try-row">
            <input v-model="tryQ" placeholder="Type a question as a student or teacher would ask it" aria-label="Question to try" maxlength="1000" />
            <select v-model="tryRole" title="Who asks it">
              <option v-for="r in (['student', 'teacher', 'hod', 'admin'] as Role[])" :key="r" :value="r">Asked by: {{ ROLE_LABEL[r] }}</option>
            </select>
            <button class="primary" :disabled="trying || !tryQ.trim()">{{ trying ? 'Checking...' : 'Check' }}</button>
          </div>
        </form>
        <Transition name="swap" mode="out-in">
          <div v-if="tried" :key="JSON.stringify(tried).length">
            <div v-if="tried.taught" class="card hit">
              <p class="small"><b>Given word for word</b> (your taught answer to "{{ tried.taught.question }}"):</p>
              <p>{{ tried.taught.answer }}</p>
            </div>
            <template v-else>
              <p v-if="!tried.related.length && !tried.pieces.length" class="card muted">
                Nothing in the library covers this question, so Tusome AI answers from what the model already knows
                (and the school website facts, for questions about the school). Add a file or a taught answer, then train.
              </p>
              <div v-if="tried.related.length" class="card">
                <p class="small"><b>Taught answers sent with the question</b></p>
                <div v-for="(a, i) in tried.related" :key="i" class="piece"><b>{{ a.question }}</b><p>{{ a.answer }}</p></div>
              </div>
              <div v-if="tried.pieces.length" class="card">
                <p class="small"><b>Library text sent with the question</b></p>
                <div v-for="(p, i) in tried.pieces" :key="i" class="piece found" :style="{ '--i': i }">
                  <div class="found-head">
                    <b>{{ p.title }}<template v-if="p.heading"> ({{ p.heading }})</template></b>
                    <span class="how" :data-how="p.how">{{ HOW[p.how] }}</span>
                  </div>
                  <p>{{ p.text }}</p>
                </div>
              </div>
            </template>
          </div>
        </Transition>
      </section>

      <!-- ------------------------------------------------------------ models -->
      <section v-else-if="tab === 'models'" key="models">
        <p class="muted small">
          People choose one of these under the message box. Lesson plans, schemes of work and note explanations keep using the default.
        </p>
        <div v-for="(m, i) in modelRows" :key="m.key" class="card model lift" :class="{ off: !m.enabled }" :style="{ '--i': i }">
          <div class="model-head">
            <span class="mp-dot big" :data-key="m.key"></span>
            <h2 class="card-title">{{ m.name }}</h2>
            <span v-if="m.default" class="tag">Default</span>
            <span class="state" :data-on="m.available"><i v-if="m.loaded" class="pulse"></i>{{ m.loaded ? 'Loaded now' : m.available ? 'Ready (loads when asked)' : 'Not running' }}</span>
            <span class="spacer"></span>
            <button v-if="!m.default && m.enabled" class="secondary" @click="patchModel(m, { default: true }, `${m.name} is now the default`)">Make default</button>
            <label class="switch" :title="m.default ? 'The default model is always on' : ''">
              <input type="checkbox" :checked="m.enabled" :disabled="m.default" @change="patchModel(m, { enabled: ($event.target as HTMLInputElement).checked })" />
              <span class="switch-track"><span class="switch-dot"></span></span>
              {{ m.enabled ? 'Shown' : 'Hidden' }}
            </label>
          </div>
          <div class="model-form">
            <label>Name people see<input v-model="modelEdit[m.key].name" maxlength="60" /></label>
            <label>Description<input v-model="modelEdit[m.key].description" maxlength="200" /></label>
            <label>Model on the server<input v-model="modelEdit[m.key].model" maxlength="120" /></label>
            <label>Server address (empty: this computer's)<input v-model="modelEdit[m.key].base_url" maxlength="300" placeholder="http://127.0.0.1:8091" /></label>
          </div>
          <div class="teach-foot"><button class="primary" @click="saveModel(m)">Save</button></div>
        </div>
      </section>
    </Transition>
  </div>
</template>

<style scoped>
.dash { max-width: 1180px; }
.dash h2.card-title { font-size: 15px; margin: 0 0 8px; display: flex; align-items: center; gap: 8px; }
.small { font-size: 13px; }
.bad { color: var(--danger); }
.spacer { flex: 1; }

/* header */
.dash-head { display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap; margin-bottom: 18px; animation: rise 0.45s both; }
.head-id { display: flex; align-items: center; gap: 14px; }
.head-id h1 { margin: 0; }
.head-id p { margin: 3px 0 0; }
.head-badge { width: 46px; height: 46px; border-radius: 14px; background: var(--brand); color: #fff; display: grid; place-items: center; box-shadow: 0 8px 20px var(--brand-shadow, rgba(23, 42, 89, 0.3)); animation: float 4s ease-in-out infinite; }
.head-actions { display: flex; align-items: center; gap: 10px; }
.train-btn {
  position: relative; display: inline-flex; align-items: center; gap: 8px; height: 42px; padding: 0 18px; border-radius: 12px;
  background: var(--brand); color: #fff; font-weight: 650; font-size: 14.5px; border: 0;
  box-shadow: 0 6px 16px var(--brand-shadow, rgba(23, 42, 89, 0.28)); transition: transform 0.18s, box-shadow 0.18s, background 0.18s;
}
.train-btn:hover:not(:disabled) { background: var(--brand-hover); transform: translateY(-2px); box-shadow: 0 10px 22px var(--brand-shadow, rgba(23, 42, 89, 0.35)); }
.train-btn:active:not(:disabled) { transform: scale(0.96); }
.train-btn:disabled { opacity: 0.6; }
.train-btn.waiting:not(:disabled)::after { content: ''; position: absolute; inset: -4px; border-radius: 15px; border: 2px solid var(--brand); animation: ring-out 1.8s ease-out infinite; }
.train-btn.busy .train-spark { animation: spin 1.2s linear infinite; }
.train-spark { display: inline-grid; transition: transform 0.3s; }
.train-btn:hover .train-spark { transform: rotate(20deg) scale(1.1); }
.train-count { min-width: 22px; height: 22px; padding: 0 6px; border-radius: 999px; background: #fff; color: var(--brand); font-size: 12px; font-weight: 700; display: grid; place-items: center; animation: pop 0.4s both; }

/* tabs */
.dtabs { position: relative; display: flex; gap: 2px; padding: 4px; margin-bottom: 18px; background: var(--track); border-radius: 14px; overflow-x: auto; scrollbar-width: none; animation: rise 0.45s 0.05s both; }
.dtabs::-webkit-scrollbar { display: none; }
.dtab-marker { position: absolute; top: 4px; bottom: 4px; left: 0; border-radius: 10px; background: var(--panel); box-shadow: var(--shadow-sm); transition: transform 0.35s cubic-bezier(0.2, 0.8, 0.2, 1), width 0.35s cubic-bezier(0.2, 0.8, 0.2, 1); }
.dtabs button { position: relative; z-index: 1; display: inline-flex; align-items: center; gap: 7px; padding: 8px 14px; border: 0; border-radius: 10px; background: none; color: var(--muted); font-size: 14px; font-weight: 600; white-space: nowrap; transition: color 0.2s; }
.dtabs button:hover { color: var(--ink); }
.dtabs button.on { color: var(--brand); }
.dot-new { width: 7px; height: 7px; border-radius: 50%; background: var(--hl-strong); box-shadow: 0 0 0 0 var(--hl-strong); animation: blip 1.6s infinite; }

.flash { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 10px 14px; border-radius: 12px; margin: 0 0 14px; font-size: 14px; }
.flash.bad { background: var(--danger-bg); color: var(--danger); }
.flash.good { background: var(--ok-soft); color: var(--ok); }

/* overview */
.stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 14px; margin-bottom: 16px; }
.stat {
  --stat-accent: var(--brand);
  position: relative;
  background: linear-gradient(140deg, color-mix(in srgb, var(--stat-accent) 9%, var(--panel)), color-mix(in srgb, var(--panel) 82%, transparent));
  border: 1px solid color-mix(in srgb, var(--stat-accent) 22%, var(--line));
  border-radius: 18px;
  padding: 18px 18px 16px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  overflow: hidden;
  box-shadow: 0 8px 24px color-mix(in srgb, var(--stat-accent) 8%, transparent), inset 0 1px rgba(255, 255, 255, 0.62);
  backdrop-filter: blur(16px) saturate(1.15);
  -webkit-backdrop-filter: blur(16px) saturate(1.15);
  animation: rise 0.5s calc(var(--i, 0) * 70ms) both;
  transition: transform 0.2s, box-shadow 0.2s, border-color 0.2s;
}
.stat::before {
  content: '';
  position: absolute;
  inset: 0 0 auto;
  height: 3px;
  background: linear-gradient(90deg, var(--stat-accent), transparent 88%);
}
.stat::after {
  content: '';
  position: absolute;
  top: -54px;
  right: -44px;
  width: 132px;
  aspect-ratio: 1;
  border-radius: 50%;
  background: radial-gradient(circle, color-mix(in srgb, var(--stat-accent) 18%, transparent), transparent 70%);
  pointer-events: none;
}
.stat:nth-child(2) { --stat-accent: #d3a52f; }
.stat:nth-child(3) { --stat-accent: #5b86d6; }
.stat:nth-child(4) { --stat-accent: #358f7a; }
.stat > * { position: relative; z-index: 1; }
.stat:hover {
  transform: translateY(-2px);
  border-color: color-mix(in srgb, var(--stat-accent) 42%, var(--line));
  box-shadow: 0 14px 32px color-mix(in srgb, var(--stat-accent) 14%, transparent), inset 0 1px rgba(255, 255, 255, 0.68);
}
.stat-icon { width: 34px; height: 34px; border-radius: 10px; display: grid; place-items: center; margin-bottom: 8px; }
.stat-icon.s1, .stat-icon.s2, .stat-icon.s3, .stat-icon.s4 {
  background: color-mix(in srgb, var(--stat-accent) 14%, transparent);
  color: var(--stat-accent);
}
.stat-n { font-size: 30px; font-weight: 750; letter-spacing: -0.03em; font-variant-numeric: tabular-nums; }
.stat-l { font-size: 13px; color: var(--muted); }
.skel { min-height: 124px; background: var(--panel); }
.skel::after, .skel-row::after { content: ''; position: absolute; inset: 0; background: var(--hover); animation: shimmer 1.2s ease-in-out infinite; }
.skel-row { position: relative; height: 62px; overflow: hidden; }
.grid2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 0 16px; }
.lift { animation: rise 0.5s calc(var(--i, 0) * 60ms) both; transition: transform 0.2s, box-shadow 0.2s, border-color 0.2s; }
.lift:hover { transform: translateY(-2px); box-shadow: var(--shadow); }
.kv { list-style: none; padding: 0; margin: 8px 0 10px; }
.kv li { display: flex; justify-content: space-between; align-items: center; padding: 7px 0; border-bottom: 1px solid var(--line); font-size: 14px; }
.kv li > span:first-child { display: inline-flex; align-items: center; gap: 8px; }
.kv li:last-child { border-bottom: 0; }
.know-bar, .bar, .run-bar { height: 10px; background: var(--track); border-radius: 999px; overflow: hidden; }
.know-bar span, .bar span, .run-bar span { display: block; height: 100%; background: var(--brand); border-radius: 999px; transform-origin: left; animation: grow 0.9s cubic-bezier(0.2, 0.8, 0.2, 1) both; transition: width 0.5s; }
.know p { margin: 10px 0 4px; }
.bars { list-style: none; padding: 0; margin: 8px 0 0; display: flex; flex-direction: column; gap: 10px; }
.bars li { display: grid; grid-template-columns: 130px 1fr 44px; align-items: center; gap: 10px; font-size: 13.5px; }
.bars li .bar span { animation-delay: calc(var(--i, 0) * 90ms + 200ms); }
.bars b { text-align: right; font-variant-numeric: tabular-nums; }
.tag { font-size: 11px; font-weight: 600; color: var(--brand); background: var(--brand-softer); border: 1px solid var(--brand-soft); border-radius: 999px; padding: 1px 8px; margin-left: 6px; }
.tag.off { color: var(--muted); background: var(--track); border-color: var(--line); }
.state { display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; color: var(--danger); }
.state[data-on='true'] { color: var(--ok); }
.pulse { display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: currentColor; animation: blip 1.6s infinite; }

/* training */
.train-hero { display: flex; align-items: center; gap: 32px; flex-wrap: wrap; padding: 28px; animation: rise 0.5s both; }
.ring-wrap { position: relative; width: 148px; height: 148px; flex: none; }
.ring-wrap svg { transform: rotate(-90deg); }
.ring-bg { fill: none; stroke: var(--track); stroke-width: 10; }
.ring-fg { fill: none; stroke: var(--brand); stroke-width: 10; stroke-linecap: round; transition: stroke-dashoffset 0.8s cubic-bezier(0.2, 0.8, 0.2, 1); }
.ring-wrap.spinning::before { content: ''; position: absolute; inset: -6px; border-radius: 50%; border: 2px dashed var(--brand-soft); animation: spin 6s linear infinite; }
.ring-text { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; }
.ring-text b { font-size: 30px; letter-spacing: -0.03em; font-variant-numeric: tabular-nums; }
.ring-text span { font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.06em; }
.train-main { flex: 1; min-width: 260px; }
.train-main h2 { margin: 0 0 6px; font-size: 21px; }
.train-main > p { margin: 0 0 16px; }
.train-buttons { display: flex; gap: 10px; flex-wrap: wrap; }
button.big { padding: 11px 20px; font-size: 15px; border-radius: 12px; transition: transform 0.18s; }
button.big:hover:not(:disabled) { transform: translateY(-2px); }
.train-nums { display: flex; gap: 18px; margin-top: 16px; font-size: 13.5px; color: var(--muted); }
.train-nums b { color: var(--ink); font-size: 16px; margin-right: 3px; }
.sec-title { font-size: 16px; margin: 26px 0 12px; }
.runs-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.runs-clear { display: flex; gap: 16px; }
.run-x { opacity: 0.55; transition: opacity 0.2s; }
.run:hover .run-x, .run-x:focus-visible { opacity: 1; }
.steps { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; }
.step { margin: 0; padding: 18px; }
.step h3 { margin: 10px 0 6px; font-size: 15px; }
.step p { margin: 0; font-size: 13.5px; color: var(--ink-2); line-height: 1.55; }
.step-n { width: 30px; height: 30px; border-radius: 10px; display: grid; place-items: center; background: var(--brand-soft); color: var(--brand); font-weight: 750; }
.note { margin: 12px 2px 0; }
.runs { list-style: none; padding: 0 0 0 6px; margin: 0; border-left: 2px solid var(--line); }
.run { position: relative; display: flex; align-items: center; gap: 14px; flex-wrap: wrap; padding: 10px 0 10px 18px; animation: rise 0.4s calc(var(--i, 0) * 60ms) both; }
.run-dot { position: absolute; left: -12px; top: 15px; width: 12px; height: 12px; border-radius: 50%; background: var(--ok); box-shadow: 0 0 0 4px var(--bg); }
.run[data-state='failed'] .run-dot { background: var(--danger); }
.run[data-state='running'] .run-dot { background: var(--brand); animation: blip 1.4s infinite; }
.run-main { display: flex; flex-direction: column; gap: 2px; flex: 1; min-width: 220px; }
.run-bar { width: 200px; }

/* fine-tuning */
.ft { margin-top: 18px; animation: rise 0.5s 0.1s both; }
.ft-head { display: flex; gap: 14px; align-items: flex-start; }
.ft-head p { margin: 4px 0 0; }
.ft-badge { width: 40px; height: 40px; flex: none; border-radius: 12px; display: grid; place-items: center; background: var(--brand-soft); color: var(--brand); }
.ft-steps { list-style: none; padding: 0; margin: 16px 0 0; display: flex; flex-direction: column; gap: 4px; }
.ft-steps > li { display: flex; gap: 14px; padding: 12px 0; border-top: 1px solid var(--line); }
.ft-n { width: 28px; height: 28px; flex: none; border-radius: 50%; display: grid; place-items: center; font-weight: 700; font-size: 13px; background: var(--track); color: var(--muted); transition: background 0.3s, color 0.3s; }
.ft-steps > li.ok .ft-n { background: var(--brand); color: #fff; }
.ft-body { flex: 1; }
.ft-body p { margin: 3px 0 8px; }
.ft-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-top: 6px; }
.ft-row select { width: auto; margin-left: 6px; }
.ft-row .check { display: inline-flex; align-items: center; gap: 6px; }
.ft-count b { font-size: 18px; }
.ft-live { margin-top: 12px; padding: 14px; border-radius: 14px; background: var(--brand-softer); border: 1px solid var(--brand-soft); }
.ft-live-top { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; color: var(--brand); }
.ft-live-top b { color: var(--ink); }
.ft-live p { margin: 8px 0 0; }
.run-bar.big { width: 100%; height: 12px; }
.ft-examples { margin-top: 14px; border-top: 1px solid var(--line); padding-top: 6px; }
.ft-add { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
.ft-add input { flex: 1; min-width: 200px; }
.ft-examples ul { list-style: none; padding: 0; margin: 0; max-height: 460px; overflow: auto; display: flex; flex-direction: column; gap: 6px; }
.ft-examples li { padding: 10px 12px; border: 1px solid var(--line); border-radius: 10px; font-size: 13.5px; }
.ft-examples li.off { opacity: 0.5; }
.ft-examples li p { margin: 4px 0; white-space: pre-wrap; color: var(--ink-2); }
.ft-q { display: flex; justify-content: space-between; gap: 10px; }
.ft-ex-foot { display: flex; align-items: center; gap: 8px; }
.ft-runs { margin-top: 14px; }
.ft-safe { display: flex; gap: 8px; align-items: flex-start; margin: 10px 0 0; padding: 9px 12px; border-radius: 10px; background: var(--ok-soft); color: var(--ink-2); }
.ft-safe svg { flex: none; color: var(--ok); margin-top: 2px; }
.ft-models { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 8px; margin: 8px 0; }
.ft-model { display: flex; gap: 10px; align-items: flex-start; text-align: left; padding: 10px 12px; border-radius: 12px; border: 1px solid var(--line); background: var(--panel); color: var(--ink); transition: border-color 0.2s, background 0.2s, transform 0.2s; }
.ft-model:hover:not(:disabled) { transform: translateY(-2px); border-color: var(--line-strong); }
.ft-model.on { border-color: var(--brand); background: var(--brand-softer); box-shadow: 0 0 0 1px var(--brand); }
.ft-model.off { opacity: 0.6; cursor: not-allowed; }
.ft-model .mp-dot { margin-top: 6px; }
.ft-model-txt { display: flex; flex-direction: column; gap: 2px; font-size: 13px; }
.ft-model-txt > span { color: var(--muted); }
.ft-model-txt .tag { align-self: flex-start; margin: 4px 0 0; }
.ft-inuse { list-style: none; padding: 0; margin: 6px 0 0; display: flex; flex-direction: column; gap: 6px; }
.ft-inuse li { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 14px; }
.file-note { display: block; color: #b45309; margin-top: 2px; }
select.mini { width: auto; padding: 3px 6px; font-size: 12.5px; }
.ft-runs .tag { margin-left: 8px; }

/* library */
.drop { display: flex; flex-direction: column; align-items: center; text-align: center; gap: 6px; border-style: dashed; border-width: 2px; color: var(--ink-2); transition: border-color 0.2s, background 0.2s, transform 0.2s; animation: rise 0.45s both; }
.drop.over { border-color: var(--brand); background: var(--brand-softer); transform: scale(1.01); }
.drop-icon { width: 52px; height: 52px; border-radius: 16px; display: grid; place-items: center; background: var(--brand-soft); color: var(--brand); animation: float 3s ease-in-out infinite; }
.drop.over .drop-icon { animation: bounce 0.6s ease-in-out infinite; }
.drop-title { margin: 4px 0 0; font-weight: 650; }
.drop .muted { margin: 0 0 6px; max-width: 580px; }
.uploads { list-style: none; padding: 0; margin: 0 0 12px; font-size: 13.5px; }
.uploads li { display: flex; align-items: center; gap: 12px; padding: 6px 0; color: var(--ink-2); }
.uploads li.bad { color: var(--danger); }
.uploads li.done { color: var(--ok); }
.up-bar { width: 140px; height: 6px; border-radius: 999px; background: var(--track); overflow: hidden; }
.up-bar span { display: block; width: 40%; height: 100%; background: var(--brand); border-radius: 999px; animation: slide 1.1s ease-in-out infinite; }
.train-nudge { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 12px 16px; margin: 0 0 14px; border-radius: 14px; background: var(--brand-softer); border: 1px solid var(--brand-soft); font-size: 14px; animation: pop 0.4s both; }
.reading { display: inline-flex; align-items: center; gap: 6px; color: #d97706; }
.toolbar { display: flex; align-items: center; gap: 12px; margin: 10px 0 12px; }
.toolbar input { max-width: 320px; }
.empty-note { padding: 26px; text-align: center; color: var(--muted); border: 1px dashed var(--line-strong); border-radius: 16px; }
.files, .answers { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 8px; }
.file { background: var(--panel); border: 1px solid var(--line); border-radius: 14px; transition: border-color 0.2s, box-shadow 0.2s, transform 0.2s; }
.file:hover { border-color: var(--line-strong); box-shadow: var(--shadow-sm); }
.file.off, .answer.off, .model.off { opacity: 0.6; }
.file-row { display: flex; align-items: center; gap: 12px; padding: 12px 14px; flex-wrap: wrap; }
.ftype { font-size: 11px; font-weight: 700; padding: 4px 8px; border-radius: 8px; background: var(--track); color: var(--ink-2); min-width: 78px; text-align: center; }
.ftype[data-type='PDF'] { background: #fdecea; color: #b42318; }
.ftype[data-type='Word'] { background: #e8effc; color: #1d4ed8; }
.ftype[data-type='Excel'] { background: #e6f4ee; color: #067647; }
.ftype[data-type='PowerPoint'] { background: #fdf0e6; color: #c2410c; }
.file-main { display: flex; flex-direction: column; flex: 1; min-width: 220px; }
.file-title { background: none; border: 0; padding: 0; text-align: left; font-weight: 650; color: var(--ink); cursor: pointer; }
.file-title:hover { color: var(--brand); }
.file-row select { padding: 5px 8px; font-size: 13px; width: auto; }
.file-actions { display: flex; flex-wrap: wrap; }
button.link.danger { color: var(--danger); }
.file-text { border-top: 1px solid var(--line); padding: 12px 16px; max-height: 420px; overflow: auto; background: var(--surface-2); border-radius: 0 0 14px 14px; }
.piece { padding: 9px 0; border-bottom: 1px solid var(--line); font-size: 13.5px; }
.piece:last-child { border-bottom: 0; }
.piece p { margin: 4px 0 0; white-space: pre-wrap; color: var(--ink-2); }

/* answers, try, models */
.teach label { margin-bottom: 12px; }
.teach-foot { display: flex; align-items: center; justify-content: flex-end; gap: 10px; }
.answer { padding: 14px 16px; margin: 0; }
.answer .q { font-weight: 650; margin: 0 0 4px; }
.answer .a { margin: 0 0 8px; white-space: pre-wrap; color: var(--ink-2); }
.answer label { margin-bottom: 10px; }
.answer-foot { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.try-row { display: flex; gap: 8px; flex-wrap: wrap; }
.try-row input { flex: 1; min-width: 240px; }
.try-row select { width: auto; }
.hit { border-color: var(--brand); background: var(--brand-softer); animation: pop 0.35s both; }
.found { animation: rise 0.4s calc(var(--i, 0) * 80ms) both; }
.found-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.how { font-size: 11.5px; font-weight: 650; padding: 2px 9px; border-radius: 999px; background: var(--track); color: var(--ink-2); }
.how[data-how='meaning'] { background: var(--brand-soft); color: var(--brand); }
.how[data-how='both'] { background: var(--brand-soft); color: var(--brand); }
.model-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 12px; }
.model-head .card-title { margin: 0; }
.model-form { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px 16px; margin-bottom: 12px; }
.mp-dot { width: 9px; height: 9px; border-radius: 50%; background: var(--brand); flex: none; }
.mp-dot.big { width: 12px; height: 12px; }
.mp-dot[data-key='swift'] { background: #d9a520; }
.mp-dot[data-key='scholar'] { background: #6d8fe0; }

/* pronunciation */
.say-row { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 4px; }
.say-row input { flex: 1; min-width: 240px; }
.say-row select { width: auto; }
.listen-btn { display: inline-flex; align-items: center; gap: 8px; }
.wave { display: inline-flex; align-items: center; gap: 2px; height: 14px; }
.wave i { width: 3px; height: 5px; border-radius: 2px; background: currentColor; }
.listen-btn.on .wave i { animation: wave 0.9s ease-in-out infinite; }
.listen-btn.on .wave i:nth-child(2) { animation-delay: 0.15s; }
.listen-btn.on .wave i:nth-child(3) { animation-delay: 0.3s; }
.heard { margin: 10px 0 0; color: var(--ink-2); }
.say-add { display: flex; align-items: flex-end; gap: 12px; flex-wrap: wrap; animation: rise 0.45s 0.05s both; }
.say-add label:not(.check) { flex: 1; min-width: 180px; margin: 0; }
.say-add .check, .say-item .check { display: inline-flex; align-items: center; gap: 6px; padding-bottom: 10px; }
.say-arrow { color: var(--brand); padding-bottom: 8px; }
.says { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 6px; }
.say-item { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; padding: 10px 14px; background: var(--panel); border: 1px solid var(--line); border-radius: 12px; animation: rise 0.35s calc(var(--i, 0) * 35ms) both; transition: border-color 0.2s, box-shadow 0.2s; }
.say-item:hover { border-color: var(--line-strong); box-shadow: var(--shadow-sm); }
.say-item.off { opacity: 0.55; }
.say-item .say-arrow { padding: 0; }
.say-item input:not([type=checkbox]) { width: auto; flex: 1; min-width: 140px; }
.say-w { font-weight: 700; font-size: 14px; padding: 3px 9px; border-radius: 8px; background: var(--track); }
.say-s { font-weight: 600; color: var(--brand); }
@keyframes wave { 50% { height: 14px; } }
.names-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.names-head input { max-width: 220px; }
.name-grid { list-style: none; padding: 0; margin: 10px 0 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 6px; max-height: 360px; overflow: auto; }
.name-grid li { display: grid; grid-template-columns: 1fr auto; gap: 0 8px; padding: 8px 10px; border: 1px solid var(--line); border-radius: 10px; transition: border-color 0.2s, background 0.2s; }
.name-grid li:hover { border-color: var(--brand-soft); background: var(--brand-softer); }
.name-grid li.fixed .nm-said { color: var(--ok); }
.nm { font-weight: 650; font-size: 14px; }
.nm-said { grid-column: 1; font-size: 12.5px; color: var(--brand); }
.nm-actions { grid-column: 2; grid-row: 1 / span 2; display: flex; align-items: center; }

/* clay, as on Tusome's own cards: the figures and every row you act on are soft raised pieces */
.stat, .file, .say-item, .ft-model, .ft-examples li, .name-grid li {
  background: var(--clay); border-color: var(--glass-line); box-shadow: var(--clay-shadow);
}
.head-badge { background: var(--clay-brand); box-shadow: var(--clay-brand-shadow); flex: none; }
.stat { border-radius: 22px; }
@media (max-width: 760px) {
  .stats { grid-template-columns: 1fr 1fr; gap: 10px; }
}
.file, .say-item { border-radius: 18px; }
.files, .answers, .says { gap: 10px; padding-bottom: 6px; }
.file:hover, .say-item:hover, .stat:hover { border-color: var(--glass-line); box-shadow: var(--clay-shadow-hover); }
.file-text { border-radius: 0 0 18px 18px; }
.ft-model { border-radius: 16px; }
.ft-model.on { background: var(--clay); box-shadow: var(--clay-shadow-press), 0 0 0 2px var(--brand); }
.name-grid, .ft-examples ul { padding: 4px; }
.name-grid li:hover { background: var(--clay); border-color: var(--brand); }

/* motion */
.swap-enter-active, .swap-leave-active { transition: opacity 0.22s, transform 0.22s cubic-bezier(0.2, 0.8, 0.2, 1); }
.swap-enter-from { opacity: 0; transform: translateY(10px); }
.swap-leave-to { opacity: 0; transform: translateY(-6px); }
.pop-enter-active, .pop-leave-active { transition: opacity 0.2s, transform 0.2s; }
.pop-enter-from, .pop-leave-to { opacity: 0; transform: scale(0.97); }
.list-enter-active, .list-leave-active { transition: opacity 0.3s, transform 0.3s cubic-bezier(0.2, 0.8, 0.2, 1); }
.list-enter-from { opacity: 0; transform: translateY(8px); }
.list-leave-to { opacity: 0; transform: translateX(16px); }
.list-move { transition: transform 0.3s; }
.expand-enter-active, .expand-leave-active { transition: opacity 0.2s, max-height 0.3s; overflow: hidden; }
.expand-enter-from, .expand-leave-to { opacity: 0; max-height: 0; }
.expand-enter-to, .expand-leave-from { max-height: 420px; }
@keyframes rise { from { opacity: 0; transform: translateY(12px); } }
@keyframes pop { from { opacity: 0; transform: scale(0.9); } }
@keyframes grow { from { transform: scaleX(0); } }
@keyframes float { 50% { transform: translateY(-4px); } }
@keyframes bounce { 50% { transform: translateY(-6px); } }
@keyframes spin { to { transform: rotate(360deg); } }
@keyframes shimmer { 0%, 100% { opacity: 0.25; } 50% { opacity: 0.7; } }
@keyframes slide { 0% { transform: translateX(-100%); } 100% { transform: translateX(250%); } }
@keyframes blip { 0% { box-shadow: 0 0 0 0 currentColor; opacity: 1; } 70% { box-shadow: 0 0 0 6px transparent; } 100% { opacity: 1; } }
@keyframes ring-out { 0% { opacity: 0.7; transform: scale(1); } 100% { opacity: 0; transform: scale(1.12); } }
@media (prefers-reduced-motion: reduce) {
  .dash *, .dash { animation: none !important; transition: none !important; }
}
</style>
