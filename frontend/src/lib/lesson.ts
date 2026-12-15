import { reactive } from 'vue'
import { streamMessage, streamPost, type Message, type NoteDetail } from './api'
import type { LiveSpeech } from './liveSpeech'
import type { SpeechPlayer } from './speech'

/**
 * "Teach me this page": an overview, then the page part by part. Each
 * part's explanation is spoken sentence by sentence AS IT IS WRITTEN (live
 * speech), while the part is highlighted in the note. The next part is
 * prepared while the current one plays, and the lesson moves on by itself
 * when the last sentence of a part has been spoken.
 */

export interface LessonStep {
  kind: 'overview' | 'part'
  paras: number[] // indexes into note.paragraphs
  text: string // what the AI explains (the paragraph text)
  explanation: string
  messageId: number | null
  status: 'idle' | 'loading' | 'ready' | 'error'
}

const MIN_CHARS = 160 // merge headings and very short paragraphs into the next
const MAX_CHARS = 1500

export function buildSteps(note: NoteDetail, page: number): LessonStep[] {
  const idx = note.paragraphs.map((p, i) => ({ ...p, i })).filter((p) => p.page === page)
  const parts: LessonStep[] = []
  let buf: number[] = []
  let len = 0
  const flush = () => {
    if (!buf.length) return
    parts.push({
      kind: 'part',
      paras: buf,
      text: buf.map((i) => note.paragraphs[i].text).join(' ').slice(0, 3000),
      explanation: '',
      messageId: null,
      status: 'idle',
    })
    buf = []
    len = 0
  }
  for (const p of idx) {
    if (len && len + p.text.length > MAX_CHARS) flush()
    buf.push(p.i)
    len += p.text.length
    if (len >= MIN_CHARS) flush()
  }
  // A short last piece joins the part before it.
  if (buf.length && parts.length && len < MIN_CHARS) {
    const last = parts[parts.length - 1]
    last.paras.push(...buf)
    last.text = last.paras.map((i) => note.paragraphs[i].text).join(' ').slice(0, 3000)
    buf = []
  }
  flush()
  const overview: LessonStep = {
    kind: 'overview',
    paras: idx.map((p) => p.i),
    text: note.title,
    explanation: '',
    messageId: null,
    status: 'idle',
  }
  return parts.length > 1 ? [overview, ...parts] : parts
}

