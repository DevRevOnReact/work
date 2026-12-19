"""Local resume extraction and activation. No inferred identity or legal declarations."""

import hashlib
import re
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Application, Candidate, Job, Resume
from .resume_links import collect_links, contact_links
from .services import audit, rescore, scoring_context

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_TEXT_CHARS = 1_000_000
PARSER_VERSION = 6
MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
}
PROVENANCE_FIELDS = {
    "resumes", "active_resume_id", "resume_text", "resume_filename", "resume_parse_warnings", "evidence", "resume_links", "project_employers"
}

# These are recognition terms, never default candidate skills.
SKILLS = (
    "React Native", "React", "Next.js", "TypeScript", "JavaScript", "Python", "FastAPI",
    "Flask", "Django", "PostgreSQL", "SQLAlchemy", "Redis", "Docker", "Kubernetes",
    "TanStack Query", "Redux Toolkit", "Redux", "Zustand", "Tailwind", "Storybook", "Vite",
    "REST", "WebSockets", "CI/CD", "Node.js", "Express", "GraphQL", "HTML", "CSS",
    "SQL", "MongoDB", "MySQL", "AWS", "Azure", "GCP", "Git", "Java", "Kotlin",
    "Go", "Golang", "Rust", "C++", "C#", ".NET", "PHP", "Laravel", "Ruby", "Rails",
    "Angular", "Vue", "Svelte", "Swift", "Flutter", "Pandas", "NumPy", "PyTorch",
    "TensorFlow", "OpenAI", "LangChain", "LLM", "Figma", "Jest", "Playwright", "Cypress",
    "PixiJS", "WebGL", "GSAP", "RxJS", "NgRx", "Pydantic", "pgvector",
    "Elasticsearch", "BM25", "RAG", "CatBoost", "OCR", "Strapi", "Sentry", "GrowthBook",
    "SSR", "SSG", "LLM API", "Structured outputs",
)
DOMAINS = (
    "SaaS", "fintech", "payments", "subscriptions", "CRM", "dashboards", "analytics",
    "internal tools", "AI", "LLM", "observability", "e-commerce", "healthcare", "education",
)
ALIASES = {
    "React": r"react(?:\.js|js)?", "Next.js": r"next\.?js",
    "Node.js": r"node\.?js", "PostgreSQL": r"postgres(?:ql)?",
    "Tailwind": r"tailwind(?:\s*css)?", "Vue": r"vue(?:\.js|js)?",
    "PixiJS": r"pixi\.?js", "WebSockets": r"websockets?",
    "TanStack Query": r"(?:tanstack|react)\s+query",
    "Go": r"go(?![\s-]+(?:to|from|through|live|beyond|back|forward|into|over)\b)",
}


@dataclass
class ParsedResume:
    text: str
    facts: dict[str, Any]
    warnings: list[str]


class ResumeParseError(ValueError):
    """A localized, safe error that can be returned to the client."""


def verified_resume(db: Session, resume: Resume, records: dict[str, Any]) -> ParsedResume:
    """Reuse extracted data only for the verified original and parser version."""
    from .resume_storage import read_file

    content = read_file(db, resume)
    if hashlib.sha256(content).hexdigest() != resume.sha256:
        raise ValueError("Нарушена целостность файла резюме. Загрузите его повторно")
    record = records.get(resume.id, {})
    if (record.get("sha256") == resume.sha256 and record.get("parser_version") == PARSER_VERSION
            and isinstance(record.get("text"), str) and record["text"]
            and isinstance(record.get("facts"), dict) and isinstance(record.get("warnings"), list)):
        return ParsedResume(record["text"], record["facts"], record["warnings"])
    return parse_resume(content, resume.filename)


def refresh_resume_records(db: Session) -> int:
    """Refresh versioned extraction from intact originals without switching the active CV."""
    candidate = db.get(Candidate, 1)
    if not candidate:
        return 0
    records = dict(candidate.facts.get("resumes", {}))
    changed = 0
    active = {}
    for resume in db.scalars(select(Resume).where(Resume.storage_key != "")):
        record = records.get(resume.id, {})
        if record.get("parser_version") == PARSER_VERSION and record.get("sha256") == resume.sha256:
            continue
        try:
            parsed = verified_resume(db, resume, records)
        except (OSError, ValueError):
            continue
        records[resume.id] = {**record, "text": parsed.text, "facts": parsed.facts, "warnings": parsed.warnings,
                              "sha256": resume.sha256, "parser_version": PARSER_VERSION}
        if resume.id == candidate.facts.get("active_resume_id"):
            active = {key: parsed.facts[key] for key in (
                "skills", "domains", "years_experience", "employment", "projects", "education", "languages",
                "linkedin", "github", "portfolio", "resume_links")}
            active.update(resume_text=parsed.text, resume_parse_warnings=parsed.warnings)
        changed += 1
    if changed:
        candidate.facts = {**candidate.facts, **active, "resumes": records}
        candidate.version += 1
    return changed


