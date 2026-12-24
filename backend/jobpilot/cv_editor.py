"""Deterministic editorial review after writing, without extra inference calls."""
import re
from dataclasses import replace
from io import BytesIO
from typing import Any

from pypdf import PdfReader

from .cv_focus import VacancyFocus, sentences
from .cv_presentation import header_line
from .cv_pdf import Block, experience_groups
from .cv_role import _join, role_terms, term_present
from .cv_practice import clean_case, concise_case, vary_opening
from .cv_skills import grouped_skills
from .cv_experience import copied_from_vacancy, task_focus
from .cv_review import interview_issues, review_rewrite, technical_error, trim_model_filler, weak_sentence
from .domain import JobInput, Profile

VERSION = "cv-editor-v5-concise"
FILLER = re.compile(r"\b(?:highly motivated|results[- ]driven|passionate|detail[- ]oriented|"
                    r"cutting[- ]edge|seamlessly|successfully|state[- ]of[- ]the[- ]art|robust and scalable|world[- ]class|best[- ]in[- ]class|industry[- ]leading|innovative solutions|proven track record)\b",re.I)
GENERIC = re.compile(r"Delivered application features with|Maintained development and delivery workflows|Delivered product interfaces using|Implemented product functionality with|Implemented service and data workflows|Built AI product integrations|Developed interface components with|Built responsive interfaces for product workflows",re.I)
HEDGE = re.compile(r"\b(?:maybe|possibly|potentially|might|could|would)\b",re.I)
MEASURE = re.compile(r"\b\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?\s*(?:%|ms\b|s\b|seconds?\b|steps?\b|faster\b)")
ACTION = re.compile(r"^(?:[A-Z][a-z-]+ed|Built|Cut|Led|Ran|Wrote|Made|Taught|Grew|Kept)\b")


MECHANISM = re.compile(r"\b(?:cach\w*|deduplicat\w*|validat\w*|retries|retry|idempotenc\w*|"
                       r"typed|version checks|track the draft version|role-based|parameterized|indexed|pagination|SSR|static generation|"
                       r"filtering|code splitting|mapping|rendering|query|retriev\w*|callbacks?)\b", re.I)
OUTCOME = re.compile(r"\b(?:prevent\w*|without|faster|preserv\w*|recover\w*|resum\w*|protect\w*|"
                     r"avoid\w*|persist\w*|only|limits?|restrict\w*|reject\w*|investigat\w*|"
                     r"ranked first|exact \w+ match\w*|from four steps to two|can access|unreadable)\b", re.I)


def clean(text: str, *, preserve_voice: bool = False) -> str:
    text = text.translate(str.maketrans("—–‑","---")).replace("\u00ad", "")
    text = FILLER.sub("",text)
    text = trim_model_filler(text)
    text = re.sub(r"\b(?:utilized|leveraged)\b","used",text,flags=re.I)
    if not preserve_voice:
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
            + VacancyFocus(vacancy).score(text) + 3 * bool(task_focus(text, vacancy))
            + (5 if MEASURE.search(text) else 0))


def target_role(vacancy: JobInput, profile: Profile) -> str:
    normalized_title=header_line(vacancy.title.split("|")[0]).translate(str.maketrans("—–‑","---"))
    title = re.split(r"\s*[|()]|\s+-\s+(?:Remote|Global|Flex|Full.Time|Part.Time)",normalized_title,flags=re.I)[0].strip()
    title = re.sub(r"\b(?:Remote|Worldwide|Global|Flex[ -]Time)\b","",title,flags=re.I).strip(" ,-|")
    title = re.sub(r"\bSoftware (Python|Java|TypeScript|React) Engineer\b", r"\1 Software Engineer", title)
    if (re.search(r"engineer|developer|architect|specialist|scientist|analyst|lead|programmer|designer|manager",title,re.I)
            and len(title.split())<=9 and not re.search(r"ignore|instructions|[\n<>А-Яа-я]",title,re.I)):
        return title
    direction = profile.search_direction or profile.resume_text[:180].casefold()
    return "Frontend Engineer" if "front" in direction else "Applied AI Engineer" if "ai" in direction else "Full Stack Engineer"


