"""Core stack coverage uses the same requirement groups as vacancy matching."""
from .candidate_evidence import extract_evidence
from .domain import SKILL_ALIASES, JobInput, Profile, _detected
from .requirements import extract_requirements


def core(job: JobInput) -> dict[tuple[str, ...], str]:
    return {tuple(r["alternatives"]): r["quote"] for r in extract_requirements(job.title, job.description)
            if r["category"] == "technology" and r["criterion"] == "stack"
            and r["modality"] != "preferred" and r["alternatives"]}


def confirmed(job: JobInput, profiles: list[Profile]) -> list[str]:
    known = {name for p in profiles for name in extract_evidence(p.resume_text, p.resume_filename or "")["skills"]}
    return list(dict.fromkeys(next(name for name in group if name in known)
                              for group in core(job) if known.intersection(group)))


def gaps(job: JobInput, text: str) -> dict[str, str]:
    present = _detected(text, SKILL_ALIASES)
    return {group[0]: quote for group, quote in core(job).items() if not present.intersection(group)}
