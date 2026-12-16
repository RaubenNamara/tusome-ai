"""Turns the model's Markdown into simple blocks that every file writer
(Word, PDF, Excel, PowerPoint) understands. Small models write Markdown
reliably, so the model never has to produce a file format itself."""

import re
from dataclasses import dataclass, field


@dataclass
class Block:
    kind: str  # heading | para | bullets | numbers | table
    text: str = ""
    level: int = 0
    start: int = 1  # first number of a numbered list, as written
    items: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)  # first row = header
    form: bool = False  # a table of "Label: | value" pairs, with no header row (lesson plan details)


_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def _cells(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [c.strip() for c in line.split("|")]


def parse(md: str) -> list[Block]:
    blocks: list[Block] = []
    para: list[str] = []
    lines = md.replace("\r\n", "\n").split("\n")

    def flush():
        if para:
            blocks.append(Block("para", text=" ".join(para).strip()))
            para.clear()

    i = 0
    while i < len(lines):
        raw = lines[i]
        line = raw.strip()
        if line.startswith("```"):  # code fences: keep their text as a paragraph
            flush()
            i += 1
            code = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            if code:
                blocks.append(Block("para", text="\n".join(code)))
            i += 1
            continue
        if not line:
            flush()
            i += 1
            continue
        h = re.match(r"^(#{1,6})\s+(.*)$", line)
        if h:
            flush()
            blocks.append(Block("heading", text=h.group(2).strip().strip("#").strip(), level=min(len(h.group(1)), 4)))
            i += 1
            continue
        # A whole line in bold on its own works as a sub-heading.
        b = re.match(r"^\*\*([^*]{2,80})\*\*:?$", line)
        if b:
            flush()
            blocks.append(Block("heading", text=b.group(1).strip(), level=3))
            i += 1
            continue
        if "|" in line and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1]):
            flush()
            rows = [_cells(line)]
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(_cells(lines[i]))
                i += 1
            width = max(len(r) for r in rows)
            rows = [r + [""] * (width - len(r)) for r in rows]
            blocks.append(Block("table", rows=rows, form=is_form(rows)))
            continue
        bullet = re.match(r"^[-*•]\s+(.*)$", line)
        number = re.match(r"^(\d+)[.)]\s+(.*)$", line)
        if bullet or number:
            flush()
            kind = "bullets" if bullet else "numbers"
            items: list[str] = []
            start = int(number.group(1)) if number else 1
            while i < len(lines):
                raw_line = lines[i]
                cur = raw_line.strip()
                indented = raw_line.startswith((" ", "\t"))
                sub = re.match(r"^(?:[-*•]|\d+[.)]|[A-Da-d][.)])\s+(.*)$", cur)
                top = re.match(r"^[-*•]\s+(.*)$", cur) if kind == "bullets" else re.match(r"^\d+[.)]\s+(.*)$", cur)
                if top and not indented:
                    items.append(top.group(1).strip())
                elif cur and items and indented and sub:
                    # A sub-point (such as answer options) goes on its own line under its item.
                    items[-1] += "\n" + (cur if re.match(r"^[A-Da-d][.)]", cur) else sub.group(1).strip())
                elif cur and items and indented:
                    items[-1] += " " + cur  # wrapped continuation of the item
                elif not cur and i + 1 < len(lines) and lines[i + 1].startswith((" ", "\t")) and items:
                    pass  # blank line inside an item's sub-points
                else:
                    break
                i += 1
            blocks.append(Block(kind, items=items, start=start))
            continue
        para.append(line)
        i += 1
    flush()
    return blocks


def span_from(row: list[str]) -> int | None:
    """In a form table, a row like | Topic: | value | | | runs its value across the rest of
    the row: the column its value starts in, or None."""
    if len(row) > 2 and row[0].strip().endswith(":") and row[1].strip() and not any(c.strip() for c in row[2:]):
        return 1
    return None


def is_form(rows: list[list[str]]) -> bool:
    """Every row is Label: | value (| Label: | value ...)."""
    width = len(rows[0]) if rows else 0
    return width >= 2 and width % 2 == 0 and all(
        row[c].strip().endswith(":") for row in rows if span_from(row) is None for c in range(0, width, 2)
    ) and any(span_from(row) is None for row in rows)


def col_weights(rows: list[list[str]], form: bool = False) -> list[float]:
    """Relative column widths from the length of what is in them."""
    n = len(rows[0])
    if form:
        return [0.6 if c % 2 == 0 else 1.0 for c in range(n)]
    out = []
    for c in range(n):
        lengths = sorted(len(plain(r[c])) for r in rows)
        typical = lengths[len(lengths) // 2] if lengths else 0
        longest_word = max((len(w) for r in rows for w in plain(r[c]).split()), default=4)
        empty = len(rows) > 1 and not any(plain(r[c]).strip() for r in rows[1:])
        # Square root: a column with twice the text gets more room, not twice the room.
        out.append(None if empty else max(typical, longest_word * 1.2, 5) ** 0.5)
    filled = [w for w in out if w is not None] or [10]
    # An empty column (Remarks) is for writing in by hand: give it a fair share of the width.
    return [w if w is not None else 0.8 * sum(filled) / len(filled) for w in out]


def col_widths(rows: list[list[str]], form: bool, total: float, char_w: float, pad: float) -> list[float]:
    """Column widths adding up to `total`: shared by how much text each column holds, but never
    narrower than its longest word (a 'Time' column must still fit '20 min')."""
    n = len(rows[0])
    floor = [min(max(len(w) * (1.15 if k == 0 else 1) for k, r in enumerate(rows) for w in (plain(r[c]).split() or [""]))
                 * char_w + pad, total / n)  # header words are bold: a little wider
             for c in range(n)]
    weights = col_weights(rows, form)
    widths = [total * w / sum(weights) for w in weights]
    for _ in range(n):  # raise narrow columns to their floor, taking the space from the others
        short = [c for c in range(n) if widths[c] < floor[c] - 0.01]
        if not short:
            break
        fixed = {c for c in range(n) if widths[c] <= floor[c] + 0.01} | set(short)
        for c in short:
            widths[c] = floor[c]
        rest = [c for c in range(n) if c not in fixed]
        left = total - sum(widths[c] for c in fixed)
        if not rest or left <= 0:
            break
        share = sum(weights[c] for c in rest)
        for c in rest:
            widths[c] = left * weights[c] / share
    return widths


def title_of(blocks: list[Block], fallback: str) -> str:
    for b in blocks:
        if b.kind == "heading":
            return b.text[:150]
    return fallback[:150]


def inline_runs(text: str) -> list[tuple[str, bool, bool]]:
    """Split **bold** and *italic* into (text, bold, italic) runs."""
    out: list[tuple[str, bool, bool]] = []
    for part in re.split(r"(\*\*[^*]+\*\*|\*[^*\s][^*]*\*)", text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            out.append((part[2:-2], True, False))
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            out.append((part[1:-1], False, True))
        else:
            out.append((part.replace("`", ""), False, False))
    return out


def plain(text: str) -> str:
    return "".join(t for t, _, _ in inline_runs(text)).replace("<br>", "\n")
