<script setup lang="ts">
import BackLink from '../components/BackLink.vue'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api, auth, embedded, isStaff, streamPost } from '../lib/api'
import { sendQuestionsToTusome } from '../lib/parent'
import { questionsForTusome } from '../lib/tusomeQuestions'
import { downloadFile, FORMAT_LABEL, imageUrl, type MadeFile } from '../lib/files'
// the letter on each little file, as the programs mark their own files
const FILE_MARK: Record<string, string> = { docx: 'W', pdf: 'PDF', xlsx: 'X', pptx: 'P' }
import { formatAnswer } from '../lib/format'

type Kind = 'document' | 'chart' | 'image'
type DocFormat = 'docx' | 'pdf' | 'xlsx' | 'pptx'
interface Template { id: string; label: string; format: DocFormat }

const kind = ref<Kind>('document')
const templates = ref<Template[]>([])
const template = ref('free')
const format = ref<DocFormat>('docx')
const prompt = ref('')
const busy = ref(false)
const status = ref('')
const error = ref('')
const preview = ref('')
const file = ref<MadeFile | null>(null)
const extra = ref<MadeFile[]>([])
const picture = ref('')
const estimate = ref<boolean | null>(null)
const imagesReady = ref(false)
let abort: AbortController | null = null

const FORMATS: { id: DocFormat; label: string; note: string }[] = [
  { id: 'docx', label: 'Word', note: 'Editable document' },
  { id: 'pdf', label: 'PDF', note: 'Ready to print or share' },
  { id: 'xlsx', label: 'Excel', note: 'Tables and sheets' },
  { id: 'pptx', label: 'PowerPoint', note: 'Slides' },
]

const EXAMPLES: Record<string, string> = {
  free: 'A one-page guide for S.3 learners on how to revise for end-of-term exams',
  notes: 'Notes on the human digestive system for S.2 Biology',
  revision: 'Revision questions on simultaneous equations for S.2',
  lesson_plan: 'S.1 Physics, states of matter, 80 minutes, class of 45 learners',
  scheme_of_work: 'S.2 Biology, Term 1, 12 teaching weeks, 4 periods a week: nutrition in plants and animals, transport in plants',
  question_paper: 'S.3 Chemistry test on acids, bases and salts: 10 multiple-choice and 3 structured questions, 1 hour, 40 marks',
  mark_sheet: 'S.2 East Mathematics, Term 2: Test 1, Test 2, Mid-term, End of term exam',
  slides: 'Introduction to photosynthesis for S.2, one lesson',
  chart: 'Bar chart of our S.2 class average marks: Maths 58, English 64, Biology 71, Chemistry 49, Physics 52, Geography 67',
  image: 'A green leaf in sunlight with water droplets',
}
const placeholder = computed(() => EXAMPLES[kind.value === 'document' ? template.value : kind.value] ?? '')

watch(template, (t) => {
  const tpl = templates.value.find((x) => x.id === t)
  if (tpl) format.value = tpl.format
})

function reset() {
  error.value = ''
  status.value = ''
  preview.value = ''
  file.value = null
  extra.value = []
  estimate.value = null
  if (picture.value) URL.revokeObjectURL(picture.value)
  picture.value = ''
}

async function generate() {
  if (!prompt.value.trim() || busy.value) return
  reset()
  busy.value = true
  abort = new AbortController()
  try {
    await streamPost(
      '/api/create',
      { kind: kind.value, format: kind.value === 'document' ? format.value : 'png', template: template.value, prompt: prompt.value },
      (e) => {
        const ev = e as unknown as Record<string, unknown>
        if (ev.type === 'status') status.value = String(ev.text)
        else if (ev.type === 'delta') preview.value += String(ev.text)
        else if (ev.type === 'replace') preview.value = String(ev.text)
        else if (ev.type === 'chart') estimate.value = Boolean(ev.estimate)
        else if (ev.type === 'file') file.value = ev.file as MadeFile
        else if (ev.type === 'error') error.value = String(ev.message)
      },
      abort.signal,
    )
    if (file.value && file.value.format === 'png') picture.value = await imageUrl(file.value)
  } catch (e) {
    if (!(e instanceof DOMException && e.name === 'AbortError')) error.value = e instanceof Error ? e.message : 'Failed'
  } finally {
    busy.value = false
    status.value = ''
    abort = null
  }
}

