"""Title similarity is an admission rule; description keywords cannot override it."""
import re
from typing import Any

from .domain import Profile

VERSION = "title-v3"
MINIMUM_SCORE = 70
ENGINEERING = {"frontend", "backend", "fullstack", "software", "ai"}
PATTERNS = {
    "business": r"country (?:manager|director|lead)|account (?:executive|manager)|business development|sales|marketing|recruit|customer success|product manager|project manager|program manager|operations manager|people partner|hr manager",
    "management": r"engineering manager|head of engineering|engineering director|director of engineering|cto|vp of engineering",
    "support": r"service[ -]?desk|help[ -]?desk|support (?:engineer|specialist)|technical support|it support",
    "mobile": r"react native|flutter|android|\bios\b|mobile (?:engineer|developer)",
    "devops": r"devops|site reliability|\bsre\b|platform engineer|infrastructure engineer",
    "security": r"security (?:engineer|analyst)|penetration|cybersecurity",
    "qa": r"\bqa\b|quality assurance|test (?:engineer|automation)|sdet",
    "data": r"data (?:engineer|scientist|analyst)|analytics engineer|(?:research|applied) scientists?",
    "ml": r"machine learning|\bml engineer|\bai/ml engineer",
    "fullstack": r"full[ _-]?stack|фулл?ст[еэ]к",
    "frontend": r"front[ _-]?end|фронт[еэ]нд|\bui (?:engineer|developer)|\bweb (?:engineer|developer)|\b(?:react|vue|angular|javascript|typescript|nextjs)[ -]+(?:engineer|developer|разработчик)",
    "backend": r"back[ _-]?end|б[эе]кенд|\bapi (?:engineer|developer)|\b(?:python|java|golang|go|c#|rust|ruby|php|kotlin|nodejs)[ -]+(?:engineer|developer|разработчик)",
    "ai": r"applied[ _-]?ai|\bai (?:software |product |application )?(?:engineer|developer)|\bllm (?:engineer|developer)|\bagentic (?:software )?(?:engineer|developer)|\bagent (?:systems |platform )?engineer|generative ai|genai",
    "software": r"software (?:development )?(?:engineer|developer)|product (?:engineer|developer)|founding engineer|разработчик программного обеспечения",
}


def normalized_title(title: str) -> str:
    title = re.sub(r"[‐‑‒–—−]", "-", title.casefold())
    title = re.sub(r"\b(front|back)[ _-]+end\b", r"\1end", title)
    title = re.sub(r"\bfull[ _-]+stack\b", "fullstack", title)
    title = re.sub(r"\b(node|next)[. -]?js\b", r"\1js", title)
    return re.sub(r"\b(react|vue|angular)[. -]?js\b", r"\1", title)


def families(title: str) -> set[str]:
    title = normalized_title(title)
    found = {key for key, pattern in PATTERNS.items() if re.search(pattern, title, re.I)}
    specialist = found - ENGINEERING
    if specialist - {"ml"}:
        return specialist - {"ml"}
    if specialist == {"ml"} and "ai" in found and re.search(r"applied[ _-]?ai", title):
        return {"ml", "ai"}
    if specialist:
        return specialist  # Country Manager, AI remains a business role.
    if found - {"software"}:
        found.discard("software")
    return found


def resume_headline(profile: Profile) -> str:
    lines = [line.strip() for line in profile.resume_text.splitlines() if line.strip()]
    # Contact blocks can precede the headline. Do not merge later employment
    # titles into the candidate's intended profession.
    return next((line for line in lines[:8] if families(line)), "")


def match_title(title: str, profile: Profile) -> dict[str, Any]:
    header = resume_headline(profile)
    resume_roles = families(header) or families(profile.resume_filename or "")
    vacancy_roles = families(title)
    allowed = compatible_roles(resume_roles)
    direction_roles = {"frontend": {"frontend", "software"}, "backend": {"backend", "software"},
                       "fullstack": {"fullstack", "frontend", "backend", "software"},
                       "applied_ai": {"ai", "ml", "software"}}
    if profile.search_direction in direction_roles:
        allowed &= direction_roles[profile.search_direction]
    matched = bool(vacancy_roles & allowed)
    status = "matched" if matched else "mismatch" if vacancy_roles and resume_roles else "unknown"
    return {"version": VERSION, "status": status, "vacancy_title": title, "resume_headline": header[:400],
            "resume_roles": sorted(resume_roles), "vacancy_roles": sorted(vacancy_roles),
            "reason": ("Название относится к подтверждённому направлению резюме." if matched else
                       "Название должности не соответствует направлениям выбранного резюме." if status == "mismatch" else
                       "В названии вакансии или резюме не удалось подтвердить подходящее направление.")}


def compatible_roles(resume_roles: set[str]) -> set[str]:
    allowed = set(resume_roles)
    if "fullstack" in allowed:
        allowed |= {"frontend", "backend", "software"}
    if allowed & {"frontend", "backend", "ai"}:
        allowed.add("software")
    if "software" in resume_roles:
        allowed |= {"frontend", "backend", "fullstack"}
    if "ml" in resume_roles:
        allowed |= {"ai", "software"}
    return allowed


def title_supported(job: dict[str, Any]) -> bool:
    explanation = job.get("explanation", job)
    decision = explanation.get("title_match") or {}
    return bool(decision.get("status") == "matched" and decision.get("version") == VERSION
                and families(job.get("title", decision.get("vacancy_title", ""))) & compatible_roles(set(decision.get("resume_roles", []))))


def confirmed_score(job: dict[str, Any]) -> float:
    value = job.get("explanation", {}).get("score_min", job.get("score_min", job.get("score", 0)))
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0


def notification_allowed(job: dict[str, Any]) -> bool:
    from .config import settings
    return (confirmed_score(job) >= max(MINIMUM_SCORE, settings().notification_min_score) and title_supported(job)
            and job.get("explanation", {}).get("recommendable", True))
