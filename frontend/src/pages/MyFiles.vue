<script setup lang="ts">
import BackLink from '../components/BackLink.vue'
import { computed, onMounted, ref } from 'vue'
import { api } from '../lib/api'
import { sure } from '../lib/ask'
import { downloadFile, FORMAT_LABEL, prettySize, type MadeFile } from '../lib/files'

// the letter on each little file, as on the Create page
const FILE_MARK: Record<string, string> = { docx: 'W', pdf: 'PDF', xlsx: 'X', pptx: 'P', png: '' }

type Filter = 'all' | 'docx' | 'pdf' | 'xlsx' | 'pptx' | 'chart' | 'image'
const FILTERS: { id: Filter; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'docx', label: 'Word' },
  { id: 'pdf', label: 'PDF' },
  { id: 'xlsx', label: 'Excel' },
  { id: 'pptx', label: 'PowerPoint' },
  { id: 'chart', label: 'Charts' },
  { id: 'image', label: 'Pictures' },
]

const files = ref<MadeFile[]>([])
const loaded = ref(false)
const error = ref('')
const query = ref('')
const filter = ref<Filter>('all')
const busyId = ref<number | null>(null)

async function load() {
  try {
    files.value = await api<MadeFile[]>('/api/files')
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Could not load your files'
  } finally {
    loaded.value = true
  }
}

function matches(f: MadeFile, id: Filter) {
  if (id === 'all') return true
  if (id === 'chart' || id === 'image') return f.kind === id
  return f.kind === 'document' && f.format === id
}

const counts = computed(() => Object.fromEntries(FILTERS.map((x) => [x.id, files.value.filter((f) => matches(f, x.id)).length])))
const shownFilters = computed(() => FILTERS.filter((x) => x.id === 'all' || counts.value[x.id] > 0))

const shown = computed(() => {
  const q = query.value.trim().toLowerCase()
  return files.value.filter((f) => matches(f, filter.value) && (!q || f.title.toLowerCase().includes(q)))
})

// Today, This week, Earlier: the newest first in each
const groups = computed(() => {
  const start = new Date()
  start.setHours(0, 0, 0, 0)
  const today = start.getTime()
  const week = today - 6 * 86400000
  const out: { label: string; items: MadeFile[] }[] = [
    { label: 'Today', items: [] },
    { label: 'This week', items: [] },
    { label: 'Earlier', items: [] },
  ]
  for (const f of [...shown.value].sort((a, b) => +new Date(b.created_at) - +new Date(a.created_at))) {
    const t = new Date(f.created_at).getTime()
    out[t >= today ? 0 : t >= week ? 1 : 2].items.push(f)
  }
  return out.filter((g) => g.items.length)
})

function when(iso: string) {
  const d = new Date(iso)
  const today = new Date()
  const time = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
  if (d.toDateString() === today.toDateString()) return `Today, ${time}`
  const yesterday = new Date(today.getTime() - 86400000)
  if (d.toDateString() === yesterday.toDateString()) return `Yesterday, ${time}`
  return d.toLocaleDateString([], { day: 'numeric', month: 'short', year: d.getFullYear() === today.getFullYear() ? undefined : 'numeric' })
}

function typeLabel(f: MadeFile) {
  return f.kind === 'chart' ? 'Chart' : f.kind === 'image' ? 'Picture' : FORMAT_LABEL[f.format]
}

async function remove(f: MadeFile) {
  if (!(await sure(`Delete "${f.title}"?`, 'The file goes from Tusome AI. A copy you downloaded stays.'))) return
  error.value = ''
  try {
    await api(`/api/files/${f.id}`, { method: 'DELETE' })
    await load()
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Could not delete the file'
  }
}

async function get(f: MadeFile) {
  error.value = ''
  busyId.value = f.id
  try {
    await downloadFile(f)
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Download failed'
  } finally {
    busyId.value = null
  }
}

onMounted(load)
</script>

