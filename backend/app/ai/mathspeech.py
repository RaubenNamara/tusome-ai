"""Maths for the screen and for the voice.

`display(text)` turns LaTeX into plain readable symbols ($\\frac{2}{3}$ ->
2/3, x^2 -> x², \\sqrt{9} -> √9) for the highlighted sentences.
`speakable(text)` turns those symbols into words, the way a teacher reads
them aloud: 2/3 -> "2 out of 3", x² -> "x squared", = -> "equals",
km/h -> "kilometres per hour". The voice engine itself would say "2 slash 3".
"""

import re

_SUP = str.maketrans("0123456789+-n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿ")
_SUB = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")


def _brace(s: str, i: int) -> tuple[str, int]:
    """Contents of the {...} group starting at s[i] == '{', and the index after it."""
    depth, j = 0, i
    while j < len(s):
        if s[j] == "{":
            depth += 1
        elif s[j] == "}":
            depth -= 1
            if depth == 0:
                return s[i + 1 : j], j + 1
        j += 1
    return s[i + 1 :], len(s)


def _frac(s: str) -> str:
    out, i = [], 0
    while i < len(s):
        if s.startswith("\\frac", i) or s.startswith("\\dfrac", i) or s.startswith("\\tfrac", i):
            k = s.index("frac", i) + 4
            if k < len(s) and s[k] == "{":
                a, k = _brace(s, k)
                if k < len(s) and s[k] == "{":
                    b, k = _brace(s, k)
                    a, b = _frac(a), _frac(b)
                    wrap = lambda x: x if re.fullmatch(r"[\w.√²³]+", x) else f"({x})"  # noqa: E731
                    out.append(f"{wrap(a)}/{wrap(b)}")
                    i = k
                    continue
        out.append(s[i])
        i += 1
    return "".join(out)


def display(text: str) -> str:
    """LaTeX and $ delimiters -> plain readable maths."""
    t = re.sub(r"\$\$|\\\[|\\\]|\\\(|\\\)", " ", text)
    t = re.sub(r"(?<![\w\\])\$(?!\d+(?:[.,]\d+)?\b(?![^$]*[=^\\]))|\$(?=\s|[.,;:!?)]|$)", "", t)
    t = _frac(t)
    t = re.sub(r"\\sqrt\s*\{([^{}]*)\}", lambda m: "√" + (m.group(1) if re.fullmatch(r"[\w.]+", m.group(1)) else f"({m.group(1)})"), t)
    t = re.sub(r"\\(?:text|mathrm|mathbf|textbf|operatorname)\{([^{}]*)\}", r"\1", t)
    t = re.sub(r"\^\{([0-9+\-n]+)\}|\^([0-9n])", lambda m: (m.group(1) or m.group(2)).translate(_SUP), t)
    t = re.sub(r"_\{(\d+)\}|_(\d)", lambda m: (m.group(1) or m.group(2)).translate(_SUB), t)
    for a, b in (("\\times", "×"), ("\\cdot", "·"), ("\\div", "÷"), ("\\pm", "±"), ("\\leq", "≤"), ("\\le", "≤"),
                 ("\\geq", "≥"), ("\\ge", "≥"), ("\\neq", "≠"), ("\\approx", "≈"), ("\\pi", "π"), ("\\theta", "θ"),
                 ("\\degree", "°"), ("^\\circ", "°"), ("\\circ", "°"), ("\\%", "%"), ("\\left", ""), ("\\right", ""),
                 ("\\,", " "), ("\\;", " "), ("\\quad", " "), ("\\Rightarrow", "⇒"), ("\\rightarrow", "→"), ("\\to", "→")):
        t = t.replace(a, b)
    t = re.sub(r"\\([a-zA-Z]+)", r"\1", t)  # any other command: keep its name
    t = t.replace("{", "").replace("}", "")
    return re.sub(r"[ \t]+", " ", t)


