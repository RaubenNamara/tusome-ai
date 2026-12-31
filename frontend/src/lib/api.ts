import { reactive } from 'vue'

export type Role = 'student' | 'teacher' | 'hod' | 'admin'

export interface User {
  id: number
  username: string
  full_name: string
  role: Role
  is_active: boolean
  created_at: string
  /** the AI Dashboard: the Tusome team only (from eSpace's developer portal), not a school's admins */
  can_dashboard?: boolean
  /** signs in through Tusome, so the name and password are changed there */
  from_tusome?: boolean
}

export interface Conversation {
  id: number
  title: string
  created_at: string
  updated_at: string
}

export interface Message {
  id: number
  sender: 'user' | 'assistant'
  content: string
  created_at: string
  my_rating?: number | null
}

export interface Note {
  id: number
  title: string
  subject: string | null
  class_level: string | null
  source: 'pdf' | 'text'
  published: boolean
  owner_id: number
  owner_name: string
  paragraph_count: number
  mine: boolean
}

export interface NoteDetail extends Note {
  paragraphs: { page: number; text: string }[]
}

export const isStaff = (role?: Role) => role === 'teacher' || role === 'hod' || role === 'admin'

export const ROLE_LABEL: Record<Role, string> = {
  student: 'Student',
  teacher: 'Teacher',
  hod: 'Head of Department',
  admin: 'Administrator',
}

const TOKEN_KEY = 'tusome_ai_token'

// The token lives in sessionStorage: closing the browser signs the user out,
// which suits shared school computers.
export const auth = reactive<{ token: string | null; user: User | null }>({
  token: sessionStorage.getItem(TOKEN_KEY),
  user: null,
})

export function setSession(token: string, user: User) {
  auth.token = token
  auth.user = user
  sessionStorage.setItem(TOKEN_KEY, token)
}

/** Shown inside Tusome (eSpace) in a frame: Tusome's own top bar and menu surround it. */
const EMBED_KEY = 'tusome_ai_embed'
const EMBED_TO_KEY = 'tusome_ai_embed_to'
// `to`: 'tutor' when this is the tutor panel beside Tusome's eNotes and eLibrary readers.
export const embedded = reactive({
  on: sessionStorage.getItem(EMBED_KEY) === '1',
  to: sessionStorage.getItem(EMBED_TO_KEY) === 'tutor' ? 'tutor' : '',
})
export function setEmbedded(on: boolean, to = '') {
  embedded.on = on
  embedded.to = on && to === 'tutor' ? 'tutor' : ''
  if (on) sessionStorage.setItem(EMBED_KEY, '1')
  else sessionStorage.removeItem(EMBED_KEY)
  if (embedded.to) sessionStorage.setItem(EMBED_TO_KEY, embedded.to)
  else sessionStorage.removeItem(EMBED_TO_KEY)
}
/** The hand-off address again, keeping where inside Tusome this frame is. */
export function handoffQuery() {
  if (!embedded.on) return ''
  return embedded.to ? '?embed=1&to=tutor' : '?embed=1'
}

export function clearSession() {
  auth.token = null
  auth.user = null
  sessionStorage.removeItem(TOKEN_KEY)
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message)
  }
}

async function errorMessage(r: Response): Promise<string> {
  try {
    const body = await r.json()
    if (typeof body.detail === 'string') return body.detail
    if (Array.isArray(body.detail) && body.detail[0]?.msg) return body.detail[0].msg
  } catch {
    /* not JSON */
  }
  return problemText(r.status)
}

/** What went wrong in words a person can act on, when the server gave none of its own. */
export function problemText(status: number): string {
  if (status === 0) return 'No connection to Tusome AI. Check your internet, then try again.'
  if (status === 403) return 'Your account cannot do this.'
  if (status === 404) return 'This is no longer here.'
  if (status === 413) return 'The file is too big.'
  if (status === 429) return 'Too many requests at once. Wait a minute, then try again.'
  if (status >= 500) return 'Tusome AI is not answering right now. Try again in a minute.'
  return 'That did not work. Please try again.'
}

/** fetch(), with "Failed to fetch" said in plain words. A stopped request stays a stopped request. */
async function reach(path: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(path, init)
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
    throw new ApiError(0, problemText(0))
  }
}

function signInAgain() {
  clearSession()
  // The login page signs the person in again through Tusome, without asking anything.
  window.location.assign('/login')
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  // FormData sets its own multipart Content-Type with the boundary.
  if (typeof init.body === 'string' && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  if (auth.token) headers.set('Authorization', `Bearer ${auth.token}`)
  const r = await reach(path, { ...init, headers })
  if (r.status === 401 && auth.token) signInAgain()
  if (!r.ok) throw new ApiError(r.status, await errorMessage(r))
  if (r.status === 204) return undefined as T
  return (await r.json()) as T
}

export async function loadMe(): Promise<User | null> {
  if (!auth.token) return null
  // A dropped connection is not a sign-out: ask again before giving up, and keep the session.
  for (const wait of [800, 2500, 0]) {
    try {
      auth.user = await api<User>('/api/auth/me')
      return auth.user
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0
      if (status === 401 || status === 403) {
        clearSession()
        return null
      }
      if (wait) await new Promise((r) => setTimeout(r, wait))
    }
  }
  return null
}

export type StreamEvent =
  | { type: 'start'; user_message_id: number; title: string; conversation_id: number }
  | { type: 'delta'; text: string }
  | { type: 'done'; message_id: number }
  | { type: 'title'; title: string }
  | { type: 'error'; message: string }
  | { type: 'status'; text: string }
  | { type: 'replace'; text: string }

/** Sends a message and calls onEvent for each server-sent event. */
export function streamMessage(
  conversationId: number,
  content: string,
  onEvent: (e: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  return streamPost(`/api/conversations/${conversationId}/messages`, { content }, onEvent, signal)
}

/** POSTs JSON and reads the server-sent event stream that comes back. */
export async function streamPost(
  path: string,
  body: unknown,
  onEvent: (e: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const r = await reach(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${auth.token}` },
    body: JSON.stringify(body),
    signal,
  })
  if (r.status === 401) signInAgain()
  if (!r.ok || !r.body) throw new ApiError(r.status, await errorMessage(r))
  const reader = r.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let cut: number
    while ((cut = buffer.indexOf('\n\n')) !== -1) {
      const chunk = buffer.slice(0, cut)
      buffer = buffer.slice(cut + 2)
      for (const line of chunk.split('\n')) {
        if (line.startsWith('data:')) onEvent(JSON.parse(line.slice(5)) as StreamEvent)
      }
    }
  }
}