def _recognized(text: str, terms: tuple[str, ...]) -> list[str]:
    found = []
    for term in terms:
        pattern = r"(?<![\w+#])(?:" + ALIASES.get(term, re.escape(term)) + r")(?![\w+#])"
        for match in re.finditer(pattern, text, re.IGNORECASE):
            prefix = re.split(r"[\n;.!?]", text[:match.start()])[-1][-85:]
            if not re.search(r"(?:no|without|lack of|not).*?(?:experience|knowledge)|never used|"
                             r"нет.*опыта|не работал|не использовал|планирую изучить|want to learn",
                             prefix, re.IGNORECASE):
                found.append(term)
                break
    return found


def extract_facts(text: str) -> tuple[dict[str, Any], list[str]]:
    """Conservative facts with explicit empty values for unsupported fields.

    Unstructured sections retain their source text instead of inventing employers,
    dates or degrees. Authorization and other legal answers are never extracted.
    """
    facts: dict[str, Any] = {
        "full_name": None, "email": None, "phone": None, "location": "",
        "years_experience": 0, "portfolio": "", "linkedin": None, "github": None,
        "skills": _recognized(text, SKILLS), "domains": _recognized(text, DOMAINS),
        "employment": [], "projects": [], "education": [], "languages": {},
    }
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    email = re.search(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}", text)
    if email:
        facts["email"] = email.group()
    for field, label in (("full_name", r"(?:full\s+)?name|имя|фио"),
                         ("location", r"location|based in|местоположение|город"),
                         ("phone", r"phone|tel(?:ephone)?|телефон"),
                         ("portfolio", r"portfolio|website|портфолио")):
        match = re.search(rf"^(?:{label})\s*:\s*([^\n|]+)", text, re.IGNORECASE | re.MULTILINE)
        if match:
            facts[field] = match.group(1).strip()
    # A name on the first line is accepted only when it consists of 2-4 name-like words.
    if not facts["full_name"] and lines:
        first = lines[0]
        words = first.split()
        role_words = (r"engineer|developer|resume|curriculum|vitae|designer|manager|skills|experience|"
                      r"резюме|разработчик|инженер|менеджер|дизайнер|аналитик|навыки|опыт|программист|специалист|руководитель")
        if (2 <= len(words) <= 4 and not re.search(role_words, first, re.IGNORECASE)
                and all(re.fullmatch(r"[^\W\d_][^\W\d_'-]*[’'\-]?[^\W\d_]*", w)
                        and w[0].isupper() for w in words)):
            facts["full_name"] = first
    if not facts["phone"]:
        phone = re.search(r"(?<!\w)\+\d[\d ()-]{7,23}\d", text)
        if phone and 8 <= len(re.sub(r"\D", "", phone.group())) <= 15:
            facts["phone"] = phone.group().strip()
    for field in ("github", "linkedin"):
        match = re.search(rf"(?:https?://)?(?:www\.)?{field}\.com/[\w./%-]+", text, re.IGNORECASE)
        if match:
            value = match.group().rstrip("./")
            facts[field] = value if value.lower().startswith("http") else "https://" + value
    years = re.search(
        r"\b(\d{1,2}(?:\.\d)?)\+?\s*(?:years?|yrs?)\s+(?:of\s+)?"
        r"(?:(?:professional|commercial|software|development|engineering)\s+){0,3}experience\b",
        text, re.IGNORECASE,
    )
    if not years:
        years = re.search(
            r"\b(\d{1,2}(?:\.\d)?)\+?\s*(?:years?|yrs?)\s+(?:in|of)\s+"
            r"(?:(?:professional|commercial)\s+)?(?:software\s+engineering|software\s+development|"
            r"(?:front[ -]?end|back[ -]?end|full[ -]?stack|web)\s+(?:development|engineering))\b",
            text, re.IGNORECASE,
        )
    if not years:
        years = re.search(
            r"\b(\d{1,2}(?:[.,]\d)?)\+?\s*(?:лет|года?|год)\s+"
            r"(?:(?:коммерческого|профессионального|общего)\s+)?опыта\b",
            text, re.IGNORECASE,
        )
    if not years:
        years = re.search(r"\b(?:более|свыше)\s+(\d{1,2}(?:[.,]\d)?)\+?\s+лет\s+"
                          r"(?:разрабатываю|разработки|работаю|работы|опыта)", text, re.IGNORECASE)
    if not years:
        years = re.search(
            r"\b(?:опыт(?:\s+работы)?|experience)\s*[:—-]\s*"
            r"(\d{1,2}(?:[.,]\d)?)\+?\s*(?:лет|года?|год|years?|yrs?)\b",
            text, re.IGNORECASE,
        )
    if years:
        facts["years_experience"] = float(years.group(1).replace(",", "."))
    if not facts["location"]:
        # Only read an explicit country in the contact/header area, never an employer's address.
        from .domain import _countries
        for line in lines[:6]:
            countries = _countries(line)
            if countries and re.search(r"remote|удал[её]н|based in|\||·|,", line, re.I):
                facts["location"] = ", ".join(sorted(countries))
                break
    language_labels = {
        "English": r"english|английский", "Russian": r"russian|русский",
        "German": r"german|немецкий", "French": r"french|французский",
        "Spanish": r"spanish|испанский", "Georgian": r"georgian|грузинский",
        "Ukrainian": r"ukrainian|украинский", "Portuguese": r"portuguese|португальский",
        "Chinese": r"chinese|китайский", "Japanese": r"japanese|японский",
    }
    level = (r"[ABC][12]|native(?:\s+speaker)?|fluent|advanced|upper[ -]intermediate|"
             r"intermediate|elementary|beginner|basic|professional(?:\s+working)?(?:\s+proficiency)?|"
             r"родной|свободн(?:ый|о)|продвинутый|средний|начальный|базовый")
    for language, labels in language_labels.items():
        match = re.search(
            rf"\b(?:{labels})\s*(?:[:—–-]\s*|\(\s*)?({level})\b", text, re.IGNORECASE
        )
        if match:
            facts["languages"][language] = match.group(1)
    sections = {
        "experience": "employment", "work experience": "employment",
        "professional experience": "employment", "employment": "employment",
        "employment history": "employment", "career history": "employment",
        "projects": "projects", "selected projects": "projects", "education": "education",
        "professional projects": "projects", "personal projects": "projects",
        "опыт работы": "employment", "проекты": "projects", "образование": "education",
    }
    headings = set(sections) | {
        "skills", "technical skills", "summary", "profile", "languages", "certifications",
        "contact", "interests", "навыки", "языки", "professional summary", "technical expertise",
    }
    current: str | None = None
    section_lines: list[str] = []

    def finish() -> None:
        if current and section_lines:
            facts[current].append({"summary": "\n".join(section_lines)})

    for line in lines:
        heading = line.rstrip(":").casefold()
        if heading in headings:
            finish()
            current = sections.get(heading)
            section_lines = []
        elif current:
            section_lines.append(line)
    finish()
    warnings = ["Проверьте извлечённые факты: разрешение на работу и юридические ответы не определяются автоматически."]
    if not facts["full_name"]:
        warnings.append("Не удалось достоверно определить полное имя.")
    if any(facts[field] for field in ("employment", "projects", "education")):
        warnings.append("Опыт работы, проекты и образование сохранены исходным текстом для проверки.")
    from .candidate_evidence import extract_evidence
    facts["evidence"] = extract_evidence(text)
    dated_years = facts["evidence"]["experience"]
    if dated_years["method"] == "union_of_employment_intervals":
        facts["years_experience"] = dated_years["total_years"]
        if dated_years["statement_exceeds_listed"]:
            warnings.append("Заявленный стаж превышает объединение перечисленных периодов: сохранены обе величины и исходные свидетельства.")
    elif not years:
        warnings.append("Стаж не удалось подтвердить заявлением или датами коммерческой работы; 0 означает неизвестный стаж.")
    return facts, warnings


