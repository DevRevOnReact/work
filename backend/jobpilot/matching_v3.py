"""Ten transparent criteria, uncertainty intervals and evidence-backed exclusions."""
import re
from datetime import UTC, datetime
from typing import Any

from .candidate_evidence import extract_evidence
from .constraints import check_constraints
from .domain import DOMAIN_ALIASES, SKILL_ALIASES, JobInput, Profile, _detected, profile_fingerprint
from .matching_legacy import _role_types
from .task_rules import OWNERSHIP, PRODUCTION, task_set as _task_set
from .requirements import extract_requirements
from .title_match import match_title
from .score_rules import CRITERIA, EVIDENCE_STRENGTH, MIN_DESCRIPTION_WORDS, PRIORITY_MIN, PROMISING_MIN, VERSION, YEARS_GAP_COST, criterion, ranking_key

SCORING_VERSION = VERSION


def description_quality(job: JobInput) -> dict[str, Any]:
    words = len(job.description.split())
    english = len(re.findall(r"\b(?:the|and|with|you|your|our|we|required|experience|build|requirements|engineering)\b", job.description, re.I))
    unsupported = len(re.findall(r"\b(?:los|las|para|una|nuestro|experiencia|desarrollo|trabajar|die|der|das|und|mit|wir|kenntnisse|erfahrung|für|les|des|avec|vous|nous|pour|une|dans|uma|nosso|você)\b", job.description, re.I))
    supported_language = not (unsupported >= 8 and unsupported > english or len(re.findall(r"[\u3400-\u9fff\u3040-\u30ff]", job.description)) >= 20)
    complete = (job.description_complete if job.description_complete is not None else words >= 80) and words >= MIN_DESCRIPTION_WORDS and supported_language
    return {"complete": complete, "substantive": words >= MIN_DESCRIPTION_WORDS, "word_count": words,
            "level": "full" if complete else "partial",
            "supported_language": supported_language,
            "reason": "Full source description." if complete else "Description is incomplete or its language is not supported by requirement extraction; absent requirements remain unknown."}