// A teacher's paper with multiple-choice questions can go straight into a new Tusome assessment
// (only inside Tusome: it is Tusome that opens the assessment)
const handoff = computed(() =>
  embedded.on && isStaff(auth.user?.role) && kind.value === 'document' && file.value && preview.value && !busy.value
    ? questionsForTusome(preview.value)
    : null,
)
const sent = ref(false)
watch(file, () => (sent.value = false))
function sendToTusome() {
  if (!handoff.value?.count || !file.value) return
  sendQuestionsToTusome(file.value.title, handoff.value.text)
  sent.value = true
}

const converting = ref<DocFormat | ''>('')
async function save(f: MadeFile) {
  error.value = ''
  try {
    await downloadFile(f)
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Could not get the file'
  }
}
async function alsoAs(fmt: DocFormat) {
  if (!file.value) return
  if (converting.value) return
  converting.value = fmt
  error.value = ''
  try {
    const f = await api<MadeFile>(`/api/files/${file.value.id}/convert`, { method: 'POST', body: JSON.stringify({ format: fmt }) })
    extra.value.push(f)
    await downloadFile(f)
  } catch (e) {
    error.value = e instanceof Error ? e.message : `Could not make the ${FORMAT_LABEL[fmt]} file`
  } finally {
    converting.value = ''
  }
}

onMounted(async () => {
  try {
    templates.value = await api<Template[]>('/api/create/templates')
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Could not load the kinds of document'
  }
  try {
    imagesReady.value = (await api<{ images: boolean }>('/api/health')).images
  } catch {
    imagesReady.value = false
  }
})
onBeforeUnmount(() => {
  abort?.abort()
  if (picture.value) URL.revokeObjectURL(picture.value)
})
</script>

