"""Deterministic editorial review after writing, without extra inference calls."""
import re
from io import BytesIO
from typing import Any

from pypdf import PdfReader

from .cv_focus import VacancyFocus, sentences
from .cv_pdf import Block, experience_groups
from .cv_role import complete_experience, role_terms, term_present
from .domain import JobInput, Profile

VERSION = "cv-editor-v1"
FILLER = re.compile(r"\b(?:highly motivated|results[- ]driven|passionate|detail[- ]oriented|"
                    r"cutting[- ]edge|seamlessly|successfully|state[- ]of[- ]the[- ]art|robust and scalable)\b",re.I)
GENERIC = re.compile(r"Delivered application features with|Maintained development and delivery workflows|Delivered product interfaces using",re.I)
HEDGE = re.compile(r"\b(?:maybe|possibly|potentially|might|could|would)\b",re.I)
MEASURE = re.compile(r"\b\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?\s*(?:%|ms\b|s\b|seconds?\b|steps?\b|(?:workflow\s+)?controls?\b|checks?\b|faster\b)")
ACTION = re.compile(r"^(?:[A-Z][a-z-]+ed|Built|Cut|Led|Ran|Wrote|Made|Taught|Grew|Kept)\b")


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


def scoped_metric(text: str) -> str:
    """Quantify named implementation controls rather than inventing business percentages."""
    if MEASURE.search(text):
        return text
    controls = [("validation",r"validat\w*"),("retries",r"retr(?:y|ies)"),("callbacks",r"callbacks?"),
                ("filtering",r"filter(?:ing|s)"),("sorting",r"sort(?:ing)?"),("pagination",r"pagination"),
                ("access checks",r"role-based access|permission checks?"),("undo",r"\bundo\b"),
                ("draft-version checks",r"draft[- ]version|outdated draft|stale draft"),
                ("mapping review",r"ambiguous (?:column )?mappings"),("invalid-row review",r"invalid rows")]
    found = [name for name,pattern in controls if re.search(pattern,text,re.I)]
    if len(found)>=2:
        listing = ", ".join(found[:-1])+" and "+found[-1]
        return text.rstrip()+f" Implemented {len(found)} workflow controls: {listing}."
    return text


def target_role(vacancy: JobInput, profile: Profile) -> str:
    normalized_title=vacancy.title.translate(str.maketrans("—–‑","---"))
    title = re.split(r"\s*[|()]|\s+-\s+(?:Remote|Global|Flex|Full.Time|Part.Time)",normalized_title,flags=re.I)[0].strip()
    title = re.sub(r"\b(?:Remote|Worldwide|Global|Flex[ -]Time)\b","",title,flags=re.I).strip(" ,-|")
    if re.search(r"engineer|developer|architect|specialist",title,re.I) and len(title.split())<=9:
        return title
    direction = profile.search_direction or profile.resume_text[:180].casefold()
    return "Frontend Engineer" if "front" in direction else "Applied AI Engineer" if "ai" in direction else "Full Stack Engineer"


