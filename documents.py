import io
import re

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from pypdf import PdfReader

NAVY = RGBColor(0x12, 0x3F, 0x69)
GREY = RGBColor(0x45, 0x50, 0x5C)


def extract_text(name: str, data: bytes) -> str:
    name = name.lower()
    if name.endswith(".docx"):
        doc = Document(io.BytesIO(data))
        # CV templates often keep content in tables, so read every paragraph in the body
        text = "\n".join("".join(t.text or "" for t in p.iter(qn("w:t")))
                         for p in doc.element.body.iter(qn("w:p")))
    elif name.endswith(".pdf"):
        text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)
    elif name.endswith(".txt"):
        text = data.decode("utf-8", errors="replace")
    else:
        raise ValueError("use a .docx, .pdf or .txt file")
    if not text.strip():
        raise ValueError("no text found (scanned files are not supported)")
    return text.strip()


def build_docx(text: str) -> bytes:
    """Markers: '# ' name, then header lines; '## ' section; '### ' entry; '> ' detail; '- ' bullet."""
    doc = Document()
    for section in doc.sections:
        section.page_width, section.page_height = Mm(210), Mm(297)
        section.top_margin = section.bottom_margin = Mm(11)
        section.left_margin = section.right_margin = Mm(13)
    _style(doc, "Normal", 9)
    _style(doc, "List Bullet", 9)
    _style(doc, "Title", 19, NAVY).paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    heading = _style(doc, "Heading 1", 10.5, NAVY)
    heading.paragraph_format.space_before = Pt(6)
    heading.paragraph_format.space_after = Pt(3)
    title_border = doc.styles["Title"].element.pPr.find(qn("w:pBdr"))
    if title_border is not None:
        doc.styles["Title"].element.pPr.remove(title_border)

    rtl = bool(re.search(r"[\u0600-\u06FF]", text))
    cv = text.lstrip().startswith("# ")
    header, headline = False, False
    for line in text.replace("**", "").splitlines():
        line = line.strip()
        if cv and not line:
            continue
        if line.startswith("# "):
            p = doc.add_heading(line[2:], 0)
            p.runs[0].font.all_caps = True
            header, headline = True, True
        elif line.startswith("## "):
            header = False
            p = doc.add_heading(line[3:], 1)
            p.runs[0].font.all_caps = True
            _underline(p)
        elif header:
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = p.add_run(line)
            run.font.size = Pt(10.5 if headline else 9)
            if headline:
                run.bold, run.font.color.rgb = True, NAVY
            headline = False
        elif line.startswith("### "):
            title, bar, details = line[4:].partition(" | ")
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.keep_with_next = True
            p.add_run(title).bold = True
            p.add_run(bar + details).font.color.rgb = GREY
        elif line.startswith("> "):
            p = doc.add_paragraph()
            run = p.add_run(line[2:])
            run.italic, run.font.color.rgb = True, GREY
        elif line.startswith(("- ", "• ")):
            p = doc.add_paragraph(line[2:], style="List Bullet")
        else:
            p = doc.add_paragraph()
            label = cv and re.match(r"([^:.]{2,30}:)(\s.+)", line)
            if label:
                p.add_run(label[1]).bold = True
                p.add_run(label[2])
            else:
                p.add_run(line)
        if rtl:
            p._p.get_or_add_pPr().insert_element_before(p._p.makeelement(qn("w:bidi"), {}), "w:spacing", "w:ind", "w:jc", "w:rPr")
            for run in p.runs:
                run.font.rtl = True
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def _style(doc, name: str, size: float, color: RGBColor | None = None):
    style = doc.styles[name]
    style.font.name, style.font.size, style.font.bold = "Arial", Pt(size), color is not None
    if color is not None:
        style.font.color.rgb = color
    fonts = style.element.rPr.find(qn("w:rFonts"))
    for key in list(fonts.attrib):  # theme fonts would override Arial
        if "Theme" in key:
            del fonts.attrib[key]
    style.paragraph_format.space_after = Pt(1)
    style.paragraph_format.line_spacing = 1.0
    if name == "Title":
        style.paragraph_format.space_after = Pt(0)
    return style


def _underline(p):
    border = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for key, value in (("val", "single"), ("sz", "8"), ("space", "1"), ("color", str(NAVY))):
        bottom.set(qn("w:" + key), value)
    border.append(bottom)
    p._p.get_or_add_pPr().insert_element_before(border, "w:shd", "w:tabs", "w:spacing", "w:ind", "w:jc", "w:rPr")
