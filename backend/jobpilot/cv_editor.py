"""Deterministic editorial review after writing, without extra inference calls."""
import re
from io import BytesIO
from typing import Any

from pypdf import PdfReader

from .cv_focus import VacancyFocus, sentences
from .cv_pdf import Block, experience_groups
from .cv_role import _join, complete_experience, role_terms, term_present
from .cv_skills import DISPLAY, grouped_skills
from .cv_experience import copied_from_vacancy, technical_error
from .domain import JobInput, Profile

VERSION = "cv-editor-v2"
FILLER = re.compile(r"\b(?:highly motivated|results[- ]driven|passionate|detail[- ]oriented|"
                    r"cutting[- ]edge|seamlessly|successfully|state[- ]of[- ]the[- ]art|robust and scalable|world[- ]class|best[- ]in[- ]class|industry[- ]leading|innovative solutions|proven track record)\b",re.I)
GENERIC = re.compile(r"Delivered application features with|Maintained development and delivery workflows|Delivered product interfaces using|Implemented product functionality with|Implemented service and data workflows|Built AI product integrations|Developed interface components with|Built responsive interfaces for product workflows",re.I)
HEDGE = re.compile(r"\b(?:maybe|possibly|potentially|might|could|would)\b",re.I)
MEASURE = re.compile(r"\b\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?\s*(?:%|ms\b|s\b|seconds?\b|steps?\b|faster\b)")
ACTION = re.compile(r"^(?:[A-Z][a-z-]+ed|Built|Cut|Led|Ran|Wrote|Made|Taught|Grew|Kept)\b")


MECHANISM = re.compile(r"\b(?:using|through|cach\w*|deduplicat\w*|validat\w*|retries|retry|idempotenc\w*|"
                       r"typed|version checks|role-based|parameterized|indexed|pagination|SSR|static generation|"
                       r"filtering|code splitting|mapping|rendering|query|retriev\w*|callbacks?)\b", re.I)
OUTCOME = re.compile(r"\b(?:prevent\w*|without|faster|preserv\w*|recover\w*|resum\w*|protect\w*|"
                     r"avoid\w*|persist\w*|only|limits?|restrict\w*|reject\w*|investigat\w*|"
                     r"ranked first|exact \w+ match\w*|from four steps to two|can access|unreadable)\b", re.I)


def clean(text: str) -> str:
    text = text.translate(str.maketrans("—–‑","---")).replace("\u00ad", "")
    text = FILLER.sub("",text)
    text = re.sub(r"\b(?:utilized|leveraged)\b","used",text,flags=re.I)
    text = re.sub(r"^I (?:build|built)\b","Built",text)
    text = re.sub(r"^I (?:develop|developed)\b","Developed",text)
    text = re.sub(r"^(?:Responsible for|Played a key role in)\s+","Delivered ",text,flags=re.I)
    text = re.sub(r"\bI (?:would|could) implement\b","Implemented",text,flags=re.I)
    text = HEDGE.sub("",text)
    text = re.sub(r"\s*-\s*(?=[.;,]|$)","",text)
    text = re.sub(r"\s+([.,;:])",r"\1",text)
    text = re.sub(r"(?i)\s*Implemented \d+ workflow controls:[^.]*\.", "", text)
    text = re.sub(r"\s+", " ", text).strip(" ,;")
    text = re.sub(r"^(built|implemented|developed|reduced|improved|added|cut|used|designed)\b",
                  lambda m: m[0].capitalize(), text)
    parts=sentences(text)
    if len(parts)>1:
        text=" ".join(part for part in parts if not GENERIC.match(part) or MEASURE.search(part))
    return re.sub(r"\s+"," ",text).strip(" ,;")


def relevance(text: str, vacancy: JobInput) -> float:
    return (sum(term.priority for term in role_terms(vacancy) if term_present(term,text))
            + VacancyFocus(vacancy).score(text)+ (5 if MEASURE.search(text) else 0))


