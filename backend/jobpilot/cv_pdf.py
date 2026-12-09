"""Selectable-text A4 CVs following the owner's single-column reference layout."""
import re
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate

from .answers import NeedsAttention
from .domain import JobInput, Profile

SECTION_ORDER = ("Summary", "Experience", "Selected Projects", "Technical Skills", "Education", "Languages")
HEADINGS = {
    "summary": "Summary", "profile": "Summary", "professional summary": "Summary", "about me": "Summary",
    "о себе": "Summary", "профиль": "Summary",
    "experience": "Experience", "work experience": "Experience", "professional experience": "Experience",
    "employment": "Experience", "employment history": "Experience", "career history": "Experience",
    "опыт работы": "Experience", "опыт": "Experience",
    "projects": "Selected Projects", "selected projects": "Selected Projects", "personal projects": "Selected Projects",
    "проекты": "Selected Projects",
    "skills": "Technical Skills", "technical skills": "Technical Skills", "technical expertise": "Technical Skills",
    "technologies": "Technical Skills", "навыки": "Technical Skills", "технические навыки": "Technical Skills",
    "education": "Education", "образование": "Education", "languages": "Languages", "языки": "Languages",
}
BULLET = re.compile(r"^\s*[•▪◦*\-]\s+")
DATE = re.compile(r"^(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\s+)?(?:19|20)\d{2}\b", re.I)
ROLE = re.compile(r"engineer|developer|architect|manager|designer|аналитик|инженер|разработчик", re.I)


@dataclass(frozen=True)
class Block:
    kind: str
    text: str


def section_blocks(section: str, lines: list[str]) -> list[Block]:
    blocks: list[Block] = []
    for i, raw in enumerate(lines):
        bullet = bool(BULLET.match(raw))
        line = BULLET.sub("", raw).strip()
        if not line:
            continue
        following = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if bullet:
            kind = "bullet"
        elif section == "Experience" and DATE.match(line):
            kind = "meta"
        elif section == "Experience" and (("|" in line and ROLE.search(line)) or DATE.match(following)
                                          or re.search(r"\b(?:19|20)\d{2}\s*[-–—]", line)):
            kind = "subheading"
        elif (section == "Selected Projects" and len(line) < 100 and not re.search(r"[.!?]$", line)
              and following and (not blocks or (blocks[-1].kind == "text" and re.search(r"[.!?]$", blocks[-1].text)))
              and not re.match(r"Built|Developed|Implemented|Created|Designed|Integrated|I\s", line, re.I)):
            kind = "subheading"
        else:
            kind = "text"
        # PDF extraction splits sentences across physical lines. Preserve each
        # source bullet/project and rejoin only its soft wraps.
        if (kind == "text" and blocks and blocks[-1].kind in {"text", "bullet"}
                and (blocks[-1].kind == "bullet" or not re.search(r"[.!?:;]$", blocks[-1].text))
                and not (section == "Technical Skills" and "|" in line)):
            previous = blocks.pop()
            blocks.append(Block(previous.kind, previous.text + " " + line))
        else:
            blocks.append(Block(kind, line))
    return blocks


def cv_blocks(profile: Profile, job: JobInput, plan: dict[str, Any], concept: dict | None = None) -> list[Block]:
    sections: dict[str, list[str]] = {name: [] for name in SECTION_ORDER}
    header: list[str] = []
    current: str | None = None
    for raw in profile.resume_text.splitlines():
        line = raw.strip()
        heading = HEADINGS.get(line.rstrip(":").casefold())
        if heading:
            current = heading
        elif line:
            (sections[current] if current else header).append(line)
    blocks: list[Block] = []
    name = profile.full_name or (header[0] if header else "")
    if name:
        blocks.append(Block("name", name))
    if header and header[0].casefold() == name.casefold():
        header.pop(0)
    for i, text in enumerate(header):
        kind = "role" if i == 0 and ROLE.search(text) else "contact" if i < 5 else "text"
        blocks.append(Block(kind, text))
    contact = [value for value in (profile.email, profile.phone, profile.location,
               profile.linkedin, profile.github, profile.portfolio) if value and value.casefold() not in profile.resume_text.casefold()]
    if contact:
        blocks.append(Block("contact", " | ".join(contact)))
    for section in SECTION_ORDER:
        lines = sections[section]
        keywords = ", ".join(row["term"] for row in plan["matched"]) if section == "Technical Skills" else ""
        if not lines and not keywords and not (section == "Selected Projects" and concept):
            continue
        blocks.append(Block("heading", section))
        if keywords:
            blocks.append(Block("text", "Relevant technologies | " + keywords))
        blocks.extend(section_blocks(section, lines))
        if section == "Selected Projects" and concept:
            blocks.append(Block("subheading", concept["title"]))
            blocks.extend(Block("bullet", step) for step in concept["steps"])
    return blocks


