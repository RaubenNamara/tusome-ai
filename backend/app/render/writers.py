"""File writers: Word, PDF, Excel and PowerPoint from parsed blocks."""

import io
import re
from datetime import date
from pathlib import Path

from .blocks import span_from, Block, col_widths, inline_runs, plain

# The school's colours (St. Mark's College Namagoma): navy blue, with cream for labels and every other row.
BRAND = (0x0F, 0x25, 0x63)          # navy blue
CREAM = (0xF7, 0xF0, 0xDC)          # label cells
CREAM_ROW = (0xFC, 0xF9, 0xF0)      # every other row
LINE = (0xC5, 0xCC, 0xE0)           # table lines
HEX = lambda c: "%02X%02X%02X" % c  # noqa: E731
FOOTER = "Made with Tusome AI. Check AI-written content before use."


def _classic(blocks: list[Block]) -> bool:
    """A lesson plan is written the way the school prints it (Times, black, plain ruled tables,
    centred title, the phases on their own page), like its own S.2N physics plan."""
    if not blocks or blocks[0].kind != "heading":
        return False
    head = plain(blocks[0].text).upper()
    return "LESSON PLAN" in head or "SCHEME OF WORK" in head


def _new_topic(b: Block) -> bool:
    """In a scheme of work each topic starts on its own page, at its 'NAME OF TEACHER' line."""
    return b.kind == "para" and plain(b.text).upper().startswith("NAME OF TEACHER")


def _scheme_table(b: Block) -> bool:
    """A scheme of work table, in the school's columns or a teacher's own."""
    if b.kind != "table" or b.form:
        return False
    heads = [plain(h).upper() for h in b.rows[0]]
    return heads[0] == "WEEK" or any("LEARNING OUTCOME" in h for h in heads)


def _anchor(rows: list[list[str]]) -> int:
    """The learning outcome column: every row has one, so it marks where a cell above may run down."""
    for i, h in enumerate(rows[0]):
        u = plain(h).upper()
        if "OUTCOME" in u and "FOCUS" not in u and "EVIDENCE" not in u:
            return i
    return min(2, len(rows[0]) - 1)


def _runs_down(rows: list[list[str]]) -> list[tuple[int, int, int]]:
    """(column, first row, last row) for each cell that runs down the empty cells under it: a topic's
    week, periods, methods and resources, and the columns left blank for the teacher."""
    out, a = [], _anchor(rows)
    if any(plain(h).upper() == "TOPIC" for h in rows[0]):
        return out  # a row per topic: every cell stands on its own
    for c in range(len(rows[0])):
        if c == a:
            continue
        r = 1
        while r < len(rows):
            end = r
            while end + 1 < len(rows) and not plain(rows[end + 1][c]).strip() and plain(rows[end + 1][a]).strip():
                end += 1
            if end > r:
                out.append((c, r, end))
            r = end + 1
    return out


# How wide each column is, by its heading; a teacher's own column gets a middling width.
_SHARE_BY_NAME = [("WEEK", 0.075), ("PERIOD", 0.05), ("FOCUS", 0.2), ("EVIDENCE", 0.14), ("OUTCOME", 0.2),
                  ("COMPETENC", 0.15), ("TOPIC", 0.08), ("METHOD", 0.17), ("RESOURCE", 0.13), ("REFERENCE", 0.08),
                  ("REMARK", 0.05)]
SCHEME_HEAD = "B8CCE4"  # the light blue of the school's scheme header row
RED = (0xC0, 0x00, 0x00)  # the subject, term and year values in the school's scheme


def _red_line(b: Block) -> bool:
    return b.kind == "para" and b.text.startswith("**Subject:**")


def scheme_shares(rows: list[list[str]]) -> list[float]:
    shares = []
    for h in rows[0]:
        u = plain(h).upper()
        shares.append(next((f for word, f in _SHARE_BY_NAME if word in u), 0.12))
    total = sum(shares) or 1
    return [f / total for f in shares]


