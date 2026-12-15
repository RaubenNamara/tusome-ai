"""File writers: Word, PDF, Excel and PowerPoint from parsed blocks."""

import io
import re
from datetime import date
from pathlib import Path

from .blocks import Block, col_widths, inline_runs, plain

BRAND = (0x0D, 0x7A, 0x5F)
FOOTER = "Made with Tusome AI. Check AI-written content before use."


# ---------------------------------------------------------------- Word
def to_docx(blocks: list[Block], title: str) -> bytes:
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(11)
    for lvl, size in ((1, 18), (2, 14), (3, 12), (4, 11)):
        h = doc.styles[f"Heading {lvl}"]
        h.font.name = "Calibri"
        h.font.size = Pt(size)
        h.font.color.rgb = RGBColor(*BRAND) if lvl <= 2 else RGBColor(0x18, 0x21, 0x1D)
    sec = doc.sections[0]
    if _wide(blocks):
        from docx.enum.section import WD_ORIENT

        sec.orientation = WD_ORIENT.LANDSCAPE
        sec.page_width, sec.page_height = sec.page_height, sec.page_width
        sec.left_margin = sec.right_margin = Cm(1.5)
    usable = sec.page_width - sec.left_margin - sec.right_margin
    sec.footer.paragraphs[0].text = FOOTER
    sec.footer.paragraphs[0].runs[0].font.size = Pt(8)

    def runs(p, text):
        for t, b, it in inline_runs(text):
            r = p.add_run(t)
            r.bold, r.italic = b, it

    if not blocks or blocks[0].kind != "heading":
        doc.add_heading(title, level=1)
    for b in blocks:
        if b.kind == "heading":
            doc.add_heading(plain(b.text), level=min(b.level, 4))
        elif b.kind == "para":
            runs(doc.add_paragraph(), b.text)
        elif b.kind == "bullets":
            for item in b.items:
                runs(doc.add_paragraph(style="List Bullet"), item)
        elif b.kind == "numbers":
            # Numbers written out: Word's own numbered style keeps counting
            # across separate lists (instructions 1-4, then questions 5...).
            for k, item in enumerate(b.items):
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Cm(0.75)
                p.paragraph_format.first_line_indent = Cm(-0.6)
                p.add_run(f"{b.start + k}.\t")
                runs(p, item)
        elif b.kind == "table":
            t = doc.add_table(rows=len(b.rows), cols=len(b.rows[0]))
            t.style = "Table Grid"
            t.alignment = WD_TABLE_ALIGNMENT.CENTER
            t.autofit = False
            pt = 12700  # Word measures in EMU
            narrow = len(b.rows[0]) > 7
            widths = [int(w) for w in col_widths(b.rows, b.form, usable, (4.6 if narrow else 5.4) * pt, (8 if narrow else 14) * pt)]
            small = len(b.rows[0]) > 7
            for r, row in enumerate(b.rows):
                for c, val in enumerate(row):
                    cell = t.cell(r, c)
                    cell.width = widths[c]
                    cell.text = ""
                    runs(cell.paragraphs[0], val)
                    head = (c % 2 == 0) if b.form else (r == 0)
                    for run in cell.paragraphs[0].runs:
                        run.font.size = Pt(8 if small else 10)
                        if head:
                            run.bold = True
                    if r == 0 and not b.form:
                        shade = OxmlElement("w:shd")
                        shade.set(qn("w:val"), "clear")
                        shade.set(qn("w:fill"), "E6F4EE")
                        cell._tc.get_or_add_tcPr().append(shade)
            doc.add_paragraph()
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- PDF
def _pdf_fonts() -> tuple[str, str]:
    """A TrueType font with wide Unicode cover (₂, →, °); falls back to Helvetica."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    candidates = [
        ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("/usr/share/fonts/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"),
    ]
    for reg, bold in candidates:
        if Path(reg).exists() and Path(bold).exists():
            if "TAI" not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont("TAI", reg))
                pdfmetrics.registerFont(TTFont("TAI-Bold", bold))
                from reportlab.lib.fonts import addMapping

                addMapping("TAI", 0, 0, "TAI")
                addMapping("TAI", 1, 0, "TAI-Bold")
                addMapping("TAI", 0, 1, "TAI")
                addMapping("TAI", 1, 1, "TAI-Bold")
            return "TAI", "TAI-Bold"
    return "Helvetica", "Helvetica-Bold"


_SUB = str.maketrans("₀₁₂₃₄₅₆₇₈₉₊₋", "0123456789+-")
_SUP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")


def _scripts(t: str) -> str:
    """Unicode sub/superscript digits (CO₂, m²) as PDF sub/super markup:
    common fonts lack those glyphs and would print empty boxes."""
    t = re.sub(r"[₀-₉₊₋]+", lambda m: f"<sub>{m.group().translate(_SUB)}</sub>", t)
    t = re.sub(r"[⁰¹²³⁴-⁹⁺⁻]+", lambda m: f"<super>{m.group().translate(_SUP)}</super>", t)
    return t


def _xml(text: str) -> str:
    out = []
    for t, b, it in inline_runs(text):
        t = _scripts(t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
        if b:
            t = f"<b>{t}</b>"
        if it:
            t = f"<i>{t}</i>"
        out.append(t)
    return "".join(out).replace("\n", "<br/>")


def to_pdf(blocks: list[Block], title: str) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    font, bold = _pdf_fonts()
    green = colors.Color(*(c / 255 for c in BRAND))
    body = ParagraphStyle("body", fontName=font, fontSize=10.5, leading=15, spaceAfter=6, alignment=TA_LEFT)
    cell = ParagraphStyle("cell", parent=body, fontSize=9, leading=12, spaceAfter=0)
    head_cell = ParagraphStyle("headcell", parent=cell, fontName=bold)
    heads = {
        1: ParagraphStyle("h1", fontName=bold, fontSize=18, leading=22, textColor=green, spaceAfter=10, spaceBefore=4),
        2: ParagraphStyle("h2", fontName=bold, fontSize=13.5, leading=18, textColor=green, spaceBefore=10, spaceAfter=6),
        3: ParagraphStyle("h3", fontName=bold, fontSize=11.5, leading=15, spaceBefore=8, spaceAfter=4),
        4: ParagraphStyle("h4", fontName=bold, fontSize=10.5, leading=14, spaceBefore=6, spaceAfter=3),
    }
    small_cell = ParagraphStyle("smallcell", parent=cell, fontSize=7.5, leading=9.5)
    small_head = ParagraphStyle("smallhead", parent=small_cell, fontName=bold)
    page = landscape(A4) if _wide(blocks) else A4
    story = []
    if not blocks or blocks[0].kind != "heading":
        story.append(Paragraph(_xml(title), heads[1]))
    width = page[0] - 36 * mm
    for b in blocks:
        if b.kind == "heading":
            story.append(Paragraph(_xml(b.text), heads[min(b.level, 4)]))
        elif b.kind == "para":
            story.append(Paragraph(_xml(b.text), body))
        elif b.kind in ("bullets", "numbers"):
            items = [ListItem(Paragraph(_xml(t), body), leftIndent=12) for t in b.items]
            story.append(
                ListFlowable(items, bulletType="bullet" if b.kind == "bullets" else "1", start=None if b.kind == "bullets" else b.start,
                             bulletFontName=font, bulletFontSize=9 if b.kind == "bullets" else 10.5, leftIndent=16,
                             **({} if b.kind == "bullets" else {"bulletFormat": "%s."}))
            )
        elif b.kind == "table":
            ncol = len(b.rows[0])
            plain_s, head_s = (small_cell, small_head) if ncol > 7 else (cell, head_cell)
            data = [[Paragraph(_xml(v), head_s if ((c % 2 == 0) if b.form else r == 0) else plain_s)
                     for c, v in enumerate(row)] for r, row in enumerate(b.rows)]
            t = Table(data, colWidths=col_widths(b.rows, b.form, width, 4.6 if ncol > 7 else 5.4, 6 if ncol > 7 else 12),
                      repeatRows=0 if b.form else 1)
            shade = colors.Color(0.9, 0.957, 0.933)
            t.setStyle(TableStyle([
                ("GRID", (0, 0), (-1, -1), 0.5, colors.Color(0.8, 0.83, 0.8)),
                *([("BACKGROUND", (c, 0), (c, -1), shade) for c in range(0, ncol, 2)] if b.form
                  else [("BACKGROUND", (0, 0), (-1, 0), shade)]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 3 if ncol > 7 else 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3 if ncol > 7 else 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 3 if ncol > 7 else 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3 if ncol > 7 else 6),
            ]))
            story += [t, Spacer(1, 8)]

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont(font, 7.5)
        canvas.setFillColor(colors.grey)
        canvas.drawString(18 * mm, 10 * mm, FOOTER)
        canvas.drawRightString(page[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=page, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=18 * mm,
                      title=title, author="Tusome AI").build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


# ---------------------------------------------------------------- Excel
def _number(v: str):
    s = v.replace(",", "").strip()
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d*\.\d+", s):
        return float(s)
    if re.fullmatch(r"-?\d+(\.\d+)?%", s):
        return float(s[:-1]) / 100
    return plain(v)


def to_xlsx(blocks: list[Block], title: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    thin = Side(style="thin", color="D3D8D2")
    head_fill = PatternFill("solid", fgColor="E6F4EE")
    tables = [b for b in blocks if b.kind == "table"]
    # Sheet names come from the heading just before each table.
    names, last_heading = [], title
    for b in blocks:
        if b.kind == "heading":
            last_heading = plain(b.text)
        elif b.kind == "table":
            names.append(last_heading)

    def sheet_name(n: str, used: set[str]) -> str:
        base = re.sub(r"[\[\]:*?/\\]", "", n)[:28] or "Sheet"
        name, k = base, 2
        while name in used:
            name, k = f"{base[:25]} {k}", k + 1
        used.add(name)
        return name

    used: set[str] = set()
    if not tables:  # no table: put the text lines in one column
        ws = wb.create_sheet(sheet_name(title, used))
        ws.append([title])
        ws["A1"].font = Font(bold=True, size=13)
        for b in blocks:
            for line in ([b.text] if b.kind in ("para", "heading") else b.items):
                ws.append([plain(line)])
        ws.column_dimensions["A"].width = 100
    for t, n in zip(tables, names):
        ws = wb.create_sheet(sheet_name(n, used))
        for r, row in enumerate(t.rows):
            ws.append([plain(v) if (r == 0 or t.form) else _number(v) for v in row])
        for c in range(1, len(t.rows[0]) + 1):
            # A form table's labels are in every other column; a normal table's in its first row.
            for h in ([ws.cell(row=r, column=c) for r in range(1, ws.max_row + 1)] if t.form and c % 2 == 1
                      else [] if t.form else [ws.cell(row=1, column=c)]):
                h.font = Font(bold=True, color="0D7A5F")
                h.fill = head_fill
            width = max(len(str(ws.cell(row=r, column=c).value or "")) for r in range(1, ws.max_row + 1))
            ws.column_dimensions[get_column_letter(c)].width = min(max(10, width + 2), 60)
            for r in range(1, ws.max_row + 1):
                cell = ws.cell(row=r, column=c)
                cell.border = Border(top=thin, bottom=thin, left=thin, right=thin)
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                if isinstance(cell.value, float) and r > 1 and str(t.rows[r - 1][c - 1]).strip().endswith("%"):
                    cell.number_format = "0%"
        if not t.form:
            ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.properties.title = title
    wb.properties.creator = "Tusome AI"
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- PowerPoint
def to_pptx(blocks: list[Block], title: str) -> bytes:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Inches, Pt

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    green = RGBColor(*BRAND)

    def bullets_slide(heading: str, lines: list[str]):
        s = prs.slides.add_slide(prs.slide_layouts[1])
        s.shapes.title.text = plain(heading)
        s.shapes.title.text_frame.paragraphs[0].font.color.rgb = green
        s.shapes.title.text_frame.paragraphs[0].font.bold = True
        body = s.placeholders[1]
        body.left, body.top, body.width, body.height = Inches(0.8), Inches(1.6), Inches(11.7), Inches(5.4)
        tf = body.text_frame
        tf.clear()
        for k, line in enumerate(lines[:10]):
            p = tf.paragraphs[0] if k == 0 else tf.add_paragraph()
            p.text = plain(line)
            p.font.size = Pt(22 if len(lines) <= 6 else 18)
        return s

    first = next((b for b in blocks if b.kind == "heading"), None)
    cover = prs.slides.add_slide(prs.slide_layouts[0])
    cover.shapes.title.text = plain(first.text) if first else title
    cover.shapes.title.text_frame.paragraphs[0].font.color.rgb = green
    cover.placeholders[1].text = f"Tusome AI · {date.today():%d %B %Y}"

    heading, lines = None, []
    rest = blocks[1:] if first is not None and blocks and blocks[0] is first else blocks

    def flush():
        nonlocal lines
        if heading is not None and lines:
            for k in range(0, len(lines), 8):
                bullets_slide(heading if k == 0 else f"{heading} (continued)", lines[k:k + 8])
        lines = []

    for b in rest:
        if b.kind == "heading":
            flush()
            heading = b.text
        elif b.kind == "para":
            lines += [s.strip() for s in re.split(r"(?<=[.!?])\s+", b.text) if s.strip()][:4]
        elif b.kind in ("bullets", "numbers"):
            lines += b.items
        elif b.kind == "table":
            flush()
            s = prs.slides.add_slide(prs.slide_layouts[5])
            s.shapes.title.text = plain(heading or title)
            s.shapes.title.text_frame.paragraphs[0].font.color.rgb = green
            rows = b.rows[:12]
            shape = s.shapes.add_table(len(rows), len(rows[0]), Inches(0.6), Inches(1.6), Inches(12.1), Inches(0.4) * len(rows))
            for r, row in enumerate(rows):
                for c, v in enumerate(row):
                    cell = shape.table.cell(r, c)
                    cell.text = plain(v)
                    cell.text_frame.paragraphs[0].font.size = Pt(14 if len(rows[0]) <= 4 else 11)
        if heading is None and lines:
            heading = title
    flush()
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


WRITERS = {
    "docx": (to_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "pdf": (to_pdf, "application/pdf"),
    "xlsx": (to_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "pptx": (to_pptx, "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
}


def _wide(blocks: list[Block]) -> bool:
    """Tables with many columns (a scheme of work) print across a landscape page."""
    return any(b.kind == "table" and len(b.rows[0]) > 7 for b in blocks)