def parse_resume(content: bytes, filename: str) -> ParsedResume:
    suffix = Path(filename).suffix.lower()
    if suffix not in MEDIA_TYPES:
        raise ResumeParseError("Загрузите резюме в формате PDF, DOCX или TXT")
    if not content or len(content) > MAX_UPLOAD_BYTES:
        raise ResumeParseError("Загрузите непустое резюме размером не более 10 МБ")
    embedded: list[dict[str, str]] = []
    try:
        if suffix == ".pdf":
            if not content.startswith(b"%PDF-") or b"%%EOF" not in content[-2048:]:
                raise ResumeParseError("Загрузите полный PDF-файл")
            reader = PdfReader(BytesIO(content))
            if reader.is_encrypted:
                raise ResumeParseError("Загрузите PDF без пароля и шифрования")
            if len(reader.pages) > 100:
                raise ResumeParseError("Резюме должно содержать не более 100 страниц")
            parts = []
            total = 0
            for page in reader.pages:
                stream = page.get_contents()
                if stream is not None and len(stream.get_data()) > 20 * 1024 * 1024:
                    raise ResumeParseError("Содержимое страницы PDF слишком велико")
                runs: list[tuple[str, float, float]] = []
                def visit(value: str, cm: list[float], tm: list[float], font: dict | None, size: float) -> None:
                    if value.strip() and len(runs) < 10000:
                        runs.append((value.strip()[:200], tm[4] * cm[0] + tm[5] * cm[2] + cm[4],
                                     tm[4] * cm[1] + tm[5] * cm[3] + cm[5]))
                part = page.extract_text(visitor_text=visit) or ""
                for ref in list(page.get("/Annots", []))[:1000]:
                    obj = ref.get_object()
                    if obj.get("/Subtype") != "/Link":
                        continue
                    action = obj.get("/A", {})
                    action = action.get_object() if hasattr(action, "get_object") else action
                    if action.get("/S") != "/URI" or not isinstance(action.get("/URI"), str):
                        continue
                    label = str(obj.get("/Contents", ""))[:200]
                    rect = obj.get("/Rect", [])
                    if len(rect) == 4:
                        labels = [value for value, x, y in runs if float(rect[0]) - 2 <= x <= float(rect[2]) + 2
                                  and float(rect[1]) - 2 <= y <= float(rect[3]) + 2]
                        label = " ".join(labels)[:200] or label
                    embedded.append({"url": str(action["/URI"]), "label": label, "source": "pdf_hyperlink"})
                total += len(part)
                if total > MAX_TEXT_CHARS:
                    raise ResumeParseError("Текст резюме слишком велик")
                parts.append(part)
            # Some embedded PDF fonts export the bullet glyph as ASCII DEL.
            text = re.sub(r"(?m)^([ \t]*)\x7f[ \t]*", r"\1• ", "\n".join(parts)).replace("\x7f", "")
        elif suffix == ".docx":
            with ZipFile(BytesIO(content)) as archive:
                infos = archive.infolist()
                if len(infos) > 1000 or sum(i.file_size for i in infos) > 20 * 1024 * 1024:
                    raise ResumeParseError("Распакованное содержимое DOCX слишком велико")
                if "[Content_Types].xml" not in archive.namelist():
                    raise ResumeParseError("Загрузите корректный документ DOCX")
                names = ["word/document.xml"] + sorted(
                    n for n in archive.namelist() if re.fullmatch(r"word/(?:header|footer)\d+\.xml", n)
                )
                paragraphs = []
                ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
                for name in names:
                    xml = archive.read(name)
                    if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
                        raise ResumeParseError("DOCX содержит неподдерживаемые XML-объявления")
                    root = ElementTree.fromstring(xml)
                    relation_name = "word/_rels/" + Path(name).name + ".rels"
                    relations = {}
                    if relation_name in archive.namelist():
                        relation_xml = archive.read(relation_name)
                        if b"<!DOCTYPE" in relation_xml.upper() or b"<!ENTITY" in relation_xml.upper():
                            raise ResumeParseError("DOCX содержит неподдерживаемые XML-объявления")
                        relations = {r.get("Id"): r.get("Target", "") for r in ElementTree.fromstring(relation_xml)
                                     if r.get("TargetMode") == "External" and r.get("Type", "").endswith("/hyperlink")}
                    for hyperlink in root.iter(ns + "hyperlink"):
                        target = relations.get(hyperlink.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"))
                        if target:
                            embedded.append({"url": target, "label": "".join(n.text or "" for n in hyperlink.iter(ns + "t")),
                                             "source": "docx_hyperlink"})
                    for paragraph in root.iter(ns + "p"):
                        instructions = ["".join(n.text or "" for n in paragraph.iter(ns + "instrText"))]
                        instructions += [n.get(ns + "instr", "") for n in paragraph.iter(ns + "fldSimple")]
                        for instruction in instructions:
                            target_match = re.search(r'\bHYPERLINK\s+(?:"([^"]+)"|(\S+))', instruction, re.I)
                            if target_match:
                                embedded.append({"url": target_match.group(1) or target_match.group(2),
                                    "label": "".join(n.text or "" for n in paragraph.iter(ns + "t")), "source": "docx_hyperlink"})
                        paragraphs.append("".join(
                            element.text or "" if element.tag == ns + "t" else
                            "\t" if element.tag == ns + "tab" else
                            "\n" if element.tag in {ns + "br", ns + "cr"} else ""
                            for element in paragraph.iter()
                        ))
                text = "\n".join(paragraphs)
        else:
            encoding = "utf-16" if content.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
            text = content.decode(encoding)
    except (BadZipFile, KeyError, ElementTree.ParseError, UnicodeError) as exc:
        raise ValueError("Не удалось прочитать резюме. Загрузите корректный PDF, DOCX или TXT в UTF-8/UTF-16") from exc
    except ResumeParseError:
        raise
    except Exception as exc:
        # Parser exceptions vary between PDF versions; do not leak document content.
        raise ValueError("Не удалось прочитать резюме. Загрузите корректный документ без шифрования") from exc
    if len(text) > MAX_TEXT_CHARS:
        raise ValueError("Текст резюме слишком велик")
    if any(ord(c) < 32 and c not in "\n\r\t\f" for c in text):
        raise ValueError("Резюме содержит двоичные данные или неподдерживаемый текст")
    text = "\n".join(line.strip() for line in text.replace("\r\n", "\n").replace("\r", "\n").splitlines()).strip()
    if not text or not any(c.isalnum() for c in text):
        raise ValueError("Читаемый текст не найден. Распознайте сканированный PDF (OCR) перед загрузкой")
    facts, warnings = extract_facts(text)
    links = collect_links(text, embedded)
    facts.update(contact_links(links), resume_links=links)
    from .candidate_evidence import extract_evidence
    facts["evidence"] = extract_evidence(text, filename)
    return ParsedResume(text, facts, warnings)


def rescore_pending(db: Session) -> int:
    """Use existing audited transitions, without touching queued or attempted work."""
    rows = db.execute(
        select(Job, Application).join(Application).where(
            Application.state.in_({"DISCOVERED", "NORMALIZED", "MATCHED", "REJECTED"}),
            Application.submit_intent_at.is_(None), Application.submitted_at.is_(None),
            Application.attempt_id.is_(None),
        ).with_for_update(of=Application)
    ).all()
    candidate_profile, active_resume_valid = scoring_context(db)
    for job, application in rows:
        attention = application.attention
        # A preflight selection on an unattempted application may belong to the
        # previous active resume. Let readiness bind the current selection again.
        application.resume_id = None
        rescore(db, job, application, candidate_profile, active_resume_valid)
        if job.duplicate_of and attention:
            application.attention = attention
    return len(rows)


def activate_resume(db: Session, candidate: Candidate, resume: Resume, parsed: ParsedResume) -> int:
    records = dict(candidate.facts.get("resumes", {}))
    previous = records.get(resume.id, {})
    owners = previous.get("project_employers", {}) if previous.get("sha256") == resume.sha256 else {}
    records[resume.id] = {
        "filename": resume.filename, "sha256": resume.sha256,
        "parser_version": PARSER_VERSION,
        "media_type": MEDIA_TYPES[Path(resume.filename).suffix.lower()],
        "text": parsed.text, "facts": parsed.facts, "warnings": parsed.warnings,
        "experience_cards": previous.get("experience_cards", []) if previous.get("sha256") == resume.sha256 else [],
        "project_employers": owners,
    }
    candidate.facts = {
        **candidate.facts, **parsed.facts, "resumes": records,
        "active_resume_id": resume.id, "resume_text": parsed.text,
        "resume_filename": resume.filename, "resume_parse_warnings": parsed.warnings,
        "project_employers": owners,
        "location": candidate.facts.get("location") or parsed.facts.get("location", ""),
        "relocation": candidate.facts.get("relocation", ""),
    }
    candidate.version += 1
    count = rescore_pending(db)
    audit(db, "cv_activated", {
        "resume_id": resume.id, "sha256": resume.sha256,
        "profile_version": candidate.version, "jobs_rescored": count,
    })
    return count