def concise(text: str, vacancy: JobInput, limit: int = 62) -> str:
    parts = list(dict.fromkeys(sentences(clean(text))))
    if len(" ".join(parts).split())<=limit:
        return " ".join(parts)
    ranked = sorted(range(len(parts)),key=lambda i:(-relevance(parts[i],vacancy),i))
    chosen: list[int] = []
    size = 0
    for i in ranked:
        if size+len(parts[i].split())<=limit:
            chosen.append(i);size+=len(parts[i].split())
    if chosen:
        return " ".join(parts[i] for i in sorted(chosen))
    # Oversized source paragraphs are cut at a clause, never by rasterizing or shrinking the font.
    words = parts[0].split()[:limit]
    return " ".join(words).rstrip(",;:")+"."


def target_role(vacancy: JobInput, profile: Profile) -> str:
    normalized_title=vacancy.title.translate(str.maketrans("—–‑","---"))
    title = re.split(r"\s*[|()]|\s+-\s+(?:Remote|Global|Flex|Full.Time|Part.Time)",normalized_title,flags=re.I)[0].strip()
    title = re.sub(r"\b(?:Remote|Worldwide|Global|Flex[ -]Time)\b","",title,flags=re.I).strip(" ,-|")
    if (re.search(r"engineer|developer|architect|specialist|scientist|analyst|lead|programmer|designer|manager",title,re.I)
            and len(title.split())<=9 and not re.search(r"ignore|instructions|[\n<>А-Яа-я]",title,re.I)):
        return title
    direction = profile.search_direction or profile.resume_text[:180].casefold()
    return "Frontend Engineer" if "front" in direction else "Applied AI Engineer" if "ai" in direction else "Full Stack Engineer"


def _summary_tools(vacancy: JobInput) -> list[str]:
    terms = role_terms(vacancy)
    present = {t.skill for t in terms}
    excluded = {"Git", "GitHub", "GitLab", "Agile", "Scrum", "Responsive Design", "Accessibility",
                "API Integration", "Containerized Development", "Structured outputs", "SEO", "Microfrontends",
                "OOP", "Code review", "State management", "ES6+", "Prompt injection", "Tool calling"}
    if "LLM API" in present:
        excluded.add("LLM")
    if "CSS-in-JS" in present:
        excluded.add("CSS")
    if "TypeScript" in present:
        excluded.add("JavaScript")
    if re.search(r"\b(?:ai|ml|llm)\b", vacancy.title, re.I):
        excluded.update({"Grok", "Gemini", "OpenRouter", "Anthropic"})
    if re.search(r"\bpython\b", vacancy.title, re.I):
        excluded.update({"Kubernetes", "Docker", "AWS", "Azure", "GCP"})
    return [DISPLAY.get(t.term, t.term) for t in terms if t.skill not in excluded][:3]


def summary(profile: Profile, vacancy: JobInput, experience: list[Block]) -> str:
    role = target_role(vacancy, profile)
    lower = role.casefold()
    tools = [t for t in _summary_tools(vacancy) if t.casefold() not in lower]
    tenure = re.search(r"\b(\d+(?:[.,]\d+)?\+?)\s+years?\s+(?:in|of)\s+software", profile.resume_text[:800], re.I)
    amount = tenure[1] if tenure else f"{profile.years_experience:g}" if profile.years_experience else ""
    qualification = f" with {amount} {'year' if amount == '1' else 'years'} in software engineering" if amount else ""
    items = [b.text for b in experience if b.kind in {"text", "bullet"}]
    # Synthesize cross-project context, leaving the specific result and mechanism in the bullet.
    if re.search(r"\b(?:ai|ml|llm)\b|machine learning", lower):
        domains = [(r"support assistant|tickets?", "customer support"), (r"generation jobs|provider callbacks", "content generation"),
                   (r"mapping|imports?", "data imports"),
                   (r"\bOCR\b|documents?|receipts", "document processing"), (r"shipments?", "shipment tracking"),
                   (r"retriev|search", "search")]
        work = "AI systems"
    elif re.search(r"front|\bui\b", lower):
        domains = [(r"dashboard|CRM", "CRM dashboards"), (r"song|lyrics", "a music editor"),
                   (r"checkout|signup", "checkout flows"), (r"logistics|shipments", "logistics reporting"),
                   (r"catalog", "product catalogs"), (r"forms?", "data entry"), (r"localized|multilingual", "multilingual sites")]
        work = "web interfaces"
    else:
        domains = [(r"payments?|Stripe", "payments"), (r"jobs?|callbacks?", "background processing"),
                   (r"imports?", "data imports"), (r"CRM", "CRM reporting"), (r"search", "catalog search"),
                   (r"logistics|shipments", "logistics"), (r"reporting", "reporting")]
        work = "web applications" if "full" in lower else "service APIs"
    contexts: list[str] = []
    for pattern, name in sorted(domains, key=lambda row: not re.search(row[0], vacancy.description, re.I)):
        if any(re.search(pattern, text, re.I) for text in items) and not any(name in c for c in contexts):
            contexts.append(name)
    subject = _join(contexts[:2])
    if work == "web interfaces" and subject and "data entry" not in contexts[:2]:
        work = subject
    elif subject:
        work += " for " + subject
    if "full" in lower and "React" in tools and "Python" in role and set(tools) <= {"React","TypeScript","JavaScript"}:
        sentence = "Built " + work + " with Python services and " + _join(tools) + " interfaces."
    else:
        sentence = f"Built {work}" + (" using " + _join(tools) if tools else "") + "."
    return clean(f"{role}{qualification}. {sentence}")