<template>
  <div class="page files-page">
    <header class="create-head">
      <BackLink class="create-back" />
      <div class="create-title">
        <h1>My files</h1>
        <p class="muted">Everything Tusome AI has made for you. Only you can see these.</p>
      </div>
      <RouterLink to="/create" class="primary-link files-new">
        <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="M12 5v14M5 12h14" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/></svg>
        Create something
      </RouterLink>
    </header>

    <p v-if="error" class="error" role="alert">{{ error }}</p>

    <template v-if="files.length">
      <div class="files-toolbar">
        <label class="files-search">
          <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><circle cx="11" cy="11" r="7" fill="none" stroke="currentColor" stroke-width="2"/><path d="M20 20l-3.5-3.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
          <input v-model="query" type="search" placeholder="Search your files" aria-label="Search your files" />
        </label>
        <div class="files-filters">
          <button
            v-for="x in shownFilters"
            :key="x.id"
            type="button"
            class="tp-chip files-chip"
            :class="{ on: filter === x.id }"
            :aria-pressed="filter === x.id"
            @click="filter = x.id"
          >
            {{ x.label }} <span class="files-count">{{ counts[x.id] }}</span>
          </button>
        </div>
      </div>

      <section v-for="g in groups" :key="g.label" class="files-group">
        <h2 class="files-group-title">{{ g.label }}</h2>
        <div class="files-grid">
          <article v-for="f in g.items" :key="f.id" class="card file-card">
            <div class="file-top">
              <span v-if="f.format !== 'png'" class="fmt-file big" :data-fmt="f.format" aria-hidden="true">{{ FILE_MARK[f.format] }}</span>
              <span v-else class="fmt-file big pic" :data-fmt="f.kind" aria-hidden="true">
                <svg v-if="f.kind === 'chart'" viewBox="0 0 24 24" width="20" height="20"><path d="M5 19V11M10 19V6M15 19v-5M20 19V9" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"/></svg>
                <svg v-else viewBox="0 0 24 24" width="20" height="20"><circle cx="9" cy="9" r="2.2" fill="currentColor"/><path d="M4 18l5-5 3 3 3-4 5 6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linejoin="round"/></svg>
              </span>
              <span class="file-type">{{ typeLabel(f) }}</span>
              <button type="button" class="file-del" :aria-label="`Delete ${f.title}`" title="Delete" @click="remove(f)">
                <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="M5 7h14M10 7V5h4v2M7 7l1 12h8l1-12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>
              </button>
            </div>
            <h3 class="file-title" :title="f.title">{{ f.title }}</h3>
            <p class="file-meta muted small">{{ when(f.created_at) }} · {{ prettySize(f.size) }}</p>
            <button type="button" class="secondary file-get" :disabled="busyId === f.id" @click="get(f)">
              <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="M12 4v11M7 10l5 5 5-5M5 20h14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>
              {{ busyId === f.id ? 'Getting it…' : 'Download' }}
            </button>
          </article>
        </div>
      </section>

      <div v-if="!groups.length" class="card files-none">
        <p class="muted">No files match your search.</p>
        <button type="button" class="link" @click="query = ''; filter = 'all'">Show all files</button>
      </div>
    </template>

    <p v-else-if="!loaded" class="muted" role="status">Loading your files…</p>
    <button v-else-if="error" class="secondary" @click="error = ''; load()">Try again</button>
    <div v-else class="card files-empty">
      <div class="empty-art" aria-hidden="true">
        <span class="sheet back"></span>
        <span class="sheet mid"></span>
        <span class="sheet front"><i></i><i></i><i></i><i class="short"></i></span>
      </div>
      <h2 class="empty-title">No files yet</h2>
      <p class="muted empty-sub">Make a Word, PDF, Excel or PowerPoint file in Create, or press Save as under any answer in the chat. Everything you make is kept here.</p>
      <RouterLink to="/create" class="primary-link">Create your first file</RouterLink>
    </div>
  </div>
</template>