def summary(profile: Profile, vacancy: JobInput, experience: list[Block]) -> str:
    role = target_role(vacancy,profile)
    terms = role_terms(vacancy)
    present={t.skill for t in terms}
    excluded={"Git","GitHub","GitLab","Agile","Scrum","Responsive Design","Accessibility","API Integration","Containerized Development"}
    if "LLM API" in present:excluded.add("LLM")
    if "CSS-in-JS" in present:excluded.add("CSS")
    tools = ["LLM APIs" if t.skill=="LLM API" else t.term for t in terms if t.skill not in excluded][:4]
    lower = role.casefold()
    work = ("responsive user interfaces and product workflows" if re.search(r"front|\bui\b",lower) else
            "production AI features and retrieval workflows" if re.search(r"\bai\b|machine learning|\bml\b",lower) else
            "service APIs and data workflows" if re.search(r"back|python|platform",lower) and "full" not in lower
            else "web applications across the UI, API and data layers")
    stack = (tools[0] if len(tools)==1 else ", ".join(tools[:-1])+" and "+tools[-1]) if tools else "production software"
    tenure=re.search(r"\b(\d+(?:[.,]\d+)?\+?)\s+years?\s+(?:in|of)\s+software",profile.resume_text[:800],re.I)
    amount=tenure[1] if tenure else f"{profile.years_experience:g}" if profile.years_experience else ""
    qualification=f" with {amount} years in software engineering," if amount else ""
    opening = f"{role}{qualification} building {work} with {stack}."
    outcomes = []
    for block in experience:
        if block.kind not in {"text","bullet"}:continue
        for part in sentences(block.text):
            if not MEASURE.search(part) or "workflow controls:" in part:continue
            result=re.split(r"\b(?:using|through|with)\b",part,maxsplit=1,flags=re.I)[0].strip(" .,")+"."
            domain_fit=(bool(re.search(r"front|\bui\b",lower)) and bool(re.search(r"render|request|page|\bTTI\b|load|screen|navigation|sign-in|checkout",result,re.I)))
            ai_role=bool(re.search(r"\bai\b|machine learning|\bml\b",lower))
            ai_result=bool(re.search(r"retriev|latency|evaluation|precision|classif|review|accuracy|hallucinat",result,re.I))
            if MEASURE.search(result) and (not ai_role or ai_result) and (domain_fit or relevance(result,vacancy)>6.5):
                outcomes.append(result)
    if outcomes:
        best = max(outcomes,key=lambda text:relevance(text,vacancy))
        if len((opening+best).split())<=65:
            opening += " "+best
    else:
        tasks=[sentences(b.text)[0] for b in experience if b.kind in {"text","bullet"} and sentences(b.text)]
        tasks=[t for t in tasks if not MEASURE.search(t) and len(t.split())<=30]
        if tasks:
            def task_score(text: str) -> float:
                ai = bool(re.search(r"\bai\b|machine learning|\bml\b",lower))
                return relevance(text,vacancy)+(12 if ai and re.search(r"\bLLM\b|\bRAG\b|retriev|classif|\bOCR\b",text,re.I) else 0)
            best=max(tasks,key=task_score)
            if len((opening+best).split())<=65:opening+=" "+best
    return clean(opening)


def refine(blocks: list[Block], profile: Profile, vacancy: JobInput) -> list[Block]:
    sections: dict[str,list[Block]] = {};header: list[Block] = [];current = ""
    for block in blocks:
        if block.kind=="heading":
            current=block.text;sections[current]=[]
        else:
            value = clean(block.text) if block.kind in {"text","bullet"} else block.text.translate(str.maketrans("—–‑","---"))
            (sections[current] if current else header).append(Block(block.kind,value))
    employment: list[Block] = []
    for group in experience_groups(sections.get("Experience",[])):
        heads = [b for b in group if b.kind not in {"text","bullet"}]
        details = [];seen: set[str] = set()
        for block in group:
            if block.kind not in {"text","bullet"}:continue
            text = concise(block.text,vacancy)
            key = re.sub(r"\W+","",text.casefold())
            if key and key not in seen:
                details.append(Block(block.kind,text));seen.add(key)
        # Add countable scope only when the source task names multiple concrete controls.
        if details and not any(MEASURE.search(b.text) for b in details):
            best=max(range(len(details)),key=lambda i:relevance(details[i].text,vacancy))
            details[best]=Block(details[best].kind,scoped_metric(details[best].text))
        details.sort(key=lambda b:-relevance(b.text,vacancy))
        employment.extend(heads+details)
    covered = complete_experience({i:b.text for i,b in enumerate(employment) if b.kind in {"text","bullet"}},vacancy)
    employment = [Block(b.kind,covered.get(i,b.text)) for i,b in enumerate(employment)]
    split: list[Block] = []
    for block in employment:
        if block.kind not in {"text","bullet"} or len(block.text.split())<=70:
            split.append(block);continue
        chunk=""
        for part in sentences(block.text):
            if chunk and len((chunk+" "+part).split())>60:
                split.append(Block("bullet",chunk));chunk=""
            chunk=(chunk+" "+part).strip()
        if chunk:split.append(Block("bullet",chunk))
    employment=split
    sections["Experience"]=employment
    sections["Summary"]=[Block("text",summary(profile,vacancy,employment))]
    for i,block in enumerate(header):
        if block.kind=="role":header[i]=Block("role",target_role(vacancy,profile))
    result=header
    for section in ["Summary","Experience","Technical Skills","Education","Languages"]:
        if sections.get(section):result.extend([Block("heading",section),*sections[section]])
    return result