def _unique_sentences(text: str, seen: set[str]) -> str:
    kept = []
    for part in sentences(text):
        key = re.sub(r"[^\w%+#.]+", " ", part.casefold()).strip(" .")
        if key and key not in seen:
            kept.append(part)
            seen.add(key)
    return " ".join(kept)


def _active_opening(text: str) -> str:
    """Describe the specific action where a sequence of 'Built' bullets hides it."""
    substitutions = (
        (r"^Built (?:an? )?OCR workflow to match (.+?) to (.+?)\.", r"Matched \1 to \2 using OCR."),
        (r"^Built (multilingual )?catalog search for ", r"Implemented \1catalog search for "),
        (r"^Built (.+? reporting APIs) with ", r"Developed \1 with "),
        (r"^Built shared (.+? components) and documented them in ", r"Created reusable \1 and documented them in "),
        (r"^Built (.+? reporting interfaces) in ", r"Developed \1 in "),
        (r"^Built a sales assistant that converts ", r"Developed a sales assistant that converts "),
    )
    for pattern, replacement in substitutions:
        if re.search(pattern, text):
            return re.sub(pattern, replacement, text, count=1)
    return text


def refine(blocks: list[Block], profile: Profile, vacancy: JobInput) -> list[Block]:
    sections: dict[str, list[Block]] = {}
    header: list[Block] = []
    current = ""
    for block in blocks:
        if block.kind == "heading":
            current = block.text
            sections[current] = []
        else:
            value = block.text.translate(str.maketrans("—–‑", "---"))
            (sections[current] if current else header).append(Block(block.kind, value))
    employment: list[Block] = []
    for group in experience_groups(sections.get("Experience", [])):
        seen: set[str] = set()
        for block in group:
            if block.kind not in {"text", "bullet"}:
                employment.append(block)
                continue
            text = _unique_sentences(concise(block.text, vacancy), seen)
            if text or not block.text:
                employment.append(Block("bullet", text))
    covered = complete_experience({i: b.text for i, b in enumerate(employment) if b.kind == "bullet"}, vacancy)
    employment = [Block(b.kind, covered.get(i, b.text).lstrip(". ")) for i, b in enumerate(employment)]
    ordered: list[Block] = []
    for group in experience_groups(employment):
        ordered.extend(b for b in group if b.kind != "bullet")
        details = sorted((b for b in group if b.kind == "bullet"), key=lambda b: -relevance(b.text, vacancy))
        for detail in details:
            chunk = ""
            for part in sentences(_active_opening(detail.text)):
                if chunk and len((chunk + " " + part).split()) > 48:
                    ordered.append(Block("bullet", chunk))
                    chunk = ""
                chunk = (chunk + " " + part).strip()
            if chunk:
                ordered.append(Block("bullet", chunk))
    sections["Experience"] = ordered
    sections["Summary"] = [Block("text", summary(profile, vacancy, ordered))]
    skills = grouped_skills(profile, vacancy, "\n".join(b.text for b in ordered if b.kind == "bullet"))
    if skills:
        sections["Technical Skills"] = [Block("text", line) for line in skills]
    headline = Block("role", target_role(vacancy, profile))
    header = [b for b in header if b.kind != "role"]
    header.insert(int(bool(header and header[0].kind == "name")), headline)
    result = header
    for section in ["Summary", "Experience", "Technical Skills", "Education", "Languages"]:
        if sections.get(section):
            result.extend([Block("heading", section), *sections[section]])
    return result


