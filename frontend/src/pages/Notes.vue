<script setup lang="ts">
import BackLink from '../components/BackLink.vue'
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, auth, isStaff, type Note } from '../lib/api'

const router = useRouter()
const notes = ref<Note[]>([])
const showForm = ref(false)
const busy = ref(false)
const error = ref('')
const form = reactive({ title: '', subject: '', class_level: '', text: '', kind: 'pdf' as 'pdf' | 'text' })
const file = ref<File | null>(null)

async function load() {
  notes.value = await api<Note[]>('/api/documents')
}

async function upload() {
  error.value = ''
  const fd = new FormData()
  fd.set('title', form.title)
  if (form.subject) fd.set('subject', form.subject)
  if (form.class_level) fd.set('class_level', form.class_level)
  if (form.kind === 'pdf') {
    if (!file.value) return (error.value = 'Choose a PDF file')
    fd.set('file', file.value)
  } else {
    fd.set('text', form.text)
  }
  busy.value = true
  try {
    const n = await api<Note>('/api/documents', { method: 'POST', body: fd })
    router.push(`/notes/${n.id}`)
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Upload failed'
  } finally {
    busy.value = false
  }
}

async function togglePublish(n: Note) {
  await api(`/api/documents/${n.id}`, { method: 'PATCH', body: JSON.stringify({ published: !n.published }) })
  await load()
}

async function remove(n: Note) {
  if (!confirm(`Delete "${n.title}"?`)) return
  await api(`/api/documents/${n.id}`, { method: 'DELETE' })
  await load()
}

onMounted(load)
</script>

<template>
  <div class="page">
    <BackLink />
    <div class="page-head">
      <h1>Notes</h1>
      <button class="primary" @click="showForm = !showForm">{{ showForm ? 'Close' : 'Add a note' }}</button>
    </div>
    <p class="muted">Open a note, select any sentence or paragraph, and Tusome AI will explain it and read it to you.</p>

    <form v-if="showForm" class="card" @submit.prevent="upload">
      <div class="form-row">
        <label>Title<input v-model="form.title" required maxlength="200" /></label>
        <label>Subject<input v-model="form.subject" maxlength="80" placeholder="Biology" /></label>
        <label>Class<input v-model="form.class_level" maxlength="40" placeholder="S.2" /></label>
      </div>
      <div class="tabs">
        <button type="button" :class="{ on: form.kind === 'pdf' }" @click="form.kind = 'pdf'">Upload PDF</button>
        <button type="button" :class="{ on: form.kind === 'text' }" @click="form.kind = 'text'">Paste text</button>
      </div>
      <input v-if="form.kind === 'pdf'" type="file" accept="application/pdf" @change="file = ($event.target as HTMLInputElement).files?.[0] ?? null" />
      <textarea v-else v-model="form.text" rows="10" placeholder="Paste the note here. Leave a blank line between paragraphs."></textarea>
      <p v-if="error" class="error">{{ error }}</p>
      <p class="muted small">
        {{ isStaff(auth.user?.role) ? 'New notes are private until you publish them.' : 'Your notes are private to you.' }}
      </p>
      <button class="primary" :disabled="busy">{{ busy ? 'Reading the note...' : 'Add note' }}</button>
    </form>

    <div class="note-grid">
      <div v-for="n in notes" :key="n.id" class="card note-card">
        <RouterLink :to="`/notes/${n.id}`" class="note-title">{{ n.title }}</RouterLink>
        <div class="muted small">
          {{ [n.subject, n.class_level].filter(Boolean).join(' · ') || 'No subject' }} · {{ n.paragraph_count }} paragraphs
        </div>
        <div class="muted small">
          {{ n.mine ? 'Yours' : `By ${n.owner_name}` }} · {{ n.published ? 'Published' : 'Private' }}
        </div>
        <div v-if="n.mine || auth.user?.role === 'admin'" class="note-actions">
          <button v-if="isStaff(auth.user?.role)" class="link" @click="togglePublish(n)">{{ n.published ? 'Unpublish' : 'Publish' }}</button>
          <button class="link" @click="remove(n)">Delete</button>
        </div>
      </div>
      <p v-if="!notes.length" class="muted">No notes yet. Add one to start.</p>
    </div>
  </div>
</template>