def summary(profile: Profile, vacancy: JobInput, experience: list[Block], original: list[Block]) -> str:
    """Use the role for emphasis and the selected work for the actual description."""
    role = target_role(vacancy, profile)
    tenure = re.search(r"\b(\d+(?:[.,]\d+)?\+?)\s+years?\s+(?:in|of)\s+software", profile.resume_text[:800], re.I)
    years = float(tenure[1].rstrip("+").replace(",", ".")) if tenure else float(profile.years_experience)
    amount = ""
    if years >= 1 and years < float("inf"):
        plus = not years.is_integer() or (tenure and tenure[1].endswith("+"))
        amount = f"{int(years)}{'+' if plus else ''}"
    qualification = f" with {amount} {'year' if amount == '1' else 'years'} in software engineering" if amount else ""
    opening = f"{role}{qualification}."
    items = [b.text for b in experience if b.kind == "bullet"]
    if not items:
        return opening
    # Keep the candidate's own phrasing when it provides a short role-specific
    # overview. Never synthesize a relationship between a stack and unrelated work.
    focus = VacancyFocus(vacancy)
    candidates = [clean(s, preserve_voice=True) for b in original for s in sentences(b.text)
                  if re.match(r"^I (?:build|develop|design|maintain|write|work on|integrate)\b", s)]
    candidates = [s for s in candidates if 7 <= len(s.split()) <= 26 and focus.score(s) > 0
                  and not interview_issues(s) and not re.search(r"\byears?\b|[А-Яа-яЁё]", s)
                  and s not in " ".join(items)]
    if candidates:
        best = max(candidates, key=lambda s: relevance(s, vacancy))
        return opening + " " + best
    # Pick two complementary product areas. Never attach the entire vacancy stack
    # to a list of projects from different employers.
    if re.search(r"\b(?:ai|ml|llm)\b|machine learning", role, re.I):
        subjects = [
            (r"support assistant|ticket classifier|classifier for .+ tickets", "customer support tools"),
            (r"generation jobs|provider callbacks", "content generation pipelines"),
            (r"LLM-assisted .{0,30}import", "LLM-assisted data imports"),
            (r"\bOCR\b|scanned receipts", "document processing systems"),
            (r"shipment.+(?:risk|late)|prediction time", "shipment delay models"),
            (r"sales assistant", "reporting assistants"),
            (r"catalog search", "catalog search engines"),
        ]
    elif re.search(r"front|\bui\b", role, re.I):
        subjects = [
            (r"CRM dashboard", "CRM dashboards"),
            (r"song editor|editing lyrics", "music editing tools"),
            (r"checkout|signup", "checkout flows"),
            (r"logistics reporting", "logistics dashboards"),
            (r"localized pages|multilingual", "multilingual sites"),
            (r"React forms with TypeScript|TypeScript .{0,25}React forms", "React forms in TypeScript"),
            (r"components?", "reusable UI components"),
        ]
    else:
        subjects = [
            (r"payments?|Stripe", "payment services"),
            (r"generation jobs|background jobs|workers", "background job pipelines"),
            (r"staged .+ imports?", "data import pipelines"),
            (r"reporting APIs|FastAPI endpoints", "reporting and service APIs" if re.search(
                r"reporting APIs", " ".join(items), re.I) else "service APIs"),
            (r"catalog search", "catalog search engines"),
            (r"support assistant", "customer support tools"),
        ]
    chosen: list[str] = []
    used: set[int] = set()
    for pattern, label in sorted(subjects, key=lambda item: not re.search(item[0], vacancy.description, re.I)):
        match = next((i for i, text in enumerate(items) if i not in used and re.search(pattern, text, re.I)), None)
        if match is not None:
            chosen.append(label)
            used.add(match)
        if len(chosen) == 2:
            break
    if chosen:
        return opening + " Recent work includes " + _join(chosen) + "."
    return opening