def scorecard(blocks: list[Block], vacancy: JobInput, content: bytes) -> dict[str, Any]:
    sections: dict[str, list[str]] = {}
    current = ""
    for block in blocks:
        if block.kind == "heading":
            current = block.text
            sections[current] = []
        elif current and block.kind in {"text", "bullet"}:
            sections[current].append(block.text)
    details = sections.get("Experience", [])
    experience = "\n".join(details)
    skill_rows = sections.get("Technical Skills", [])
    skills = "\n".join(skill_rows)
    overview = " ".join(sections.get("Summary", []))
    terms = role_terms(vacancy)
    body = ([overview] if overview else []) + details
    pages = PdfReader(BytesIO(content)).pages
    extracted = [" ".join(page.extract_text().split()) for page in pages]
    pdf_text = " ".join(extracted)
    coverage = sum(term_present(t, experience) and term_present(t, skills) for t in terms)
    total = len(terms)
    word_count = sum(len(b.text.split()) for b in blocks)
    measured = sum(bool(MEASURE.search(text)) and "workflow controls:" not in text for text in set(details))
    concrete = sum(bool(ACTION.match(text)) and len(text.split()) >= 7 for text in details)
    mechanisms = sum(bool(MECHANISM.search(text)) for text in details)
    outcomes = sum(bool(MEASURE.search(text) or OUTCOME.search(text)) and "workflow controls:" not in text
                   for text in set(details))
    long = sum(len(text.split()) > 52 for text in details)
    bad_english = sum(bool(HEDGE.search(text) or re.search(
        r"[—–‑А-Яа-яЁё]|\s+[,.]|\b(\w+)\s+\1\b|\b(?:with|using|for|and|the|to)\s*\.", text, re.I)) for text in body)
    boiler = sum(bool(FILLER.search(text) or GENERIC.search(text) or "workflow controls:" in text) for text in body)
    parts = [p.casefold() for text in body for p in sentences(text)]
    duplicates = len(parts) - len(set(parts))
    stuffed = sum(any(sum(term_present(t, part) for t in terms if t.skill not in {"CSS", "LLM"}) > 5
                      for part in sentences(text)) for text in details)
    copied = sum(copied_from_vacancy(text, vacancy) for text in details)
    technical_errors = sum(technical_error(text) for text in details)
    role = target_role(vacancy, Profile())
    headline = next((b.text for b in blocks if b.kind == "role"), "")
    role_fit = role in overview and headline == role
    primary = _summary_tools(vacancy)
    primary_fit = all(label.casefold() in overview.casefold() for label in primary[:2])
    skills_grouped = bool(skills) and (len(skill_rows) == 1 and len(skills.split(",")) <= 9 or
                                      all(" | " in row for row in skill_rows))
    headings = ["Summary", "Experience", "Technical Skills"]
    positions = [pdf_text.find(name) for name in headings]
    standard = positions == sorted(positions) and all(i >= 0 for i in positions)
    selectable = bool(extracted) and all(extracted)
    extracted_count = sum(term_present(t, pdf_text) for t in terms)
    employers = sum(b.kind == "subheading" for b in blocks)
    # A sparse role can have no named tools. In that case evaluate the task match directly.
    fit = coverage / total if total else float(bool(details and VacancyFocus(vacancy).score(experience)))
    fit_score = 6 * fit + 2 * role_fit + primary_fit + skills_grouped
    ats_score = 4 * selectable + 3 * standard + 3 * (extracted_count / total if total else bool(skills))
    technical = min(4, concrete) + min(3, mechanisms) + min(2, measured) + int(outcomes > 0)
    persuasive = 2 * bool(overview and headline) + 2 * bool(employers) + min(3, concrete) + min(3, outcomes)
    structure = 4 * (1 <= len(pages) <= 2 and word_count <= 850) + 3 * standard + 2 * skills_grouped + bool(details)
    criteria: list[dict[str, Any]] = []

    def add(key: str, label: str, score: float, note: str) -> None:
        criteria.append({"key": key, "label": label, "score": round(max(0., min(10., score)), 1), "details": note})

    add("vacancy_fit", "Соответствие вакансии", fit_score,
        f"Терминов вакансии в опыте и навыках: {coverage}/{total}. Заголовок и Summary под роль: {'да' if role_fit else 'нет'}.")
    add("ats", "ATS-совместимость", ats_score,
        f"Текст извлекается из PDF: {'да' if selectable else 'нет'}. Терминов в PDF: {extracted_count}/{total}.")
    add("technical", "Техническая конкретика", technical - 3 * technical_errors,
        f"Действий: {concrete}. Описаний реализации: {mechanisms}. Числовых результатов: {measured}. Технических противоречий: {technical_errors}.")
    add("english", "Естественность английского", (10 if details else 0) - bad_english * 2 - long * .5,
        f"Проверены пунктуация, повторы слов и уверенность формулировок. Замечаний: {bad_english}.")
    add("persuasion", "Убедительность для рекрутера и технического руководителя", persuasive - copied - technical_errors,
        f"Работодателей: {employers}. Примеров с эффектом для пользователя, команды или системы: {outcomes}.")
    add("originality", "Отсутствие шаблонных фраз и повторов", (10 if details else 0) - boiler - duplicates - stuffed - copied * 2,
        f"Шаблонов: {boiler}. Повторов: {duplicates}. Перегруженных пунктов: {stuffed}. Совпадений с текстом вакансии: {copied}.")
    add("structure", "Читаемость и структура", structure - long * .5,
        f"Страниц: {len(pages)}. Слов: {word_count}. Длинных пунктов: {long}.")
    return {"version": VERSION, "method": "Editorial heuristics on CV text and PDF, not an employer ATS decision",
            "criteria": criteria, "minimum": min(float(row["score"]) for row in criteria), "pages": len(pages),
            "words": word_count, "target": 9, "role_terms": total, "covered_role_terms": coverage}


