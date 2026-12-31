import { reactive } from 'vue'

/**
 * "Are you sure?" and "type a name" questions, asked inside the page (components/AskDialog.vue).
 * The browser's own confirm() and prompt() are not used: inside Tusome this app is in a frame from
 * another address, where browsers may refuse to show them, and Delete then does nothing at all.
 */
export interface Question {
  title: string
  text?: string
  yes: string
  danger?: boolean
  /** set: the person types an answer, starting from this */
  value?: string
  password?: boolean
  minlength?: number
}

export const asking = reactive<{ q: Question | null }>({ q: null })
let answer: ((v: string | null) => void) | null = null

export function finish(v: string | null) {
  asking.q = null
  answer?.(v)
  answer = null
}

function ask(q: Question): Promise<string | null> {
  finish(null) // a question still open is answered "no"
  asking.q = q
  return new Promise((resolve) => (answer = resolve))
}

/** True when the person agrees. */
export async function sure(title: string, text = '', yes = 'Delete', danger = true): Promise<boolean> {
  return (await ask({ title, text, yes, danger })) !== null
}

/** What the person typed, or null when they cancelled. */
export function askText(title: string, value = '', opts: Partial<Question> = {}): Promise<string | null> {
  return ask({ title, yes: 'Save', ...opts, value })
}