<template>
  <div class="page create-page">
    <header class="create-head">
      <BackLink class="create-back" />
      <div class="create-title">
        <h1>Create</h1>
        <p class="muted">Tusome AI writes it, you download it. Always read it through before you use it.</p>
      </div>
      <div class="tabs create-tabs" role="group" aria-label="What to make">
        <button :class="{ on: kind === 'document' }" :aria-pressed="kind === 'document'" @click="kind = 'document'; reset()">Document</button>
        <button :class="{ on: kind === 'chart' }" :aria-pressed="kind === 'chart'" @click="kind = 'chart'; reset()">Chart</button>
        <button :class="{ on: kind === 'image' }" :aria-pressed="kind === 'image'" @click="kind = 'image'; reset()">Picture</button>
      </div>
      <RouterLink to="/files" class="secondary-link create-files">My files</RouterLink>
    </header>

    <div class="create-grid">
      <form class="card create-form" @submit.prevent="generate">
        <div class="create-body">
        <template v-if="kind === 'document'">
          <label><span class="step-title"><b>1</b>What do you want to make?</span>
            <select v-model="template">
              <option v-for="t in templates" :key="t.id" :value="t.id">{{ t.label }}</option>
            </select>
          </label>
          <div class="field-label step-title"><b>2</b>File type</div>
          <div class="format-grid">
            <button
              v-for="f in FORMATS"
              :key="f.id"
              type="button"
              class="format-opt"
              :class="{ on: format === f.id }"
              :aria-pressed="format === f.id"
              @click="format = f.id"
            >
              <span class="fmt-file" :data-fmt="f.id" aria-hidden="true">{{ FILE_MARK[f.id] ?? f.label.charAt(0) }}</span>
              <span class="fmt-text">
                <span class="fmt-name">{{ f.label }}</span>
                <span class="muted small">{{ f.note }}</span>
              </span>
              <span v-if="format === f.id" class="fmt-tick" aria-hidden="true"></span>
            </button>
          </div>
        </template>
        <p v-else-if="kind === 'chart'" class="hint-box">
          Give your own numbers and the chart is drawn exactly from them. If you leave numbers out, the AI guesses them
          and the chart is marked as an estimate.
        </p>
        <p v-else class="hint-box" :class="{ warn: !imagesReady }">
          <template v-if="imagesReady">
            Pictures are drawn on this computer without the internet. Each one takes a while here. Pictures cannot
            contain correct writing or labels; for labelled diagrams use a chart or draw them.
          </template>
          <template v-else>Picture generation is still being installed on this server.</template>
        </p>

        <label><span class="step-title"><b>{{ kind === 'document' ? 3 : 1 }}</b>Describe it</span>
          <textarea v-model="prompt" rows="6" maxlength="6000" :placeholder="placeholder"></textarea>
        </label>
        <p v-if="!isStaff(auth.user?.role) && kind === 'document'" class="muted small">
          Teachers also get lesson plans, schemes of work, question papers, mark sheets and slides.
        </p>
        </div>
        <div class="row create-foot">
          <button v-if="!busy" class="primary" :disabled="!prompt.trim() || (kind === 'image' && !imagesReady)">
            {{ kind === 'document' ? `Create ${FORMAT_LABEL[format]} file` : kind === 'chart' ? 'Create chart' : 'Create picture' }}
          </button>
          <button v-else type="button" class="secondary" @click="abort?.abort()">Stop</button>
          <button type="button" class="link" @click="prompt = placeholder">Use the example</button>
        </div>
      </form>

      <section class="card create-result">
        <div v-if="!busy && !file && !error && !preview" class="empty-result">
          <!-- a small stack of paper with the file it will be, floating on the glass -->
          <div class="empty-art" aria-hidden="true">
            <span class="sheet back"></span>
            <span class="sheet mid"></span>
            <span class="sheet front">
              <i></i><i></i><i></i><i class="short"></i>
              <span v-if="kind === 'document'" class="fmt-badge" :data-fmt="format">{{ FORMAT_LABEL[format] }}</span>
              <span v-else class="fmt-badge" data-fmt="png">{{ kind === 'chart' ? 'Chart' : 'Picture' }}</span>
            </span>
          </div>
          <h2 class="empty-title">Your {{ kind === 'document' ? 'document' : kind === 'chart' ? 'chart' : 'picture' }} will appear here</h2>
          <p class="muted empty-sub">Fill in the steps on the left, then press Create. You can download it here when it is ready.</p>
          <button type="button" class="link" @click="prompt = placeholder">Try the example</button>
        </div>
        <p v-if="status" class="status-line" role="status"><span class="spinner"></span>{{ status }}</p>
        <p v-if="error" class="error" role="alert">{{ error }}</p>

        <div v-if="file" class="file-ready">
          <span class="fmt-badge big" :data-fmt="file.format">{{ FORMAT_LABEL[file.format] }}</span>
          <div class="file-meta">
            <strong>{{ file.title }}</strong>
            <span class="muted small">Saved in My files</span>
          </div>
          <button class="primary" @click="save(file)">Download</button>
        </div>
        <div v-if="file && file.kind === 'document'" class="also-as">
          <span class="muted small">Also as</span>
          <button v-for="f in FORMATS.filter((x) => x.id !== file!.format)" :key="f.id" class="sc-btn" :disabled="!!converting" @click="alsoAs(f.id)">
            {{ converting === f.id ? 'Making it…' : f.label }}
          </button>
        </div>
        <div v-if="handoff && handoff.count" class="to-tusome">
          <span class="to-tusome-mark" aria-hidden="true">T</span>
          <div class="to-tusome-text">
            <strong>Use these questions in Tusome</strong>
            <span class="muted small">
              {{ handoff.count }} multiple-choice {{ handoff.count === 1 ? 'question' : 'questions' }} go into a new assessment.
              You check each one and its answer before they are added.
            </span>
          </div>
          <button type="button" class="primary" :disabled="sent" @click="sendToTusome">{{ sent ? 'Opening in Tusome…' : 'Send to Tusome' }}</button>
        </div>
        <p v-if="estimate === true" class="warn-line">
          These numbers were guessed by the AI, not given by you. Check them before you use this chart.
        </p>

        <img v-if="picture" :src="picture" class="result-image" :alt="file?.title" />
        <div v-if="preview" class="doc-preview answer" v-html="formatAnswer(preview)"></div>
      </section>
    </div>
  </div>
</template>