def evaluate_match(job: JobInput, profile: Profile, at: datetime | None = None) -> dict[str, Any]:
    current = at or datetime.now(UTC)
    resume = profile.resume_text.strip() if profile.active_resume_id else ""
    evidence = extract_evidence(resume, profile.resume_filename or "", current.replace(hour=0, minute=0, second=0, microsecond=0))
    requirements = extract_requirements(job.title, job.description)
    constraints = check_constraints(job, profile)
    quality = description_quality(job)
    title_match = match_title(job.title, profile)
    criteria: list[dict[str, Any]] = []
    unknowns: list[str] = []
    gaps: list[str] = []
    positives: list[dict[str, Any]] = []
    skills = evidence["skills"]
    actual = set(skills)
    def add(key: str, low: int, high: int, reason: str, **kwargs: Any) -> None:
        criteria.append(criterion(key, low, high, reason, **kwargs))
        if low != high:
            unknowns.append(reason)
    bad = [c for c in constraints if c["status"] == "incompatible"]
    uncertain = [c for c in constraints if c["status"] == "unknown"]
    critical = [c for c in uncertain if c["critical"]]
    if bad:
        add("availability", 0, 0, "Confirmed incompatible working condition.", evidence=bad)
    elif uncertain:
        known = sum(c["status"] == "compatible" for c in constraints)
        low = round(10 * known / max(1, len(constraints)))
        add("availability", low, 10, "Confirm: " + "; ".join(c["reason"] for c in uncertain), evidence=constraints,
            needs=[c["reason"] for c in uncertain])
    else:
        add("availability", 10, 10, "Stated country, format and explicit restrictions are compatible.", evidence=constraints)

    header = "\n".join(resume.splitlines()[:12])[:1200]
    resume_roles = _role_types(header)
    job_roles = _role_types(job.title) or set(title_match["vacancy_roles"])
    if set(title_match["vacancy_roles"]) == {"software"}:
        job_roles = {"software"}  # AI-assisted tooling does not change the engineering profession.
    management = r"engineering manager|head of engineering|engineering director|руководитель.*разработ"
    if re.search(management, job.title, re.I):
        job_roles = {"management"}
    non_software = bool(re.search(r"\b(?:account executive|customer support|customer success|sales representative|sales manager|recruiter|product manager|designer|marketing manager)\b", job.title, re.I))
    if non_software:
        job_roles = {"non_software"}
    if re.search(management, header, re.I):
        resume_roles.add("management")
    req_skills = {a for r in requirements if r["category"] == "technology" and r["modality"] != "preferred" for a in r["alternatives"]}
    def content_roles(found: set[str], text: str) -> set[str]:
        result: set[str] = set()
        front = bool(found & {"React", "Vue", "Angular", "Next.js", "TypeScript"})
        back = bool(found & {"Python", "FastAPI", "Flask", "Django", "Node.js", "Java", "Go", "Kotlin", "Ruby", "Rust", "PHP", "C#", "C++", "Scala"})
        if front:
            result.add("frontend")
        if back:
            result.add("backend")
        if front and back:
            result.add("fullstack")
        if re.search(r"LLM|RAG|AI (?:features|products|integration|assistant)|language model.*API", text, re.I):
            result.add("ai")
        return result
    compatible = resume_roles | content_roles(actual, resume)
    inferred = content_roles(req_skills, job.description)
    if "fullstack" in compatible:
        compatible |= {"frontend", "backend"}
    specific_title = set(title_match["vacancy_roles"]) & {"frontend", "backend", "fullstack", "ai", "ml"}
    focus = job_roles if specific_title or job_roles & {"management", "non_software"} else inferred or job_roles
    if job_roles == {"software"} and "fullstack" in inferred:
        focus = {"fullstack"}
    if title_match["status"] == "mismatch":
        add("role", 0, 0, title_match["reason"])
        gaps.append(title_match["reason"])
    elif focus and compatible & focus:
        desired = profile.search_direction or infer_direction(profile)
        desired = "ai" if desired == "applied_ai" else desired
        primary = (job_roles & focus) or (focus - {"frontend", "backend"} if "fullstack" in focus else focus)
        role_points = 10 if desired in primary else 7
        add("role", role_points, role_points, f"Primary role/content signals {sorted(primary)}; search direction {desired}; resume signals {sorted(compatible)}.")
    elif focus:
        add("role", 0, 0, f"Direction {sorted(focus)} is not supported by this resume.")
        gaps.append("Основное направление работы не подтверждено выбранным резюме.")
    else:
        add("role", 0, 10, "Role is unclear from the available description.", needs=["Main engineering responsibilities"])

    tech = [r for r in requirements if r["category"] == "technology" and r["criterion"] == "stack" and r["modality"] != "preferred"]
    optional = [r for r in requirements if r["category"] == "technology" and r["modality"] == "preferred"]
    groups = {tuple(r["alternatives"]): r for r in tech}
    strengths = EVIDENCE_STRENGTH
    matched: set[str] = set()
    missing: set[str] = set()
    stack_evidence = []
    ratios = []
    for alternatives, req in groups.items():
        found = actual.intersection(alternatives)
        if found:
            best = max((ev for skill in found for ev in skills[skill]), key=lambda ev: strengths[ev["kind"]])
            ratios.append(strengths[best["kind"]])
            matched |= found
            stack_evidence.append({"requirement": req, "resume": best})
            positives.append({"criterion": "stack", "match": req["normalized"], "resume": best})
        else:
            ratios.append(0)
            missing.update(alternatives)
    if groups:
        points = round(10 * sum(ratios) / len(ratios))
        if points >= 8 and not missing and any(actual.intersection(r["alternatives"]) for r in optional):
            points = min(10, points + 1)
        add("stack", points, points, "Matched core requirements against task/Skills/mention evidence (1.0/0.8/0.6). "
            + ("Not confirmed by resume: " + ", ".join(sorted(missing)) if missing else "All extracted core groups have evidence."),
            evidence=stack_evidence, missing=sorted(missing))
        central = _detected(job.title, SKILL_ALIASES)
        if points < 6 or bool(central & missing):
            gaps.append("Существенный пробел в основном стеке: " + ", ".join(sorted(missing)))
    else:
        add("stack", 0, 10, "Core stack is not specified.", needs=["Required core technologies"])

    job_tasks = {r["normalized"] for r in requirements if r["category"] == "task" and r["modality"] != "preferred"}
    resume_tasks = set(evidence["tasks"])
    def compare_sets(key: str, required: set[str], known: set[str], *, absent_ok: bool = False) -> None:
        if required:
            found = required & known
            values, proof = [], []
            for requirement in required:
                entries = evidence["tasks"].get(requirement, []) + skills.get(requirement, [])
                best = max(entries, key=lambda e: strengths[e["kind"]]) if entries else None
                values.append(strengths[best["kind"]] if best else 0)
                if best:
                    proof.append(best)
            value = round(10 * sum(values) / len(required))
            add(key, value, value, "Confirmed: " + ", ".join(sorted(found)) + ". Not confirmed: " + ", ".join(sorted(required - known)), evidence=proof,
                missing=sorted(required - known))
            if proof and value >= 7:
                positives.append({"criterion": key, "match": ", ".join(sorted(found)), "resume": proof[0]})
        elif absent_ok and quality["complete"]:
            add(key, 10, 10, "Full description contains no specific requirement for this criterion.")
        else:
            add(key, 0, 10, "Insufficient information for " + dict(CRITERIA)[key] + ".", needs=["Full responsibilities and requirements"])
    compare_sets("responsibilities", job_tasks - PRODUCTION - OWNERSHIP, resume_tasks)
    if criteria[-1]["score_max"] == criteria[-1]["score_min"] and criteria[-1]["score_min"] < 4:
        gaps.append("Основные задачи слабо подтверждены опытом в резюме.")

    experience = [r for r in requirements if r["category"] == "experience" and r["modality"] != "preferred" and r["confidence"] >= .8]
    exp_scores: list[tuple[int, int]] = []
    exp_notes = []
    total = evidence["experience"]["total_years"]
    if total is None and profile.years_experience:
        total = profile.years_experience
    for req in experience:
        scope = req["scope"]
        lower_bound = False
        if scope in {"software", "unspecified"}:
            years = evidence["experience"]["software_years"] if scope == "software" else total
            if years is None and profile.years_experience and evidence["experience"]["method"] == "unknown":
                years = profile.years_experience
            lower_bound = evidence["experience"]["total_kind"] == "lower_bound"
        elif scope == "machine_learning":
            years = evidence["experience"]["direction_years"].get("machine_learning")
        elif scope.startswith("direction:"):
            direction = scope.split(":", 1)[1]
            years = evidence["experience"]["direction_years"].get(direction)
            lower_bound = evidence["experience"]["direction_duration_kind"].get(direction) == "lower_bound"
        elif scope in skills:
            durations = [e for e in skills[scope] if e["duration_years"] is not None]
            longest = max(durations, key=lambda e: e["duration_years"]) if durations else None
            years = longest["duration_years"] if longest else None
            lower_bound = bool(longest and longest["duration_kind"] == "explicit_lower_bound")
        else:
            exp_notes.append(scope + ": skill not confirmed; gap accounted for in stack.")
            continue
        if years is None:
            exp_scores.append((0, 10))
            exp_notes.append(scope + ": duration unknown; total software tenure was not substituted.")
        else:
            value = max(0, round(10 - max(0, req["years"] - years) * YEARS_GAP_COST))
            exp_scores.append((value, 10 if lower_bound else value))
            exp_notes.append(f"{scope}: required {req['years']:g}, evidenced {'at least ' if lower_bound else ''}{years:g} years.")
    grade = re.search(r"\b(staff|principal|director|head|senior|junior|lead|manager)\b", job.title, re.I)
    if grade:
        expected = grade[0].casefold()
        if re.search(r"\b" + expected + r"\b", header, re.I):
            exp_scores.append((10, 10))
        elif expected in {"staff", "principal", "director", "head", "manager"}:
            exp_scores.append((3, 6))
            exp_notes.append(expected + ": level not established by the resume headline.")
        else:
            exp_scores.append((0, 10))
            exp_notes.append("Seniority needs confirmation.")
    if exp_scores:
        add("experience", min(p[0] for p in exp_scores), min(p[1] for p in exp_scores), " ".join(exp_notes) or "Explicit grade matches.", evidence=experience)
    elif quality["complete"]:
        add("experience", 10, 10, ("Technology gap is counted in stack; no second deduction for the same missing evidence. " if exp_notes
            else "No explicit duration/grade requirement in the full description. ") + " ".join(exp_notes))
    else:
        add("experience", 0, 10, "Relevant duration and grade are not specified.", needs=["Required role and technology tenure"])

    domains, actual_domains = _detected(job.title + "\n" + job.description, DOMAIN_ALIASES), _detected(resume, DOMAIN_ALIASES)
    if domains:
        points = round(10 * len(domains & actual_domains) / len(domains))
        add("domain", points, points, "Product/domain evidence: " + ", ".join(sorted(domains & actual_domains)), missing=sorted(domains - actual_domains))
    else:
        compare_sets("domain", set(), set(), absent_ok=True)
    compare_sets("ownership", job_tasks & OWNERSHIP, resume_tasks, absent_ok=True)
    production_tools = {s for r in requirements if r["category"] == "technology" and r["criterion"] == "production"
                        and r["modality"] != "preferred" for s in r["alternatives"]}
    compare_sets("production", (job_tasks & PRODUCTION) | production_tools, resume_tasks | actual, absent_ok=True)

    language_reqs = [r for r in requirements if r["category"] == "language" and r["modality"] != "preferred"]
    lang_scores: list[tuple[int, int]] = []
    lang_notes = []
    levels = {level: i for i, level in enumerate(("A1", "A2", "B1", "B2", "C1", "C2"))}
    for req in language_reqs:
        language = req["normalized"]
        known_text = profile.languages.get(language, "")
        known = re.search(r"\b[ABC][12]\b", known_text, re.I) or re.search(language + r"\s*[:—–-]?\s*([ABC][12])\b", resume, re.I)
        actual_level = known[1].upper() if known and known.lastindex else known[0].upper() if known else None
        if req["level"] and actual_level:
            points = max(0, 10 - 3 * max(0, levels[req["level"]] - levels[actual_level]))
            lang_scores.append((points, points))
            lang_notes.append(f"{language}: {actual_level}, required {req['level']}.")
        elif not req["level"] and actual_level and not re.search(r"fluent|advanced|native", req["quote"], re.I):
            lang_scores.append((10, 10))
            lang_notes.append(f"{language}: explicit {actual_level}; no precise minimum stated.")
        else:
            lang_scores.append((0, 10))
            lang_notes.append(f"{language}: confirm requirement '{req['quote']}'. Descriptive fluency has no automatic CEFR conversion.")
    if lang_scores:
        add("communication", min(x[0] for x in lang_scores), min(x[1] for x in lang_scores), " ".join(lang_notes), evidence=language_reqs)
    else:
        compare_sets("communication", set(), set(), absent_ok=True)

    other = [r for r in requirements if r["criterion"] == "other" and r["modality"] == "required"]
    if other:
        values: list[tuple[int, int]] = []
        for req in other:
            if req["category"] == "education":
                if re.search(r"equivalent.*experience", req["quote"], re.I) and total:
                    values.append((10, 10))
                else:
                    degrees = re.findall(r"bachelor|master|phd", req["quote"], re.I)
                    value = 10 if any(re.search(r"\b" + d + r"\b", resume, re.I) for d in degrees) else 0
                    values.append((value, value))
            else:
                values.append((0, 10))
        add("other", min(v[0] for v in values), min(v[1] for v in values), "Additional explicit requirements are evaluated only here.", evidence=other)
    elif quality["complete"]:
        add("other", 10, 10, "Full description contains no additional mandatory requirement beyond criteria 1–9.")
    else:
        add("other", 0, 10, "Incomplete description does not establish absence of additional mandatory requirements.", needs=["Full source description"])

    if not resume:
        criteria = [criterion(key, 0, 0, "Resume text is unavailable; no evidence-based match can be calculated.") for key, _ in CRITERIA]
        gaps = ["Текст выбранного резюме недоступен."]
    low, high = sum(c["score_min"] for c in criteria), sum(c["score_max"] for c in criteria)
    evaluated = sum(c["score_min"] == c["score_max"] for c in criteria)
    core_unknown = any(c["score_min"] != c["score_max"] for c in criteria if c["key"] in {"stack", "responsibilities"})
    professional_unknown = any(c["score_min"] != c["score_max"] and c["key"] in {"experience", "communication", "other"}
        and any(r["criterion"] == c["key"] and r["modality"] != "preferred" and r["confidence"] >= .8 for r in requirements) for c in criteria)
    weak_core = any(c["score_min"] == c["score_max"] and c["score_max"] < 4 for c in criteria if c["key"] in {"role", "stack", "responsibilities"})
    if title_match["status"] != "matched":
        category, category_reason = "excluded", title_match["reason"]
    elif bad:
        category, category_reason = "excluded", "Подтверждена несовместимость обязательного условия с цитатой и фактом профиля."
    elif weak_core and quality["complete"]:
        category, category_reason = "low", "Существенный пробел в основной работе или стеке; остальные строки не компенсируют его."
    elif low >= PRIORITY_MIN and not critical and not core_unknown and not professional_unknown and not gaps and quality["complete"] and quality["substantive"] and job.verification_status in {"source_confirmed", "source_feed_confirmed", "public_page_checked"}:
        category, category_reason = "priority", "Нижняя граница от 80, критичные условия разрешены, существенных пробелов нет."
    elif low >= PRIORITY_MIN and job.verification_status not in {"source_confirmed", "source_feed_confirmed", "public_page_checked"}:
        category, category_reason = "clarify", "Высокое соответствие; доступность первоисточника требует проверки (" + job.verification_status + ")."
    elif ((critical or core_unknown or professional_unknown) and high >= PROMISING_MIN) or (high >= PROMISING_MIN and low < PROMISING_MIN) or not quality["complete"] or not quality["substantive"]:
        category, category_reason = "clarify", "Для решения нужны существенные отсутствующие сведения."
    elif low >= PROMISING_MIN:
        category, category_reason = "promising", "Обоснованное соответствие от 70 с указанными пробелами."
    else:
        category, category_reason = "low", "Достаточно определённые требования показывают слабое подтверждённое соответствие."
    eligibility = "rejected" if bad else "unknown" if critical else "eligible"
    confirmed_scores = {c["key"]: c["score_min"] for c in criteria}
    # Absent optional conditions must not compensate for unrelated core work.
    implementation_stack = {"React", "Vue", "Angular", "Next.js", "TypeScript", "JavaScript", "Python", "FastAPI", "Flask", "Django",
                            "Node.js", "Java", "Go", "Kotlin", "Ruby", "Rust", "PHP", "C#", "C++", "Scala", "PyTorch", "TensorFlow"}
    primary_groups = [set(alternatives) for alternatives in groups if set(alternatives) & implementation_stack]
    primary_coverage = sum(bool(options & actual) for options in primary_groups) / len(primary_groups) if primary_groups else 0
    required_missing = [r for r in tech if r["modality"] == "required" and set(r["alternatives"]) & implementation_stack
                        and not set(r["alternatives"]) & actual]
    specialized = [name for name in ("NetSuite", "SuiteScript", "Salesforce", "Apex", "SAP ABAP", "ServiceNow")
                   if re.search(r"\b" + re.escape(name) + r"\b", job.title + " " + job.description, re.I)
                   and not re.search(r"\b" + re.escape(name) + r"\b", resume, re.I)]
    training_tasks = bool(re.search(r"AI (?:training|coding tasks|tutoring)|train AI (?:coding )?models|data annotat|\bRLHF\b", job.title + " " + job.description, re.I)
                          and re.search(r"per task|output[ -]based|paid.*task|tasks? that (?:pass|meet)", job.description, re.I))
    ongoing_work = bool(re.search(r"long[ -]term.*(?:B2B|contract)|долгосрочн", resume[:1200], re.I))
    engagement_fit = not (training_tasks and ongoing_work)
    task_proof = any(ev.get("kind") == "project_task" for c in criteria if c["key"] == "responsibilities" for ev in c["evidence"])
    core_fit = bool(quality["supported_language"] and confirmed_scores["role"] >= 7 and confirmed_scores["stack"] >= 4 and primary_coverage >= .75
                    and confirmed_scores["responsibilities"] >= 6 and task_proof and engagement_fit and not required_missing and not specialized
                    and not (central & missing if groups else False))
    if grade and grade[0].casefold() in {"staff", "principal", "director", "head", "manager"} and confirmed_scores["experience"] < 7:
        core_fit = False
    work_access = not any(c["status"] != "compatible" and c["category"] in {"geography", "format", "timezone"} for c in constraints)
    recommendation_fit = core_fit and work_access
    if title_match["status"] == "matched" and not bad:
        if not quality["supported_language"]:
            category, category_reason = "clarify", "Язык описания не поддержан извлечением требований; уверенная рекомендация недоступна."
        elif not core_fit and quality["complete"]:
            category, category_reason = "low", ("Сдельные задания по обучению AI не соответствуют поиску долгосрочного контракта." if not engagement_fit else
                "Основная роль, обязательный стек, задачи или грейд не подтверждены; общий балл не компенсирует эти пробелы.")
        elif core_fit and not work_access:
            category, category_reason = "clarify", "География или формат удалённой работы не подтверждены; вакансия сохранена для анализа, но не рекомендуется."
    potential_match = bool((confirmed_scores["role"] >= 7 and (confirmed_scores["stack"] >= 4 or confirmed_scores["responsibilities"] >= 4)) or
        (confirmed_scores["responsibilities"] >= 7 and re.search(r"software|developer|engineer|разработчик", job.title, re.I) and not non_software))
    for c in criteria:
        c["requirement_ids"] = [r["id"] for r in requirements if r["criterion"] == c["key"]]
    reasons = [c["reason"] + " Quote: " + c["quote"] for c in bad] + unknowns + profile.resume_parse_warnings
    return {"score": low, "score_min": low, "score_max": high, "category": category, "category_reason": category_reason,
            "eligibility": eligibility, "recommendable": not bad and title_match["status"] == "matched" and recommendation_fit, "title_match": title_match,
            "blockers": [c["reason"] + " Quote: " + c["quote"] for c in bad],
            "constraints": constraints, "requirements": requirements, "criteria": criteria,
            "breakdown": {c["key"]: c["score_min"] for c in criteria}, "scoring_version": VERSION,
            "profile_fingerprint": profile_fingerprint(profile), "evidence_version": evidence["version"],
            "potential_match": potential_match and title_match["status"] == "matched" and recommendation_fit,
            "recommendation_gate": {"core_fit": core_fit, "work_access": work_access,
                "primary_stack_coverage": round(primary_coverage, 3), "missing_required_stack": [r["normalized"] for r in required_missing],
                "engagement_fit": engagement_fit,
                "unsupported_specialization": specialized,
                "reason": "Core role, implementation stack and tasks must match; remote geography must be confirmed."},
            "prompt_version": None, "model_calls": 0, "active_resume_id": profile.active_resume_id,
            "resume_filename": profile.resume_filename, "direction": infer_direction(profile),
            "evaluated_criteria": evaluated, "description_quality": quality, "uncertainties": unknowns,
            "critical_unknowns": critical, "major_gaps": gaps, "top_matches": positives[:3],
            "matched_skills": sorted(matched), "missing_skills": sorted(missing),
            "optional_skills": sorted({s for r in optional for s in r["alternatives"]}),
            "reasons": reasons, "candidate_experience": evidence["experience"]}


def infer_direction(profile: Profile) -> str:
    from .title_match import resume_headline, families
    if profile.search_direction:
        return profile.search_direction
    roles = families(resume_headline(profile))
    for role, direction in [("ai", "applied_ai"), ("ml", "applied_ai"), ("fullstack", "fullstack"),
                             ("frontend", "frontend"), ("backend", "backend")]:
        if role in roles:
            return direction
    header = profile.resume_filename or ""
    if re.search(r"applied.?ai|ai.?engineer|llm|react.python.ai", header, re.I):
        return "applied_ai"
    if re.search(r"full[ _-]?stack", header, re.I):
        return "fullstack"
    if re.search(r"front[ _-]?end", header, re.I):
        return "frontend"
    return "backend"


def evaluate_directions(job: JobInput, profiles: list[Profile], at: datetime | None = None) -> dict[str, Any]:
    assessments = [evaluate_match(job, p, at) for p in profiles]
    if not assessments:
        raise ValueError("At least one resume is required")
    best = min(assessments, key=ranking_key)
    return {**best, "direction_assessments": assessments}
