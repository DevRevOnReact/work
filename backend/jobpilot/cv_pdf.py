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
from .cv_presentation import header_line, languages
from .cv_periods import is_period_line
from .cv_focus import VacancyFocus, sentences
from .cv_experience import ExperienceEdit, experience_facts, validate_edits
from .cv_role import role_terms, term_present

SECTION_ORDER = ("Summary", "Experience", "Technical Skills", "Education", "Languages")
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
        elif section == "Experience" and is_period_line(line):
            kind = "meta"
        elif section == "Experience" and (("|" in line and ROLE.search(line)) or is_period_line(following)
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


def focused_sections(sections: dict[str, list[str]], job: JobInput, plan: dict[str, Any]) -> tuple[dict[str, list[Block]], dict]:
    # Legacy ATS plans select literal matches only. Tailored CVs use the same
    # contextual selection as the model's source-fact shortlist.
    focus = VacancyFocus(job, contextual="included" in plan)
    output = {name: section_blocks(name, lines) for name, lines in sections.items()}
    omitted: list[dict[str, str]] = []
    kept = 0
    if not focus.skills and not focus.tasks and not focus.words:
        return output, {"omitted_count": 0, "omitted": [], "kept_details": 0, "selected_source_projects": 0}

    def record(section: str, context: str, blocks: list[Block], indices: list[int]) -> list[Block]:
        nonlocal kept
        kept += len(indices)
        omitted.extend({"section": section, "context": context, "text": block.text}
                       for i, block in enumerate(blocks) if i not in indices)
        return [blocks[i] for i in indices]

    summary = [Block("text", sentence) for block in output["Summary"] for sentence in sentences(block.text)]
    chosen = focus.select([b.text for b in summary], 2, 650, fallback=True)
    output["Summary"] = record("Summary", "", summary, sorted(chosen))

    groups: list[list[Block]] = []
    for block in output["Experience"]:
        if not groups or block.kind == "subheading":
            groups.append([])
        groups[-1].append(block)
    experience: list[Block] = []
    for i, group in enumerate(groups):
        headers = [b for b in group if b.kind in {"subheading", "meta"}]
        details = [b for b in group if b.kind not in {"subheading", "meta"}]
        indices = focus.select_experience([b.text for b in details], 4 if i == 0 else 2,
                                          2000 if i == 0 else 1200, plan.get("cv_scores"))
        experience.extend(headers)
        experience.extend(record("Experience", headers[0].text if headers else "", details, indices))
    output["Experience"] = experience
    if not any(focus.score(block.text) > 0 for block in summary):
        details = [block for block in experience if block.kind not in {"subheading", "meta"}]
        best = focus.select([block.text for block in details], 1, 650)
        if best:
            output["Summary"] = [Block("text", details[best[0]].text)]

    projects: list[list[Block]] = []
    for block in output["Selected Projects"]:
        if not projects or block.kind == "subheading":
            projects.append([])
        projects[-1].append(block)
    indices = focus.select([" ".join(b.text for b in group) for group in projects], 2, 1100)
    selected_projects: list[Block] = []
    for i, group in enumerate(projects):
        if i not in indices:
            omitted.append({"section": "Selected Projects", "context": "", "text": " ".join(b.text for b in group)})
    for i in indices:
        selected_projects.extend(projects[i])
    output["Selected Projects"] = selected_projects
    included = plan.get("included", plan["matched"])
    if included:
        output["Technical Skills"] = [Block("text", ", ".join(row["term"] for row in included))]
    else:
        skills = output["Technical Skills"]
        selected = focus.select([b.text for b in skills], 2, 500, fallback=True)
        output["Technical Skills"] = record("Technical Skills", "", skills, selected)
    return output, {"omitted_count": len(omitted), "omitted": omitted[:40], "kept_details": kept,
                    "selected_source_projects": len(indices)}


def cv_blocks(profile: Profile, job: JobInput, plan: dict[str, Any], concept: dict | None = None) -> list[Block]:
    return cv_document(profile, job, plan, [concept] if concept else [])[0]


def experience_groups(blocks: list[Block]) -> list[list[Block]]:
    groups: list[list[Block]] = []
    for block in blocks:
        if not groups or block.kind == "subheading":
            groups.append([])
        groups[-1].append(block)
    return groups


def employer_name(group: list[Block]) -> str:
    header = next((b.text for b in group if b.kind == "subheading"), "")
    parts = [part.strip() for part in header.split("|")]
    return next((re.sub(r"\s*\b(?:19|20)\d{2}.*", "", part).strip(" -–—,")
                 for part in parts if not ROLE.search(part)), "")


def integrate_projects(focused: dict[str, list[Block]], confirmed: dict[str, str]) -> list[dict[str, str]]:
    """Move source projects only where the source explicitly names one employer."""
    groups = experience_groups(focused["Experience"])
    names = [employer_name(group) for group in groups]
    placements: list[dict[str, str]] = []
    for source in experience_groups(focused["Selected Projects"]):
        title = source[0].text if source[0].kind == "subheading" else ""
        details = " ".join(b.text for b in source if b.kind != "subheading")
        content = " ".join(b.text for b in source)
        owners = [i for i, name in enumerate(names) if len(name) >= 3 and
                  re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", content, re.I)]
        approved = confirmed.get(title, "")
        if approved:
            mapped = [i for i,name in enumerate(names) if name.casefold() == approved.casefold()]
            if len(mapped) != 1 or (owners and owners != mapped):
                raise NeedsAttention("Подтверждённая компания проекта не совпадает с исходным опытом")
            owners = mapped
        if len(owners) == 1:
            group = groups[owners[0]]
            if details and not any(details == b.text for b in group):
                group.append(Block("bullet", details))
            target = names[owners[0]]
        else:
            target = "Unassigned: employer evidence required"
        placements.append({"project": title or details[:80], "target": target})
    focused["Experience"] = [block for group in groups for block in group]
    focused["Selected Projects"] = []
    return placements


def cv_document(profile: Profile, job: JobInput, plan: dict[str, Any], projects: list[dict]) -> tuple[list[Block], dict]:
    sections: dict[str, list[str]] = {name: [] for name in (*SECTION_ORDER, "Selected Projects")}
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
    sections["Languages"] = languages(sections["Languages"])
    header = list(dict.fromkeys(clean for line in header if (clean := header_line(line))))
    for i, text in enumerate(header):
        kind = "role" if i == 0 and ROLE.search(text) else "contact" if i < 5 else "text"
        blocks.append(Block(kind, text))
    contact = [value for value in (profile.email, profile.phone, profile.location,
               profile.linkedin, profile.github, profile.portfolio) if value and value.casefold() not in profile.resume_text.casefold()]
    if extra := header_line(" | ".join(contact)):
        blocks.append(Block("contact", extra))
    focused, report = focused_sections(sections, job, {**plan,"cv_scores":profile.evidence.get("cv_scores")})
    promoted = profile.evidence.get("cv_projects", [])
    if promoted:
        focused["Selected Projects"] = [b for g in experience_groups(focused["Selected Projects"])
                                        if g[0].text not in promoted for b in g]
    report["project_placements"] = integrate_projects(focused, profile.project_employers)
    report["project_placements"].extend({"project":title,"target":profile.project_employers[title]}
                                        for title in promoted)
    edits = [ExperienceEdit.model_validate(value) for value in projects]
    declared = {row["skill"] for row in plan["included"]} if "included" in plan else None
    validate_edits(edits,profile,job,declared=declared)
    facts = {fact.id:fact for fact in experience_facts(profile)}
    applied: set[str] = set()
    output: list[Block] = []
    for group in experience_groups(focused["Experience"]):
        employer=next((b.text for b in group if b.kind=="subheading"),"")
        for block in group:
            edit=next((e for e in edits if e.employer==employer and
                       " ".join(facts[e.source_id].text.split())==" ".join(block.text.split())),None)
            output.append(Block(block.kind,edit.text) if edit else block)
            if edit:
                applied.add(edit.source_id)
    focused["Experience"]=output
    if applied!={e.source_id for e in edits}:
        raise NeedsAttention("Не найдена исходная строка опыта для безопасной адаптации CV")
    for section in SECTION_ORDER:
        source_blocks = focused[section]
        if not source_blocks:
            continue
        blocks.append(Block("heading", section))
        blocks.extend(source_blocks)
    report["generated_projects"] = 0
    report["experience_edits"] = len(edits)
    if "included" in plan:
        from .cv_editor import refine
        protected = [e.text for e in edits] if profile.evidence.get("cv_pipeline") else []
        blocks = refine(blocks,profile,job,protected=set(protected))
        if profile.evidence.get("cv_pipeline"):
            from .cv_pipeline import matrix
            report["pre_render_matrix"] = matrix(job,blocks)
            report["protected"] = protected
        experience = "\n".join(block.text for block in blocks if block.kind == "bullet")
        report["role_requirements_in_experience"] = sum(term_present(t, experience) for t in role_terms(job))
    report["words"] = len(" ".join(block.text for block in blocks).split())
    return blocks, report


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


def render_edited_pdf(blocks: list[Block]) -> bytes:
    # Keep a company together when it fits. A new bullet can otherwise push an
    # entire job to the next page even when the document has room for it.
    from pypdf import PdfReader
    content = render_pdf(blocks, compact=True)
    if len(PdfReader(BytesIO(content)).pages) <= 2:
        return content
    return render_pdf(blocks, compact=True, split_roles=True)


def render_pdf(blocks: list[Block], *, compact: bool = False, split_roles: bool = False) -> bytes:
    regular, bold = fonts()
    dense = compact or (len(blocks) > 30 and len(" ".join(block.text for block in blocks).split()) <= 600)
    base = ParagraphStyle("body", fontName=regular, fontSize=10 if dense else 10.5,
                          leading=12 if compact else 12.8 if dense else 14.2, spaceAfter=1 if dense else 2,
                          textColor=colors.HexColor("#171717"), allowWidows=0, allowOrphans=0,
                          splitLongWords=True)
    styles = {
        "text": base,
        "bullet": ParagraphStyle("bullet", parent=base, leftIndent=11, firstLineIndent=0,
                                 bulletIndent=0, bulletFontName=regular, bulletFontSize=10 if dense else 10.5, spaceAfter=0),
        "name": ParagraphStyle("name", parent=base, fontName=bold, fontSize=24 if dense else 26, leading=28 if dense else 30,
                               spaceAfter=2, keepWithNext=True),
        "role": ParagraphStyle("role", parent=base, fontName=bold, fontSize=13, leading=17,
                               spaceAfter=2, keepWithNext=True),
        "contact": ParagraphStyle("contact", parent=base, fontSize=8.5 if dense else 9, leading=10.5 if dense else 12, spaceAfter=0),
        "heading": ParagraphStyle("section", parent=base, fontName=bold, fontSize=12.5 if dense else 14, leading=16 if dense else 18,
                                  spaceBefore=6 if dense else 8, spaceAfter=3 if dense else 4, keepWithNext=True),
        "subheading": ParagraphStyle("subheading", parent=base, fontName=bold, fontSize=10.5 if dense else 11.5, leading=13.5 if dense else 15,
                                     spaceBefore=4 if dense else 5, spaceAfter=1, keepWithNext=True),
        "meta": ParagraphStyle("meta", parent=base, fontSize=8.5 if dense else 9, leading=10.5 if dense else 12, spaceAfter=2 if dense else 3,
                               textColor=colors.HexColor("#444444"), keepWithNext=True),
    }
    output = BytesIO()
    document = SimpleDocTemplate(output, pagesize=A4, leftMargin=42 if compact else 46, rightMargin=42 if compact else 46,
                                 topMargin=34 if compact else 38, bottomMargin=36 if compact else 44, title="Curriculum Vitae", author="",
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
        if block.kind in {"text", "bullet"} and " | " in text:
            label, rest = text.split(" | ", 1)
            text = "<b>" + label + "</b> | " + rest
        paragraph = Paragraph(text, styles[block.kind], bulletText="•" if block.kind == "bullet" else None)
        if not split_roles and experience and (employer or block.kind == "subheading"):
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


def prepare_pdf(profile: Profile, job: JobInput, plan: dict[str, Any], edits: list[dict]) -> tuple[list[Block], dict, bytes]:
    from .cv_editor import finish
    blocks,report = cv_document(profile,job,plan,edits)
    return finish(blocks,report,profile,job)