_UNITS = [
    (r"km/h|kmh-1|km h⁻¹", "kilometres per hour"),
    (r"m/s²|ms⁻²|m s⁻²", "metres per second squared"),
    (r"m/s|ms⁻¹|m s⁻¹", "metres per second"),
    (r"g/cm³", "grams per cubic centimetre"),
    (r"kg/m³", "kilograms per cubic metre"),
    (r"cm³", "cubic centimetres"), (r"m³", "cubic metres"), (r"dm³", "cubic decimetres"),
    (r"cm²", "square centimetres"), (r"m²", "square metres"), (r"km²", "square kilometres"),
    (r"°C", "degrees Celsius"), (r"°F", "degrees Fahrenheit"), (r"°", "degrees"),
]
_POWERS = {"²": "squared", "³": "cubed"}
_SUP_DIGITS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿ", "0123456789+-n")
_SUB_DIGITS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")


def speakable(text: str) -> str:
    """Plain maths -> the words a teacher would say."""
    t = display(text)
    # Units first (after a number), so "/" in km/h is not read as a fraction.
    for pat, words in _UNITS:
        t = re.sub(rf"(?<=[\d\s)])\s*(?:{pat})(?![\w])", f" {words}", t)
    t = t.replace("%", " percent")
    # Chemical formulas: H₂O -> H 2 O (said "H two O").
    t = re.sub(r"([A-Za-z\)])([₀-₉]+)", lambda m: f"{m.group(1)} {m.group(2).translate(_SUB_DIGITS)} ", t)
    # Powers.
    t = re.sub(r"([\w)])([²³])(?![⁰-⁹])", lambda m: f"{m.group(1)} {_POWERS[m.group(2)]}", t)
    t = re.sub(r"([\w)])([⁰¹⁴-⁹⁺⁻ⁿ][⁰-⁹ⁿ]*)", lambda m: f"{m.group(1)} to the power of {m.group(2).translate(_SUP_DIGITS).replace('-', 'minus ')}", t)
    t = re.sub(r"([\w)])\^\(?(-?\w+)\)?", lambda m: f"{m.group(1)} to the power of {m.group(2).replace('-', 'minus ')}", t)
    # Roots.
    t = re.sub(r"√\(([^()]*)\)", r"the square root of \1", t)
    t = re.sub(r"√\s*(\w+)", r"the square root of \1", t)
    # Fractions: numbers -> "2 out of 3"; maths terms -> "a over b". Plain
    # words such as "and/or" are left alone.
    t = re.sub(r"(?<![\w./])(\d+)\s*/\s*(\d+)(?![\w/]|\.\d)", r"\1 out of \2", t)  # a full stop after is fine
    term = r"(\([^()]+\)|[A-Za-z]?\d+(?:\.\d+)?[A-Za-z]?|\b[A-Za-z]\b)"
    t = re.sub(rf"{term}\s*/\s*{term}", r"\1 over \2", t)
    # Operators.
    for a, b in (("±", " plus or minus "), ("≤", " is less than or equal to "), ("≥", " is greater than or equal to "),
                 ("≠", " is not equal to "), ("≈", " is approximately "), ("×", " times "), ("÷", " divided by "),
                 ("·", " times "), ("⇒", ", so "), ("→", " gives "), ("π", " pi "), ("θ", " theta ")):
        t = t.replace(a, b)
    t = re.sub(r"([\w)])\s*\*\s*(?=[\w(])", r"\1 times ", t)
    t = re.sub(r"\s*=\s*", " equals ", t)
    t = re.sub(r"\s*\+\s*", " plus ", t)
    # Minus between terms (with spaces); a lone "-5" is "negative 5". "3-4 weeks"
    # (a range) and hyphenated words are left alone.
    t = re.sub(r"([\w)])\s+[-−]\s+(?=[\w(])", r"\1 minus ", t)
    t = re.sub(r"(^|[\s(])[-−](?=\d)", r"\1negative ", t)
    t = re.sub(r"([\w)])\s*<\s*(?=[\w(-])", r"\1 is less than ", t)
    t = re.sub(r"([\w)])\s*>\s*(?=[\w(-])", r"\1 is greater than ", t)
    # "2x" -> "2 x" so the voice says "two x", not "two-ex" as one word.
    t = re.sub(r"\b(\d+)([a-z])\b", r"\1 \2", t)
    return re.sub(r"\s{2,}", " ", t).strip()
