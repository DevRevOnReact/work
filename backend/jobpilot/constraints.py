"""Three-valued constraints. Only quoted, confirmed contradictions exclude."""
import re
from typing import Any

from .domain import JobInput, Profile, _countries, _EU, _EEA, _salary_range
from .requirements import segments
from .workplace import classify


def check_constraints(job: JobInput, profile: Profile) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    residence = _countries(profile.location)
    def add(kind: str, status: str, quote: str, reason: str, *, required: bool = True,
            critical: bool = True, evidence: str = "") -> None:
        checks.append({"category": kind, "status": status, "quote": quote, "reason": reason,
                       "required": required, "critical": critical, "candidate_evidence": evidence,
                       "confidence": 1.0 if quote else 0.0})
    restrictions = job.remote_countries
    if restrictions:
        allowed = set().union(*(_countries(c) for c in restrictions))
        status = "unknown" if not residence or not allowed else "compatible" if residence & allowed else "incompatible"
        add("geography", status, ", ".join(restrictions), "Country restrictions supplied by the source.", evidence=profile.location)
    else:
        geo_quotes = [(q, m) for q, m, _ in segments(job.description) if re.search(
            r"must (?:live|reside|be (?:based|located))|(?:only|exclusively).*(?:residen|based)|"
            r"(?:residen|based|located).*(?:required|only)|required.*(?:based|located|reside)|remote.*(?:only|restricted)|"
            r"remote.*(?:europe|EMEA|worldwide)|(?:location|anywhere|reside).*(?:EU\b|EEA\b|EMEA\b)|work from anywhere", q, re.I)]
        geo_quotes.append((job.location, "required"))
        found = False
        for quote, modality in geo_quotes:
            if not quote or (modality == "preferred" and not re.search(r"must|only|required|work from anywhere", quote, re.I)):
                continue
            countries = _countries(quote)
            if countries:
                explicit = bool(re.search(r"must|only|required|exclusively", quote, re.I))
                status = "unknown" if not residence else "compatible" if residence & countries else "incompatible" if explicit else "unknown"
                add("geography", status, quote, "Explicit country scope.", required=explicit, evidence=profile.location)
                found = True
                if status == "incompatible":
                    break
            elif re.search(r"\bEU\b|European Union|\bEEA\b", quote, re.I):
                allowed = _EEA if re.search(r"EEA", quote, re.I) else _EU
                add("geography", "unknown" if not residence else "compatible" if residence & allowed else "incompatible",
                    quote, "Explicit EU/EEA residence scope.", evidence=profile.location)
                found = True
            elif re.search(r"\bEurope\b", quote, re.I):
                add("geography", "unknown", quote, "Remote Europe does not establish whether Georgia is supported.", evidence=profile.location)
                found = True
            elif re.search(r"worldwide|anywhere|global|EMEA", quote, re.I) and not re.search(r"customer|business|company|offices", quote, re.I):
                add("geography", "compatible" if residence else "unknown", quote,
                    "Worldwide/EMEA scope includes the stated residence; additional restrictions are checked separately.", evidence=profile.location)
                found = True
            elif re.search(r"must.*(?:reside|based|located)|required.*(?:based|located)|based.*only", quote, re.I):
                add("geography", "unknown", quote, "Mandatory location is not resolved to explicit permitted countries.", evidence=profile.location)
                found = True
        if not found:
            add("geography", "compatible" if restrictions == [] and residence else "unknown", job.location,
                "No country restriction in structured source data." if restrictions == [] else "Confirm permitted countries.", evidence=profile.location)
    if job.remote_timezone_offsets:
        from .himalayas_geography import ALL_OFFSETS, OFFSETS
        offsets = set(job.remote_timezone_offsets)
        known = {o for country in residence for o in OFFSETS.get(country, set())}
        status = "compatible" if ALL_OFFSETS <= offsets or known & offsets else "incompatible" if known else "unknown"
        add("timezone", status, f"Source timezoneRestrictions: {sorted(offsets)}", "Employer's explicit UTC-offset restriction.", evidence=profile.location)
    mode = classify(job.location, job.description)
    if mode:
        incompatible = profile.preferred_work_mode == "remote" and mode in {"onsite", "hybrid"}
        quote = next((q for q, _, _ in segments(job.description) if re.search(r"on.site|onsite|hybrid|office.*(?:days|required)", q, re.I)), job.location)
        add("format", "incompatible" if incompatible else "compatible", quote,
            f"Work format {mode}; candidate preference {profile.preferred_work_mode}.", evidence=profile.preferred_work_mode)
    else:
        add("format", "unknown", job.location, "Work format is not established.")
    # Location strings such as 'Remote' must not erase a mandatory office attendance clause.
    for quote, modality, _ in segments(job.description):
        if re.search(r"must.*(?:office|on.site)|(?:on.site|office attendance).*required|\d+ days.*(?:in|at).*office", quote, re.I):
            add("format", "incompatible" if profile.preferred_work_mode == "remote" else "unknown", quote,
                "Explicit office attendance requirement.", evidence=profile.preferred_work_mode)
    authorizations = {k.casefold(): v for k, v in profile.work_authorization.items()}
    for quote, modality, _ in segments(job.description):
        if modality != "required":
            continue
        if re.search(r"work authori|right to work|citizen|security clearance|sponsorship", quote, re.I):
            countries = _countries(quote)
            values = [authorizations.get(c) for c in countries]
            status = "unknown"
            if re.search(r"work authori|right to work", quote, re.I) and values:
                status = "compatible" if any(v is True for v in values) else "incompatible" if all(v is False for v in values) else "unknown"
            add("authorization", status, quote, "Confirm the explicitly required legal condition.", evidence=str({c: authorizations.get(c) for c in countries}))
        if re.search(r"employee.only|permanent employment only|no contractors|B2B not", quote, re.I) and profile.preferred_engagement == "B2B":
            add("engagement", "incompatible", quote, "Explicit employment-only restriction conflicts with the B2B preference.", evidence="B2B")
    if profile.preferred_engagement == "B2B" and not any(c["category"] == "engagement" for c in checks):
        quote = next((q for q, _, _ in segments(job.description) if re.search(
            r"B2B.{0,35}(?:contract|engagement|arrangement)|(?:contract|engagement|arrangement).{0,35}B2B|independent contractor|freelance contract", q, re.I)), "")
        add("engagement", "compatible" if quote else "unknown", quote,
            "B2B contracting is explicitly supported." if quote else "Confirm whether long-term B2B contracting from the candidate's country is supported.", evidence="B2B preference")
    if profile.salary_expectation:
        offered, expected = _salary_range(job.salary or ""), _salary_range(profile.salary_expectation)
        comparable = bool(offered and expected and offered[2:] == expected[2:])
        status = "unknown"
        if comparable and offered and expected:
            status = "incompatible" if offered[1] < expected[0] else "compatible"
        add("salary", status, job.salary or "", "Salary compared only with the user's explicit expectation.",
            critical=False, evidence=profile.salary_expectation)
    for item in checks:
        if item["status"] == "incompatible" and not (item["required"] and item["quote"] and item["candidate_evidence"]):
            item["status"] = "unknown"
    return checks