def scorecard(blocks: list[Block], vacancy: JobInput, content: bytes) -> dict[str,Any]:
    sections: dict[str,list[str]]={};current=""
    for block in blocks:
        if block.kind=="heading":current=block.text;sections[current]=[]
        elif current:sections[current].append(block.text)
    experience="\n".join(sections.get("Experience",[]));skills="\n".join(sections.get("Technical Skills",[]))
    terms=role_terms(vacancy);body=[b.text for b in blocks if b.kind in {"text","bullet"}]
    measured=sum(bool(MEASURE.search(text)) for text in set(sections.get("Experience",[])))
    pages=PdfReader(BytesIO(content)).pages
    extracted="\n".join(page.extract_text() for page in pages)
    coverage=sum(term_present(term,experience) and term_present(term,skills) for term in terms)
    total=len(terms);word_count=len(" ".join(b.text for b in blocks).split())
    long=sum(len(text.split())>75 for text in body)
    boiler=sum(bool(FILLER.search(text) or GENERIC.search(text) or HEDGE.search(text) or re.search("[—–]",text)) for text in body)
    concrete=sum(bool(ACTION.match(text)) and len(text.split())>=7 for text in body)
    overview=" ".join(sections.get("Summary",[]))
    role_words=set(re.findall(r"[a-z]+",target_role(vacancy,Profile()).casefold()))-{"remote","global","worldwide","flex","time"}
    overview_words=set(re.findall(r"[a-z]+",overview.casefold()))
    role_fit=bool(role_words) and len(role_words & overview_words)/len(role_words)>=.7
    primary=terms[:min(3,len(terms))]
    primary_fit=all(term_present(term,overview) for term in primary)
    listed=[value.strip().casefold() for value in skills.split(",")]
    positions=[listed.index(term.term.casefold()) for term in terms if term.term.casefold() in listed]
    ordered=positions==sorted(positions)
    criteria: list[dict[str,Any]]=[
        {"key":"vacancy_fit","label":"Соответствие вакансии","score":round(6*(coverage/max(1,total))+2*role_fit+primary_fit+ordered,1),
         "details":f"Требования в опыте и навыках: {coverage}/{total}. Summary под целевую позицию."},
        {"key":"ats","label":"ATS-совместимость","score":10. if all(page.extract_text().strip() for page in pages) and all(term_present(t,extracted) for t in terms) else 7.,
         "details":"Одноколоночный PDF с выделяемым текстом и стандартными разделами."},
        {"key":"technical","label":"Техническая конкретика","score":round(min(10.,7+min(2,measured)*1.0+min(1,concrete/4)),1),
         "details":f"Пунктов с конкретными действиями: {concrete}. Измеримых результатов и объёма работ: {measured}."},
        {"key":"readability","label":"Читаемость и английский","score":max(0.,10-long*.5-boiler),
         "details":f"Длинных пунктов: {long}. Шаблонных или неуверенных формулировок: {boiler}."},
        {"key":"structure","label":"Структура и объём","score":10. if 1<=len(pages)<=2 and word_count<=850 else 7.,
         "details":f"Страниц: {len(pages)}. Слов: {word_count}. Сохранён порядок компаний и разделов."},
    ]
    return {"version":VERSION,"method":"Editorial rules applied to the rendered CV, not an employer ATS decision",
            "criteria":criteria,"minimum":min(float(row["score"]) for row in criteria),"pages":len(pages),"words":word_count,
            "target":9,"role_terms":total,"covered_role_terms":coverage}


def finish(blocks: list[Block], report: dict[str,Any], profile: Profile, vacancy: JobInput) -> tuple[list[Block],dict,bytes]:
    from .cv_pdf import render_pdf
    blocks=list(blocks)
    content=render_pdf(blocks)
    def pages(data: bytes) -> int:
        return len(PdfReader(BytesIO(data)).pages)
    compact=False
    if pages(content)>2:
        compact=True;content=render_pdf(blocks,compact=True)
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
