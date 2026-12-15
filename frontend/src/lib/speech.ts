import { reactive } from 'vue'
import { api } from './api'

export interface TimedSentence {
  text: string
  start: number
  end: number
}

interface SpeechResult {
  audio: string
  duration: number
  sentences: TimedSentence[]
}

const VOICE_KEY = 'tusome_ai_voice'
const RATE_KEY = 'tusome_ai_rate'

export const VOICES = [
  { id: 'female_uk', label: 'Female (UK)' },
  { id: 'male_uk', label: 'Male (UK)' },
  { id: 'female_us', label: 'Female (US)' },
  { id: 'male_us', label: 'Male (US)' },
]

/**
 * One audio player for a page. `owner` says which text it is reading
 * (an answer or a note paragraph), so only that text shows highlights.
 * `current` is the index of the sentence being spoken.
 */
export function useSpeech() {
  const audio = new Audio()
  let frame = 0
  let loadedFor = ''

  const state = reactive({
    owner: '' as string,
    loading: false,
    error: '',
    playing: false,
    sentences: [] as TimedSentence[],
    current: -1,
    voice: localStorage.getItem(VOICE_KEY) || 'female_uk',
    rate: Number(localStorage.getItem(RATE_KEY)) || 1,
  })

  function tick() {
    const t = audio.currentTime
    const i = state.sentences.findIndex((s, k) => t >= s.start && t < (state.sentences[k + 1]?.start ?? Infinity))
    if (i !== -1) state.current = i
    if (!audio.paused) frame = requestAnimationFrame(tick)
  }

  audio.addEventListener('play', () => {
    state.playing = true
    cancelAnimationFrame(frame)
    frame = requestAnimationFrame(tick)
  })
  audio.addEventListener('pause', () => {
    state.playing = false
    cancelAnimationFrame(frame)
  })
  let onEnded: (() => void) | null = null
  audio.addEventListener('ended', () => {
    state.playing = false
    state.current = -1
    const cb = onEnded
    if (cb) cb()
  })

  /** Plays `text`; resumes instead if it is already loaded for this owner.
   *  `ended` runs when the audio reaches its end (not on pause or stop). */
  async function play(owner: string, text: string, ended?: () => void) {
    const want = `${state.voice}\n${text}`
    if (state.owner === owner && loadedFor === want && audio.src) {
      if (ended) onEnded = ended
      audio.playbackRate = state.rate
      await audio.play()
      return
    }
    stop()
    onEnded = ended ?? null
    state.owner = owner
    state.loading = true
    state.error = ''
    try {
      const r = await api<SpeechResult>('/api/speech', {
        method: 'POST',
        body: JSON.stringify({ text, voice: state.voice }),
      })
      if (state.owner !== owner) return // something else was started meanwhile
      state.sentences = r.sentences
      loadedFor = want
      audio.src = r.audio
      audio.playbackRate = state.rate
      await audio.play()
    } catch (e) {
      state.error = e instanceof Error ? e.message : 'Could not play audio'
    } finally {
      state.loading = false
    }
  }

  function pause() {
    audio.pause()
  }

  function stop() {
    onEnded = null
    audio.pause()
    audio.removeAttribute('src')
    audio.load()
    loadedFor = ''
    state.owner = ''
    state.sentences = []
    state.current = -1
    state.playing = false
  }

  function seek(i: number) {
    const s = state.sentences[i]
    if (!s) return
    audio.currentTime = s.start
    state.current = i
    audio.playbackRate = state.rate
    audio.play()
  }

  function replaySentence() {
    seek(Math.max(state.current, 0))
  }

  function replayAll() {
    seek(0)
  }

  function setVoice(v: string) {
    state.voice = v
    localStorage.setItem(VOICE_KEY, v)
    stop()
  }

  /** Whether `owner`'s audio is loaded and can be resumed where it paused. */
  function loaded(owner: string) {
    return state.owner === owner && !!audio.src && state.sentences.length > 0
  }

  function setRate(r: number) {
    state.rate = r
    localStorage.setItem(RATE_KEY, String(r))
    audio.playbackRate = r
  }

  return { state, play, pause, stop, seek, replaySentence, replayAll, setVoice, setRate, loaded }
}

export type SpeechPlayer = ReturnType<typeof useSpeech>