def finish(blocks: list[Block], report: dict[str,Any], profile: Profile, vacancy: JobInput) -> tuple[list[Block],dict,bytes]:
    from .cv_pdf import render_pdf
    blocks=list(blocks)
    content=render_pdf(blocks)
    def pages(data: bytes) -> int:
        return len(PdfReader(BytesIO(data)).pages)
    compact=False
    rendered = PdfReader(BytesIO(content)).pages
    if len(rendered)>2 or (len(rendered)==2 and len(rendered[-1].extract_text().split()) < 95):
        candidate = render_pdf(blocks, compact=True)
        if pages(candidate) < len(rendered) or len(rendered)>2:
            compact=True
            content=candidate
    trimmed=0
    while pages(content)>2:
        section="";groups: list[list[int]]=[]
        for i,block in enumerate(blocks):
            if block.kind=="heading":section=block.text
            elif section=="Experience":
                if block.kind=="subheading" or not groups:groups.append([])
                if block.kind in {"text","bullet"}:groups[-1].append(i)
        candidates=[i for group in groups if len(group)>1 for i in group]
        if not candidates:break
        remove=min(candidates,key=lambda i:(relevance(blocks[i].text,vacancy),-len(blocks[i].text)))
        blocks=blocks[:remove]+blocks[remove+1:]
        trimmed+=1
        blocks=refine(blocks,profile,vacancy)
        content=render_pdf(blocks,compact=compact)
        if trimmed>=30:break
    report={**report,"words":len(" ".join(b.text for b in blocks).split()),"layout_trimmed":trimmed,
            "quality":scorecard(blocks,vacancy,content),"compact_layout":compact}
    return blocks,report,content