def _reds(xml: str, on: bool) -> str:
    """The values (the text outside <b>...</b>) in bold red, as on the school's scheme."""
    if not on:
        return xml
    parts = re.split(r"(<b>.*?</b>)", xml)
    return "".join(x if x.startswith("<b>") or not x.strip() else
                   f'<font color="#C00000"><b>{x}</b></font>' for x in parts)


def _narrow_head(h: str) -> bool:
    """Headings of thin columns get smaller letters so a word like REFERENCE fits."""
    return any(w in plain(h).upper() for w in ("WEEK", "PERIOD", "REFERENCE", "REMARK"))


def _chat_note(b: Block) -> bool:
    """The chat's 'Check the details ... Save as below' line is not part of the printed plan."""
    return b.kind == "para" and plain(b.text).strip("* ").startswith("Check the details")


# ---------------------------------------------------------------- Word
def to_docx(blocks: list[Block], title: str) -> bytes:
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    doc = Document()
    classic = _classic(blocks)
    st = doc.styles["Normal"]
    st.font.name = "Times New Roman" if classic else "Calibri"
    st.font.size = Pt(12 if classic else 11)
    if classic:
        st.element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
        st.paragraph_format.space_after = Pt(6)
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
    if not classic:
        sec.footer.paragraphs[0].text = FOOTER
        sec.footer.paragraphs[0].runs[0].font.size = Pt(8)

    def runs(p, text, red=False):
        for t, b, it in inline_runs(text):
            for k, line in enumerate(t.split("<br>")):
                if k:
                    p.add_run().add_break()
                r = p.add_run(line)
                r.bold, r.italic = b, it
                if red and not b and line.strip():
                    r.bold = True
                    r.font.color.rgb = RGBColor(*RED)

    if not blocks or blocks[0].kind != "heading":
        doc.add_heading(title, level=1)
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    first = first_topic = True
    for b in blocks:
        if classic and _chat_note(b):
            continue
        if classic and b.kind == "heading":
            p = doc.add_paragraph()
            if b.level <= 2:  # the title, and "Learning Phases and Activities" at the top of page 2
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                if not first:
                    p.paragraph_format.page_break_before = True
            r = p.add_run(plain(b.text))
            r.bold = True
            r.font.size = Pt(13 if b.level <= 2 else 12)
        elif b.kind == "heading":
            doc.add_heading(plain(b.text), level=min(b.level, 4))
        elif b.kind == "para":
            p = doc.add_paragraph()
            if classic and _new_topic(b) and not first_topic:
                p.paragraph_format.page_break_before = True
            if classic and _new_topic(b):
                first_topic = False
            if classic and " · " in b.text and _wide(blocks):  # the class and term at the right edge
                from docx.enum.text import WD_TAB_ALIGNMENT

                p.paragraph_format.tab_stops.add_tab_stop(usable, WD_TAB_ALIGNMENT.RIGHT)
                left, right = b.text.rsplit(" · ", 1)
                runs(p, left, _red_line(b))
                p.add_run("\t")
                runs(p, right, _red_line(b))
            else:
                runs(p, b.text)
        first = False
        if b.kind in ("heading", "para"):
            continue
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
            scheme = classic and _scheme_table(b)
            if scheme:
                widths = [int(usable * f) for f in scheme_shares(b.rows)]
                for c, col in enumerate(t.columns):  # Word and LibreOffice read the table's own column grid
                    col.width = widths[c]
            small = len(b.rows[0]) > 7
            for r, row in enumerate(b.rows):
                span = span_from(row) if b.form else None
                if span is not None:  # Topic: its value runs across the rest of the row
                    t.cell(r, span).merge(t.cell(r, len(row) - 1))
                    row = row[:span + 1]
                for c, val in enumerate(row):
                    cell = t.cell(r, c)
                    cell.width = widths[c]
                    cell.text = ""
                    runs(cell.paragraphs[0], val)
                    head = (c % 2 == 0) if b.form else (r == 0)
                    top = r == 0 and not b.form  # the header row: navy with white text
                    if scheme:  # the school's scheme: Times 9 point, a bold centred header row
                        for run in cell.paragraphs[0].runs:
                            run.font.size = Pt(9 if r else 6.5 if _narrow_head(b.rows[0][c]) else 8)
                            run.bold = r == 0
                        if r == 0:
                            cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
                            shade = OxmlElement("w:shd")
                            shade.set(qn("w:val"), "clear")
                            shade.set(qn("w:fill"), SCHEME_HEAD)
                            cell._tc.get_or_add_tcPr().append(shade)
                        continue
                    if classic:  # black on white; labels, the first row's values and the time column in bold
                        for run in cell.paragraphs[0].runs:
                            run.font.size = Pt(12)
                            if head or (b.form and r == 0) or (not b.form and c == 0):
                                run.bold = True
                        continue
                    for run in cell.paragraphs[0].runs:
                        run.font.size = Pt(8 if small else 10)
                        if head:
                            run.bold = True
                            run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF) if top else RGBColor(*BRAND)
                    fill = HEX(BRAND) if top else HEX(CREAM) if head else HEX(CREAM_ROW) if (not b.form and r % 2 == 0) else None
                    if fill:
                        shade = OxmlElement("w:shd")
                        shade.set(qn("w:val"), "clear")
                        shade.set(qn("w:fill"), fill)
                        cell._tc.get_or_add_tcPr().append(shade)
            if scheme:
                for c, top_r, end_r in _runs_down(b.rows):
                    merged = t.cell(top_r, c).merge(t.cell(end_r, c))
                    for extra in merged.paragraphs[1:]:  # merging adds the empty cells' paragraphs
                        if not extra.text.strip():
                            extra._element.getparent().remove(extra._element)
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
        t = _scripts(t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")).replace("&lt;br&gt;", "<br/>")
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
    from reportlab.lib.enums import TA_CENTER
    from reportlab.platypus import ListFlowable, ListItem, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    if _classic(blocks):
        return _classic_pdf(blocks, title)
    font, bold = _pdf_fonts()
    green = colors.Color(*(c / 255 for c in BRAND))
    body = ParagraphStyle("body", fontName=font, fontSize=10.5, leading=15, spaceAfter=6, alignment=TA_LEFT)
    cell = ParagraphStyle("cell", parent=body, fontSize=9, leading=12, spaceAfter=0)
    head_cell = ParagraphStyle("headcell", parent=cell, fontName=bold, textColor=green)
    top_cell = ParagraphStyle("topcell", parent=head_cell, textColor=colors.white)
    heads = {
        1: ParagraphStyle("h1", fontName=bold, fontSize=18, leading=22, textColor=green, spaceAfter=10, spaceBefore=4),
        2: ParagraphStyle("h2", fontName=bold, fontSize=13.5, leading=18, textColor=green, spaceBefore=10, spaceAfter=6),
        3: ParagraphStyle("h3", fontName=bold, fontSize=11.5, leading=15, spaceBefore=8, spaceAfter=4),
        4: ParagraphStyle("h4", fontName=bold, fontSize=10.5, leading=14, spaceBefore=6, spaceAfter=3),
    }
    small_cell = ParagraphStyle("smallcell", parent=cell, fontSize=7.5, leading=9.5)
    small_head = ParagraphStyle("smallhead", parent=small_cell, fontName=bold, textColor=green)
    small_top = ParagraphStyle("smalltop", parent=small_head, textColor=colors.white)
    rgb = lambda c: colors.Color(*(v / 255 for v in c))  # noqa: E731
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
            plain_s, head_s, top_s = (small_cell, small_head, small_top) if ncol > 7 else (cell, head_cell, top_cell)
            data = [[Paragraph(_xml(v), (head_s if b.form and c % 2 == 0 else plain_s) if b.form
                               else top_s if r == 0 else plain_s)
                     for c, v in enumerate(row)] for r, row in enumerate(b.rows)]
            t = Table(data, colWidths=col_widths(b.rows, b.form, width, 4.6 if ncol > 7 else 5.4, 6 if ncol > 7 else 12),
                      repeatRows=0 if b.form else 1)
            t.setStyle(TableStyle([
                ("GRID", (0, 0), (-1, -1), 0.5, rgb(LINE)),
                ("BOX", (0, 0), (-1, -1), 0.9, green),
                *([("BACKGROUND", (c, 0), (c, -1), rgb(CREAM)) for c in range(0, ncol, 2)] if b.form
                  else [("BACKGROUND", (0, 0), (-1, 0), green),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, rgb(CREAM_ROW)])]),
                *[cmd for r, row in enumerate(b.rows) if b.form and span_from(row) is not None
                  for cmd in (("SPAN", (span_from(row), r), (-1, r)), ("BACKGROUND", (span_from(row), r), (-1, r), colors.white))],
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
        canvas.setStrokeColor(green)
        canvas.setLineWidth(0.6)
        canvas.line(18 * mm, 14 * mm, page[0] - 18 * mm, 14 * mm)
        canvas.setFillColor(green)
        canvas.drawString(18 * mm, 10 * mm, FOOTER)
        canvas.drawRightString(page[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=page, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=18 * mm,
                      title=title, author="Tusome AI").build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def _classic_pdf(blocks: list[Block], title: str) -> bytes:
    """A lesson plan as the school prints it: Times, black, ruled tables with bold labels, a
    centred title, and the learning phases starting page 2."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import ListFlowable, ListItem, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from reportlab.lib.pagesizes import landscape

    font, bold = "Times-Roman", "Times-Bold"
    wide = _wide(blocks)
    page = landscape(A4) if wide else A4
    body = ParagraphStyle("body", fontName=font, fontSize=11.5 if wide else 12, leading=14.5, spaceAfter=6 if wide else 8)
    th = ParagraphStyle("th", fontName=bold, fontSize=8, leading=9.5, alignment=TA_CENTER)
    th_narrow = ParagraphStyle("thn", parent=th, fontSize=7)
    td = ParagraphStyle("td", fontName=font, fontSize=9, leading=11)
    label = ParagraphStyle("label", parent=body, fontName=bold, spaceBefore=4, spaceAfter=6)
    title_s = ParagraphStyle("title", parent=body, fontName=bold, fontSize=13, leading=16, alignment=TA_CENTER, spaceAfter=12)
    cell = ParagraphStyle("cell", parent=body, fontSize=11.5, leading=13.5, spaceAfter=0)
    bcell = ParagraphStyle("bcell", parent=cell, fontName=bold)
    width = page[0] - (30 if wide else 50) * mm - 12  # the page frame keeps 6 points each side
    story, first, first_topic = [], True, True
    for b in blocks:
        if _chat_note(b):
            continue
        if _new_topic(b):
            if not first_topic:
                story.append(PageBreak())
            first_topic = False
        if _scheme_table(b):
            data = [[Paragraph(_xml(v), (th_narrow if _narrow_head(b.rows[0][c]) else th) if r == 0 else td) for c, v in enumerate(row)]
                    for r, row in enumerate(b.rows)]
            t = Table(data, colWidths=[width * f for f in scheme_shares(b.rows)], repeatRows=1)
            t.setStyle(TableStyle([
                ("GRID", (0, 0), (-1, -1), 0.6, colors.black), ("BOX", (0, 0), (-1, -1), 1, colors.black),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#" + SCHEME_HEAD)),
                *[("SPAN", (c, a), (c, z)) for c, a, z in _runs_down(b.rows)],
                ("VALIGN", (0, 0), (-1, 0), "MIDDLE"), ("VALIGN", (0, 1), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ]))
            story += [t, Spacer(1, 10)]
            first = False
            continue
        if b.kind == "heading":
            if b.level <= 2 and not first:
                story.append(PageBreak())
            story.append(Paragraph(_xml(b.text), title_s if b.level <= 2 else label))
        elif b.kind == "para" and " · " in b.text and wide:
            left, right = b.text.rsplit(" · ", 1)
            red = _red_line(b)
            line = Table([[Paragraph(_reds(_xml(left), red), body),
                           Paragraph(_reds(_xml(right), red), ParagraphStyle("r", parent=body, alignment=2))]],
                         colWidths=[width * 0.6, width * 0.4])
            line.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                      ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
            story += [line, Spacer(1, 5)]
        elif b.kind == "para":
            story.append(Paragraph(_xml(b.text), body))
        elif b.kind in ("bullets", "numbers"):
            items = [ListItem(Paragraph(_xml(t), ParagraphStyle("li", parent=body, spaceAfter=2))) for t in b.items]
            story += [ListFlowable(items, bulletType="bullet" if b.kind == "bullets" else "1", bulletFontName=font,
                                   bulletFontSize=10, leftIndent=40, bulletDedent=16,
                                   **({} if b.kind == "bullets" else {"start": b.start})),
                      Spacer(1, 6)]
        elif b.kind == "table":
            data = [[Paragraph(_xml(v), bcell if ((c % 2 == 0 or r == 0) if b.form else (r == 0 or c == 0)) else cell)
                     for c, v in enumerate(row)] for r, row in enumerate(b.rows)]
            widths = _form_widths(b.rows, width, bold) if b.form else _phase_widths(b.rows, width)
            t = Table(data, colWidths=widths, repeatRows=0 if b.form else 1)
            t.setStyle(TableStyle([
                ("GRID", (0, 0), (-1, -1), 0.6, colors.black),
                ("BOX", (0, 0), (-1, -1), 1.4, colors.black),
                *[("SPAN", (span_from(row), r), (-1, r)) for r, row in enumerate(b.rows) if b.form and span_from(row) is not None],
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE" if b.form else "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]))
            story += [t, Spacer(1, 12)]
        first = False
    buf = io.BytesIO()
    side = (15 if wide else 25) * mm
    SimpleDocTemplate(buf, pagesize=page, leftMargin=side, rightMargin=side, topMargin=(14 if wide else 20) * mm,
                      bottomMargin=(14 if wide else 20) * mm, title=title, author="Tusome AI").build(story)
    return buf.getvalue()


def _form_widths(rows: list[list[str]], width: float, bold: str) -> list[float]:
    """Label columns just wide enough for their longest label ('Number of pupils:'); the values share the rest."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    n = len(rows[0])
    labels = {c: max(stringWidth(plain(r[c]), bold, 11.5) for r in rows if span_from(r) is None or c == 0) + 10
              for c in range(0, n, 2)}
    rest = (width - sum(labels.values())) / (n // 2)
    return [labels[c] if c in labels else rest for c in range(n)]


def _phase_widths(rows: list[list[str]], width: float) -> list[float]:
    """Time | Teacher activity | Learners' activity, as in the school's plan: a narrow time column."""
    if len(rows[0]) == 3:
        return [width * 0.08, width * 0.46, width * 0.46]
    return [width / len(rows[0])] * len(rows[0])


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
    thin = Side(style="thin", color=HEX(LINE))
    head_fill = PatternFill("solid", fgColor=HEX(CREAM))
    top_fill = PatternFill("solid", fgColor=HEX(BRAND))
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
                top = not t.form
                h.font = Font(bold=True, color="FFFFFF" if top else HEX(BRAND))
                h.fill = top_fill if top else head_fill
            width = max(len(str(ws.cell(row=r, column=c).value or "")) for r in range(1, ws.max_row + 1))
            ws.column_dimensions[get_column_letter(c)].width = min(max(10, width + 2), 60)
            for r in range(1, ws.max_row + 1):
                cell = ws.cell(row=r, column=c)
                cell.border = Border(top=thin, bottom=thin, left=thin, right=thin)
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                if isinstance(cell.value, float) and r > 1 and str(t.rows[r - 1][c - 1]).strip().endswith("%"):
                    cell.number_format = "0%"
        if t.form:  # Topic: its value runs across the rest of the row
            for r, row in enumerate(t.rows, start=1):
                if (span := span_from(row)) is not None:
                    for c in range(span + 2, len(row) + 1):
                        ws.cell(row=r, column=c).fill = PatternFill(fill_type=None)
                    ws.merge_cells(start_row=r, start_column=span + 1, end_row=r, end_column=len(row))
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