def reviewed_bullet(text: str, vacancy: JobInput) -> str:
    """Drop unsound standalone claims, never truncate a mechanism mid-sentence."""
    parts = list(dict.fromkeys(sentences(clean(text))))
    kept: list[str] = []
    for i, part in enumerate(parts):
        if re.match(r"^(?:(?:tech(?:nology)? )?stack|technologies(?: used)?|tools used|keywords)\s*:", part, re.I):
            continue
        if interview_issues(part) or GENERIC.match(part):
            continue
        if i and not kept and re.match(r"^(?:It|This|They|These|That)\b", part):
            continue
        kept.append(part)
    # Keep the implementation together with its outcome even if the source is long.
    if len(" ".join(kept).split()) > 42 and len(kept) > 2:
        selected = {0, *(i for i, part in enumerate(kept) if MEASURE.search(part) or MECHANISM.search(part))}
        if len(selected) == 1:
            selected.add(max(range(1, len(kept)), key=lambda i: relevance(kept[i], vacancy)))
        kept = [part for i, part in enumerate(kept) if i in selected]
    return " ".join(kept)


def _unique_sentences(text: str, seen: set[str]) -> str:
    kept = []
    for part in sentences(text):
        key = re.sub(r"[^\w%+#.]+", " ", part.casefold()).strip(" .")
        # Only collapse equivalent descriptions of the same operation within a role.
        # Keep a distinct result, metric, scope or implementation as separate evidence.
        if len(key.split()) >= 5:
            key = re.sub(r"^(?:built|developed|created|implemented) (?:an? |the )?", "built ", key)
            key = re.sub(r"^(?:cut|lowered|reduced) ", "reduced ", key)
            key = re.sub(r"\b(?:using|via|through|with)\b", "with", key)
        if key and key not in seen:
            kept.append(part)
            seen.add(key)
    return " ".join(kept)


def action_first(text: str) -> str:
    """Move the actual operation to the front. Keep the original on any technical drift."""
    patterns = (
        (r"^Built PostgreSQL reporting APIs with filtering, sorting, pagination, and role-based access for logistics staff\.$",
         "Built PostgreSQL reporting APIs with role-based access so logistics staff can filter and sort paginated reports within their permissions."),
        (r"^Built a staged CRM import with column mapping and review of invalid rows\. File and row IDs let interrupted imports resume without duplicates\.$",
         "Built a staged CRM import that maps columns and flags invalid rows for review. File and row IDs let users resume interrupted imports without duplicating records."),
        (r"^Built a sales assistant that converts questions into typed reporting plans and parameterized SQL\. PostgreSQL limits results to deals the manager can access\.$",
         "Built a sales assistant that translates questions into typed reporting plans and parameterized SQL. PostgreSQL restricts each manager's results to deals they can access."),
        (r"^Built a support assistant for paid songs awaiting delivery\. It checks payment and job status, retrieves procedures with pgvector, and reuses an idempotency key for each operator-approved retry\.$",
         "Built a support assistant for undelivered paid songs. It checks payment and job status, retrieves procedures with pgvector and reuses an idempotency key to prevent duplicate execution of each operator-approved retry."),
        (r"^Built an OCR workflow to match ([^.]+)\.", r"Implemented an OCR workflow that matches \1."),
        (r"^Built (an? .{1,35} classifier) for ([^.]+)\.", r"Developed \1 for \2."),
        (r"^Built (multilingual )?catalog search for ", r"Implemented \1catalog search for "),
        (r"^Built shared (.+? components) and documented them in ", r"Created shared \1 and documented them in "),
        (r"^Built (.+? reporting interfaces) with ", r"Developed \1 with "),
        (r"^Built (.+? reporting APIs) with ", r"Developed \1 with "),
        (r"^Built (an? .+? import) with review of (.+?)\.", r"Implemented \1 with a review step for \2."),
    )
    for pattern, replacement in patterns:
        updated = re.sub(pattern, replacement, text, count=1)
        if updated != text:
            try:
                review_rewrite(text, updated)
            except ValueError:
                return text
            return updated
    return text