export function useLesson(live: LiveSpeech, player: SpeechPlayer) {
  const lesson = reactive({
    active: false,
    finished: false,
    paused: false,
    page: 1,
    current: 0,
    steps: [] as LessonStep[],
    conversationId: null as number | null,
    error: '',
    followUps: [] as Message[],
    asking: false,
  })
  let noteId = 0
  let run = 0 // bumps on start/stop so late callbacks from an old lesson do nothing
  let chain: Promise<unknown> = Promise.resolve()
  const pending = new Map<number, Promise<void>>()
  let abort = new AbortController()

  const owner = (k: number) => `lesson-${run}-${k}`
  /** True while step k is the one being spoken. */
  const speaking = (k: number) => lesson.current === k && live.state.owner === owner(k)

  function fetchStep(k: number): Promise<void> {
    const step = lesson.steps[k]
    if (!step) return Promise.resolve()
    const existing = pending.get(k)
    if (existing) return existing
    const myRun = run
    // Steps are fetched one after another so the conversation stays in order.
    const p = chain.then(async () => {
      if (myRun !== run || step.status === 'ready') return
      step.status = 'loading'
      step.explanation = ''
      try {
        await streamPost(
          `/api/documents/${noteId}/explain`,
          {
            paragraph_index: step.paras[0],
            selection: step.text,
            mode: step.kind === 'overview' ? 'overview' : 'page',
            conversation_id: lesson.conversationId,
          },
          (e) => {
            if (myRun !== run) return
            if (e.type === 'start') lesson.conversationId = e.conversation_id
            else if (e.type === 'delta') {
              step.explanation += e.text
              // Speak each sentence as soon as it is written.
              if (speaking(k)) live.feed(step.explanation, false)
            } else if (e.type === 'done') step.messageId = e.message_id
            else if (e.type === 'error') throw new Error(e.message)
          },
          abort.signal,
        )
        if (myRun !== run) return
        step.status = step.explanation.trim() ? 'ready' : 'error'
        if (speaking(k)) live.feed(step.explanation, true)
      } catch (e) {
        if (myRun !== run) return
        step.status = 'error'
        pending.delete(k)
        if (!(e instanceof DOMException && e.name === 'AbortError')) {
          lesson.error = e instanceof Error ? e.message : 'Could not prepare this part'
        }
      }
    })
    chain = p.catch(() => undefined)
    pending.set(k, p)
    return p
  }

  function playStep(k: number) {
    if (k >= lesson.steps.length) {
      lesson.finished = true
      lesson.paused = true
      live.stop()
      return
    }
    const myRun = run
    lesson.current = k
    lesson.finished = false
    lesson.error = ''
    player.stop()
    const step = lesson.steps[k]
    live.start(owner(k), () => {
      if (myRun === run && lesson.current === k) playStep(k + 1)
    })
    if (lesson.paused) live.pause()
    // Whatever is already written (all of it, if this part was prepared
    // ahead) is spoken now; the rest follows as it streams in.
    if (step.explanation) live.feed(step.explanation, step.status === 'ready')
    void fetchStep(k).then(() => {
      if (myRun === run && lesson.current === k) void fetchStep(k + 1) // prepare the next part
    })
  }

  function start(note: NoteDetail, page: number) {
    stop()
    run += 1
    abort = new AbortController()
    noteId = note.id
    Object.assign(lesson, {
      active: true,
      finished: false,
      paused: false,
      page,
      current: 0,
      steps: buildSteps(note, page),
      conversationId: null,
      error: '',
      followUps: [],
      asking: false,
    })
    playStep(0)
  }

  function pause() {
    lesson.paused = true
    live.pause()
  }

  function resume() {
    lesson.paused = false
    if (lesson.finished) return
    if (live.state.owner === owner(lesson.current)) live.resume()
    else playStep(lesson.current)
  }

  function goTo(k: number) {
    if (k < 0 || k >= lesson.steps.length) return
    lesson.paused = false
    playStep(k)
  }

  function retry() {
    const k = lesson.current
    pending.delete(k)
    lesson.steps[k].status = 'idle'
    lesson.steps[k].explanation = ''
    lesson.paused = false
    playStep(k)
  }

  function stop() {
    run += 1
    abort.abort()
    pending.clear()
    chain = Promise.resolve()
    live.stop()
    lesson.active = false
  }

  async function ask(question: string) {
    if (!lesson.conversationId || lesson.asking) return
    pause()
    lesson.asking = true
    const now = new Date().toISOString()
    lesson.followUps.push({ id: -1, sender: 'user', content: question, created_at: now })
    lesson.followUps.push({ id: -2, sender: 'assistant', content: '', created_at: now })
    const reply = lesson.followUps[lesson.followUps.length - 1]
    const myRun = run
    // Wait for any part still being prepared so answers stay in order.
    await chain
    try {
      await streamMessage(
        lesson.conversationId,
        question,
        (e) => {
          if (myRun !== run) return
          if (e.type === 'delta') reply.content += e.text
          else if (e.type === 'done') reply.id = e.message_id
          else if (e.type === 'error') lesson.error = e.message
        },
        abort.signal,
      )
    } catch (e) {
      if (!(e instanceof DOMException && e.name === 'AbortError')) lesson.error = 'Could not answer'
    } finally {
      lesson.asking = false
    }
  }

  return { lesson, start, pause, resume, goTo, retry, stop, ask, owner }
}
