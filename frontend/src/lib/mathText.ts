/**
 * LaTeX -> plain readable maths for spoken-text views ($\frac{2}{3}$ -> 2/3,
 * x^2 -> x², \sqrt{9} -> √9). Same rules as the server's mathspeech.display;
 * the server turns these into words ("2 out of 3") for the voice.
 */
const SUP: Record<string, string> = { '0': '⁰', '1': '¹', '2': '²', '3': '³', '4': '⁴', '5': '⁵', '6': '⁶', '7': '⁷', '8': '⁸', '9': '⁹', '+': '⁺', '-': '⁻', n: 'ⁿ' }
const SUB: Record<string, string> = { '0': '₀', '1': '₁', '2': '₂', '3': '₃', '4': '₄', '5': '₅', '6': '₆', '7': '₇', '8': '₈', '9': '₉' }

function brace(s: string, i: number): [string, number] {
  let depth = 0
  for (let j = i; j < s.length; j++) {
    if (s[j] === '{') depth++
    else if (s[j] === '}' && --depth === 0) return [s.slice(i + 1, j), j + 1]
  }
  return [s.slice(i + 1), s.length]
}

function frac(s: string): string {
  let out = ''
  for (let i = 0; i < s.length; ) {
    const m = /^\\[dt]?frac/.exec(s.slice(i))
    if (m && s[i + m[0].length] === '{') {
      let [a, k] = brace(s, i + m[0].length)
      if (s[k] === '{') {
        let b: string
        ;[b, k] = brace(s, k)
        a = frac(a)
        b = frac(b)
        const wrap = (x: string) => (/^[\w.√²³]+$/.test(x) ? x : `(${x})`)
        out += `${wrap(a)}/${wrap(b)}`
        i = k
        continue
      }
    }
    out += s[i++]
  }
  return out
}

export function mathDisplay(text: string): string {
  let t = text.replace(/\$\$|\\\[|\\\]|\\\(|\\\)/g, ' ')
  // $...$ only where it looks like maths; "$5" prices stay.
  t = t.replace(/\$([^\s$](?:[^$\n]*?[^\s$])?)\$/g, (m, x: string) =>
    /[\\^_=]|[a-zA-Z][0-9]|[0-9][a-zA-Z]|^[a-zA-Z]$|^\(?-?\d[\d\s,.\-]*\)?$/.test(x) && !/^\d+(\.\d+)?$/.test(x) ? x : m,
  )
  t = frac(t)
  t = t.replace(/\\sqrt\s*\{([^{}]*)\}/g, (_, x: string) => '√' + (/^[\w.]+$/.test(x) ? x : `(${x})`))
  t = t.replace(/\\(?:text|mathrm|mathbf|textbf|operatorname)\{([^{}]*)\}/g, '$1')
  t = t.replace(/\^\{([0-9+\-n]+)\}|\^([0-9n])/g, (_, a?: string, b?: string) => [...(a ?? b ?? '')].map((c) => SUP[c] ?? c).join(''))
  t = t.replace(/_\{(\d+)\}|_(\d)/g, (_, a?: string, b?: string) => [...(a ?? b ?? '')].map((c) => SUB[c] ?? c).join(''))
  const pairs: [string, string][] = [
    ['\\times', '×'], ['\\cdot', '·'], ['\\div', '÷'], ['\\pm', '±'], ['\\leq', '≤'], ['\\le', '≤'], ['\\geq', '≥'],
    ['\\ge', '≥'], ['\\neq', '≠'], ['\\approx', '≈'], ['\\pi', 'π'], ['\\theta', 'θ'], ['^\\circ', '°'], ['\\circ', '°'],
    ['\\%', '%'], ['\\left', ''], ['\\right', ''], ['\\,', ' '], ['\\;', ' '], ['\\quad', ' '], ['\\Rightarrow', '⇒'],
    ['\\rightarrow', '→'], ['\\to', '→'],
  ]
  for (const [a, b] of pairs) t = t.split(a).join(b)
  t = t.replace(/\\([a-zA-Z]+)/g, '$1').replace(/[{}]/g, '')
  return t.replace(/[ \t]+/g, ' ')
}