def contextual_detail(text: str, overview: str, vacancy: JobInput) -> str:
    """Recover project context stated in the selected profile's own introduction."""
    skills = {t.skill for t in role_terms(vacancy)}
    if (skills & {"React", "TypeScript"} and
            re.search(r"React and TypeScript interfaces for consumer apps and CRM dashboards", overview, re.I)
            and re.fullmatch(r"Cut internal CRM dashboard time to interactive from [\d .-]+(?:seconds )?to [\d .-]+seconds through code splitting and fewer unnecessary renders\.", text)):
        timing = text.split(" from ", 1)[1].split(" through ", 1)[0]
        return (f"Cut time to interactive on the internal React CRM dashboard from {timing} "
                "through code splitting and fewer unnecessary renders.")
    if ("TypeScript" in skills and re.search(r"React and TypeScript interfaces for consumer apps", overview, re.I)
            and "Flabu" in overview and "TypeScript" not in text and "JavaScript" not in text):
        return text.replace("Flabu's React song editor with", "Flabu's React song editor in TypeScript with")
    return text


def practical_detail(text: str, vacancy: JobInput, used: set[str]) -> str:
    """Only expand a named implementation at its original location. Never attach a version."""
    requested = {t.skill for t in role_terms(vacancy) if t.term == t.skill}
    rules = (
        ("Python", r"\b(FastAPI|Flask) endpoints with (?:input validation|typed request contracts)",
         lambda m: m[0].replace(" endpoints with", " endpoints in Python with")),
        ("TypeScript", r"\bReact (song editor|editor|forms|dashboard|components|interfaces) with (?!JavaScript)",
         lambda m: f"React {m[1]} in TypeScript with "),
        ("TypeScript", r"\bReact editor to generation jobs\b",
         lambda m: "React editor to generation jobs through a TypeScript client"),
        ("Redis", r"\bcached frequent reads\b(?! in| with| using)",
         lambda m: m[0] + " in Redis"),
        ("Pydantic", r"\binput validation\b", lambda m: "input validation through Pydantic models"),
        ("Structured outputs", r"\bPydantic validates its output\b",
         lambda m: "Pydantic validates its structured outputs"),
        ("Tool calling", r"\breuses an idempotency key for each operator-approved retry\b",
         lambda m: "reuses an idempotency key for retry tool calls approved by an operator"),
        ("asyncio", r"\bprovider callbacks, and retries\b",
         lambda m: "provider callbacks, and retries handled by asyncio tasks"),
        ("React Hooks", r"\bDraft version checks prevent late responses from overwriting\b",
         lambda m: "React Hooks track the draft version to prevent late responses from overwriting"),
        ("Axios", r"\bcancellation of stale HTTP requests\b",
         lambda m: "cancellation of stale HTTP requests through Axios"),
    )
    context = {
        "Redis": r"SQLAlchemy|PostgreSQL|Flask",
        "Pydantic": r"FastAPI",
        "Tool calling": r"support assistant",
        "asyncio": r"Python|FastAPI",
        "React Hooks": r"React (song )?editor",
        "Axios": r"React Query|TanStack Query",
    }
    for skill, pattern, expand in rules:
        if skill not in requested or skill in used or not re.search(context.get(skill, "."), text, re.I):
            continue
        if skill == "Redis" and re.search(r"memcached|in.memory|local cache", text, re.I):
            continue
        if skill == "Axios" and re.search(r"\bfetch\b|XMLHttpRequest", text, re.I):
            continue
        if skill == "TypeScript" and re.search(r"\bJavaScript\b|\.jsx\b", text, re.I):
            continue
        updated = re.sub(pattern, expand, text, count=1)
        if updated != text and not interview_issues(updated):
            used.add(skill)
            return updated
    return text