@lru_cache(maxsize=1)
def fonts() -> tuple[str, str]:
    # Deployment images install the open Liberation font. Native Windows/macOS
    # use their installed Arial; font files are embedded, never rasterized.
    candidates = [
        ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
        ("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf", "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"),
        ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    ]
    for regular, bold in candidates:
        if Path(regular).is_file() and Path(bold).is_file():
            pdfmetrics.registerFont(TTFont("CVSans", regular))
            pdfmetrics.registerFont(TTFont("CVSansBold", bold))
            pdfmetrics.registerFontFamily("CVSans", normal="CVSans", bold="CVSansBold")
            return "CVSans", "CVSansBold"
    raise NeedsAttention("Для PDF нужен шрифт Arial, Liberation Sans или DejaVu Sans. Установите fonts-liberation.")


def render_pdf(blocks: list[Block]) -> bytes:
    regular, bold = fonts()
    base = ParagraphStyle("body", fontName=regular, fontSize=10.5, leading=14.2, spaceAfter=2,
                          textColor=colors.HexColor("#171717"), allowWidows=0, allowOrphans=0,
                          splitLongWords=True)
    styles = {
        "text": base,
        "bullet": ParagraphStyle("bullet", parent=base, leftIndent=11, firstLineIndent=0,
                                 bulletIndent=0, bulletFontName=regular, bulletFontSize=10.5, spaceAfter=0),
        "name": ParagraphStyle("name", parent=base, fontName=bold, fontSize=26, leading=30,
                               spaceAfter=2, keepWithNext=True),
        "role": ParagraphStyle("role", parent=base, fontName=bold, fontSize=13, leading=17,
                               spaceAfter=2, keepWithNext=True),
        "contact": ParagraphStyle("contact", parent=base, fontSize=9, leading=12, spaceAfter=0),
        "heading": ParagraphStyle("section", parent=base, fontName=bold, fontSize=14, leading=18,
                                  spaceBefore=8, spaceAfter=4, keepWithNext=True),
        "subheading": ParagraphStyle("subheading", parent=base, fontName=bold, fontSize=11.5, leading=15,
                                     spaceBefore=5, spaceAfter=1, keepWithNext=True),
        "meta": ParagraphStyle("meta", parent=base, fontSize=9, leading=12, spaceAfter=3,
                               textColor=colors.HexColor("#444444"), keepWithNext=True),
    }
    output = BytesIO()
    document = SimpleDocTemplate(output, pagesize=A4, leftMargin=46, rightMargin=46,
                                 topMargin=38, bottomMargin=44, title="Curriculum Vitae", author="",
                                 pageCompression=1)
    story: list[Any] = []
    employer: list[Paragraph] = []
    experience = False
    for block in blocks:
        if block.kind == "heading" or (experience and block.kind == "subheading"):
            if employer:
                story.append(KeepTogether(employer))
                employer = []
        if block.kind == "heading":
            experience = block.text == "Experience"
        text = escape(re.sub(r"\s*\|\s*", " | ", block.text.replace("\u2011", "-").replace("\u00ad", "")))
        if block.kind == "text" and " | " in text:
            label, rest = text.split(" | ", 1)
            text = "<b>" + label + "</b> | " + rest
        paragraph = Paragraph(text, styles[block.kind], bulletText="•" if block.kind == "bullet" else None)
        if experience and (employer or block.kind == "subheading"):
            employer.append(paragraph)
        else:
            story.append(paragraph)
    if employer:
        story.append(KeepTogether(employer))
    def canvas_factory(*args: Any, **kwargs: Any) -> Canvas:
        kwargs["invariant"] = 1
        return Canvas(*args, **kwargs)
    document.build(story, canvasmaker=canvas_factory)
    return output.getvalue()
