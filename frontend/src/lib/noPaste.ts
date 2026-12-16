// Students may not paste into the AI: keyboard (Ctrl+V, Shift+Insert), the right-click menu,
// or dragging text in. They type their own questions. Staff are not affected.
import { auth } from './api'

const MESSAGE = 'Pasting is turned off for students. Please type your question.'
let note: HTMLDivElement | null = null
let timer: number | undefined

function isField(t: EventTarget | null): t is HTMLElement {
  if (!(t instanceof HTMLElement)) return false
  if (t instanceof HTMLTextAreaElement) return true
  if (t instanceof HTMLInputElement) return !['file', 'checkbox', 'radio', 'button', 'submit', 'range', 'color'].includes(t.type)
  return t.isContentEditable
}

function blocked(e: Event): boolean {
  return auth.user?.role === 'student' && isField(e.target)
}

function tell() {
  if (!note) {
    note = document.createElement('div')
    note.className = 'no-paste-note'
    note.setAttribute('role', 'status')
    document.body.appendChild(note)
  }
  note.textContent = MESSAGE
  note.classList.add('show')
  window.clearTimeout(timer)
  timer = window.setTimeout(() => note?.classList.remove('show'), 2600)
}

function stop(e: Event) {
  if (!blocked(e)) return
  e.preventDefault()
  e.stopPropagation()
  tell()
}

export function installNoPaste() {
  document.addEventListener('paste', stop, true)
  document.addEventListener('drop', stop, true)
  document.addEventListener('dragover', (e) => { if (blocked(e)) e.preventDefault() }, true)
  document.addEventListener('contextmenu', stop, true)  // no right-click "Paste"
  // Ctrl+V / Shift+Insert are caught by the paste event; block the keys too, for browsers
  // that paste some other way.
  document.addEventListener('keydown', (e) => {
    const k = e.key.toLowerCase()
    if (((e.ctrlKey || e.metaKey) && k === 'v') || (e.shiftKey && k === 'insert')) stop(e)
  }, true)
  // beforeinput covers anything left (paste from a phone's long-press menu, drag-drop).
  document.addEventListener('beforeinput', (e) => {
    const t = (e as InputEvent).inputType
    if ((t === 'insertFromPaste' || t === 'insertFromDrop' || t === 'insertFromPasteAsQuotation') && blocked(e)) stop(e)
  }, true)
}