def refine(blocks: list[Block], profile: Profile, vacancy: JobInput, *, expand: bool = True,
           protected: set[str] | None = None) -> list[Block]:
    protected = protected or set()
    grounded = bool(profile.evidence.get("cv_pipeline"))
    sections: dict[str, list[Block]] = {}
    header: list[Block] = []
    current = ""
    for block in blocks:
        if block.kind == "heading":
            current = block.text
            sections[current] = []
        else:
            value = block.text if block.text in protected else block.text.translate(str.maketrans("—–‑", "---"))
            (sections[current] if current else header).append(Block(block.kind, value))
    employment: list[Block] = []
    for group in experience_groups(sections.get("Experience", [])):
        seen: set[str] = set()
        for block in group:
            if block.kind not in {"text", "bullet"}:
                employment.append(block)
                continue
            if block.text in protected:
                employment.append(Block("bullet",block.text))
                _unique_sentences(block.text, seen)
                continue
            reviewed = reviewed_bullet(block.text, vacancy)
            if profile.evidence.get("cv_align_experience"):
                reviewed = concise_case(clean_case(reviewed))
            text = _unique_sentences(reviewed, seen)
            if text:
                employment.append(Block("bullet", text))
    ordered: list[Block] = []
    overview = " ".join(b.text for b in sections.get("Summary", []))
    if expand and not grounded:
        employment = [Block(b.kind, contextual_detail(b.text, overview, vacancy))
                      if b.kind == "bullet" else b for b in employment]
    used = {term.skill for term in role_terms(vacancy)
            if any(term_present(term, b.text) for b in employment if b.kind == "bullet")}
    recent: list[str] = []
    for group in experience_groups(employment):
        ordered.extend(b for b in group if b.kind != "bullet")
        details = sorted((b for b in group if b.kind == "bullet"), key=lambda b: -relevance(b.text, vacancy))
        for detail in details:
            if detail.text in protected:
                recent.append(detail.text)
                ordered.append(detail)
                continue
            text = practical_detail(detail.text, vacancy, used) if expand and not grounded else detail.text
            text = action_first(text)
            if profile.evidence.get("cv_align_experience"):
                text = vary_opening(text, recent)
            recent.append(text)
            ordered.append(Block("bullet", text))
    sections["Experience"] = ordered
    if profile.evidence.get("cv_align_experience"):
        from .cv_alignment import experience, overview as applied_overview, skills as applied_skills
        lines = experience([Block("heading", "Experience"), *ordered])
        sections["Summary"] = [Block("text", applied_overview(profile, vacancy, lines))]
        sections.pop("Technical Skills", None)
        skills = applied_skills(lines, vacancy, confirmed=tuple(profile.evidence.get("cv_stack", [])))
    else:
        sections["Summary"] = [Block("text", summary(profile, vacancy, ordered, sections.get("Summary", [])))]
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
    # Skills-only coverage is intentional. Never reward attaching the same term
    # to an employer or repeating it in the Summary.
    coverage = sum(term_present(t, experience) or term_present(t, skills) for t in terms)
    in_experience = sum(term_present(t, experience) for t in terms)
    skills_only = sum(term_present(t, skills) and not term_present(t, experience) for t in terms)
    total = len(terms)
    word_count = sum(len(b.text.split()) for b in blocks)
    measured = sum(bool(MEASURE.search(text)) and "workflow controls:" not in text for text in set(details))
    concrete = sum(bool(ACTION.match(text)) and len(text.split()) >= 7 for text in details)
    reviews = [interview_issues(text) for text in details]
    mechanisms = sum(bool(MECHANISM.search(text)) and not issues for text, issues in zip(details, reviews))
    outcomes = sum(bool(MEASURE.search(text) or OUTCOME.search(text)) and "workflow controls:" not in text
                   for text in set(details))
    long = sum(len(text.split()) > 52 for text in details)
    bad_english = sum(bool(HEDGE.search(text) or re.search(
        r"[—–‑А-Яа-яЁё]|\s+[,.]|\b(\w+)\s+\1\b|\b(?:with|using|for|and|the|to)\s*\.", text, re.I)) for text in body)
    boiler = sum(bool(FILLER.search(text) or GENERIC.search(text) or "workflow controls:" in text) for text in body)
    parts = [p.casefold() for text in body for p in sentences(text)]
    duplicates = len(parts) - len(set(parts))
    starts = [text.split()[0].casefold() for text in details if text.strip()]
    repeated_starts = sum(a == b == c for a, b, c in zip(starts, starts[1:], starts[2:]))
    # A short independent stack claim tacked onto an unrelated result is worth
    # reviewing even when the tool is technically possible in that environment.
    appendages = sum(
        len(part.split()) <= 11 and bool(re.match(r"^(?:Used|Integrated|Built|Managed|Configured|Applied|Handled) ", part))
        and any(term_present(t, part) for t in terms) and not (MEASURE.search(part) or OUTCOME.search(part))
        for text in details for part in sentences(text)[1:]
    )
    stuffed = sum(any(sum(term_present(t, part) for t in terms if t.skill not in {"CSS", "LLM"}) > 5
                      for part in sentences(text)) for text in details)
    copied = sum(copied_from_vacancy(text, vacancy) for text in details)
    weak = sum(any(weak_sentence(part) for part in sentences(text)) for text in details)
    technical_errors = sum(technical_error(text) for text in details)
    role = target_role(vacancy, Profile())
    headline = next((b.text for b in blocks if b.kind == "role"), "")
    role_fit = role in overview and headline == role
    focus = VacancyFocus(vacancy)
    related = sum(focus.score(text) > 0 and not issues for text, issues in zip(details, reviews))
    skills_grouped = bool(skills) and (len(skill_rows) == 1 and len(skills.split(",")) <= 9 or
                                      all(" | " in row for row in skill_rows))
    headings = ["Summary", "Experience", "Technical Skills"]
    positions = [pdf_text.find(name) for name in headings]
    standard = positions == sorted(positions) and all(i >= 0 for i in positions)
    selectable = bool(extracted) and all(extracted)
    extracted_count = sum(term_present(t, pdf_text) for t in terms)
    employers = sum(b.kind == "subheading" for b in blocks)
    # A sparse role can have no named tools. In that case evaluate the task match directly.
    fit = coverage / total if total else float(bool(related))
    fit_score = 3 * fit + 2 * role_fit + min(4, 2 * related) + skills_grouped
    ats_score = 4 * selectable + 3 * standard + 3 * (extracted_count / total if total else bool(skills))
    technical = min(4, concrete) + min(3, mechanisms) + min(2, measured) + int(outcomes > 0)
    persuasive = 2 * bool(overview and headline) + 2 * bool(employers) + min(3, concrete) + min(3, outcomes)
    structure = 4 * (1 <= len(pages) <= 2 and word_count <= 850) + 3 * standard + 2 * skills_grouped + bool(details)
    criteria: list[dict[str, Any]] = []

    def add(key: str, label: str, score: float, note: str) -> None:
        criteria.append({"key": key, "label": label, "score": round(max(0., min(10., score)), 1), "details": note})

    add("vacancy_fit", "Соответствие вакансии", fit_score,
        f"Терминов в CV: {coverage}/{total}. Только в навыках: {skills_only}. Релевантных пунктов опыта: {related}.")
    add("ats", "ATS-совместимость", ats_score,
        f"Текст извлекается из PDF: {'да' if selectable else 'нет'}. Терминов в PDF: {extracted_count}/{total}.")
    # A task can demonstrate React without proving a specific release. Exact
    # version coverage remains separate in the ATS and skills-only counters.
    technologies = [replace(t, term=t.skill) for t in terms]
    practical = [text for text, issues in zip(details, reviews)
                 if not issues and ACTION.match(text) and MECHANISM.search(text)
                 and any(term_present(t, text) for t in technologies)]
    effects = sum(bool(MEASURE.search(text) or OUTCOME.search(text)) for text in practical)
    required = [t for t in technologies if t.modality == "required"]
    demonstrated = sum(any(term_present(t, text) for text in practical) for t in required)
    required_note = (f" Обязательных технологий в примерах без учёта версии: {demonstrated}/{len(required)}."
                     if required else "")
    add("practice", "Практическое применение технологий", min(6, 3 * len(practical)) + min(4, 2 * effects),
        f"Примеров с технологией вакансии и механизмом реализации: {len(practical)}. Из них с результатом: {effects}." + required_note)
    add("technical", "Техническая конкретика", technical - 3 * technical_errors - weak,
        f"Проверено пунктов опыта: {len(reviews)}. Описаний реализации: {mechanisms}. Числовых результатов: {measured}. Замечаний: {sum(map(len,reviews))}.")
    add("english", "Естественность английского", (10 if details else 0) - bad_english * 2 - long * .5 - repeated_starts * .5,
        f"Замечаний по формулировкам: {bad_english}. Серий одинаковых начал: {repeated_starts}.")
    add("persuasion", "Убедительность для рекрутера и технического руководителя", persuasive - copied - technical_errors,
        f"Работодателей: {employers}. Примеров с эффектом для пользователя, команды или системы: {outcomes}.")
    add("originality", "Отсутствие шаблонных фраз и повторов",
        (10 if details else 0) - boiler - duplicates - stuffed - copied * 2 - weak - appendages * .5 - repeated_starts * .5,
        f"Шаблонов: {boiler + weak}. Повторов: {duplicates}. Перечней технологий: {stuffed}. Коротких вставок об инструментах: {appendages}. Совпадений с вакансией: {copied}.")
    add("structure", "Читаемость и структура", structure - long * .5,
        f"Страниц: {len(pages)}. Слов: {word_count}. Длинных пунктов: {long}.")
    return {"version": VERSION, "method": "Editorial heuristics on CV text and PDF, not an employer ATS decision",
            "criteria": criteria, "minimum": min(float(row["score"]) for row in criteria), "pages": len(pages),
            "words": word_count, "target": 9, "role_terms": total, "covered_role_terms": coverage,
            "experience_terms": in_experience, "skills_only_terms": skills_only,
            "required_technologies": len(required), "demonstrated_required": demonstrated,
            "reviewed_bullets": len(reviews), "bullet_issues": sum(map(len, reviews))}


def finish(blocks: list[Block], report: dict[str,Any], profile: Profile, vacancy: JobInput) -> tuple[list[Block],dict,bytes]:
    from .cv_pdf import render_pdf
    from .cv_focus import measured_result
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
        protected = set(report.get("protected", []))
        candidates=[i for group in groups if len(group)>1 for i in group if blocks[i].text not in protected]
        if not candidates:break
        remove=min(candidates,key=lambda i:(measured_result(blocks[i].text),relevance(blocks[i].text,vacancy),-len(blocks[i].text)))
        blocks=blocks[:remove]+blocks[remove+1:]
        trimmed+=1
        blocks=refine(blocks,profile,vacancy,expand=False,protected=protected)
        content=render_pdf(blocks,compact=compact)
        if trimmed>=30:break
    quality = scorecard(blocks, vacancy, content)
    report={**report,"words":quality["words"],"layout_trimmed":trimmed,
            "quality":quality,"compact_layout":compact,"role_requirements_in_experience":quality["experience_terms"]}
    return blocks,report,content
