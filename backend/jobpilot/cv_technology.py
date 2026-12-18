"""Deterministic, public documentation constraints. Release dates are not candidate evidence."""

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .cv_periods import available
from .cv_release_data import RELEASES
from .cv_role import VOCABULARY
from .cv_web_apis import WEB_APIS

_INDEX = json.loads(Path(__file__).with_name("cv_releases.json").read_text(encoding="utf-8"))
_PACKAGES = {
    "Next.js": "next",
    "React": "react",
    "Vue": "vue",
    "Angular": "@angular/core",
    "TypeScript": "typescript",
    "Vite": "vite",
    "React Router": "react-router",
    "Svelte": "svelte",
    "Express": "express",
    "FastAPI": "fastapi",
    "Django": "django",
    "SQLAlchemy": "sqlalchemy",
    "Pydantic": "pydantic",
    "Python": "python",
    "Node.js": "node",
}
_PYPI = {"fastapi", "django", "sqlalchemy", "pydantic"}
_ROWS = [*RELEASES, *WEB_APIS]
_ALIASES = {
    alias.casefold(): tech
    for tech in set(_PACKAGES)
    | {r["tech"] for r in _ROWS}
    | {
        "Java",
        "Spring",
        "PHP",
        "Ruby",
        "Rails",
        "PostgreSQL",
        "Kubernetes",
        "Redis",
        "Go",
        "Docker",
        "Flask",
        "Webpack",
        "Nuxt",
        "MySQL",
        "MongoDB",
        "Rust",
        ".NET",
        "C#",
    }
    for alias in (*VOCABULARY.get(tech, ()), tech)
}
_ALIASES.update({"node": "Node.js", "spring boot": "Spring Boot", "postgres": "PostgreSQL"})
_VERSION = re.compile(
    r"(?<![\w.])("
    + "|".join(map(re.escape, sorted(_ALIASES, key=len, reverse=True)))
    + r")(?:\s*@\s*|\s+(?:v(?:ersion)?\s*)?)(\d{1,3}(?:\.\d+){0,2})(?:\.x)?\+?"
    r"(?![\w+%]|\.\d|\s*(?:years?|yrs?|months?|hours?|лет|год[а]?|месяц\w*)\b)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Reference:
    tech: str
    version: str
    release: str
    url: str
    feature: str = ""
    guide: str = ""
    mechanism: str = ""

    @property
    def name(self) -> str:
        return f"{self.tech} {self.version}" + (f" · {self.feature}" if self.feature else "")

    def public(self) -> dict[str, str]:
        return {"name": self.name, "release": self.release, "url": self.url, "guide": self.guide}


_FEATURES = [
    (
        re.compile(r"(?<!\w)(?:" + pattern + r")(?!\w)", re.IGNORECASE),
        Reference(row["tech"], row["version"], row["released"], row["url"], name, guide, mechanism),
    )
    for row in _ROWS
    for name, pattern, guide, mechanism in row["features"]
]


@lru_cache(maxsize=512)
def release(tech: str, version: str) -> Reference:
    """Exact patch, first stable minor or first stable major, never guess a missing patch."""
    package = _PACKAGES.get(tech, "")
    parts = version.split(".")
    if package == "python" and version == "3":
        return Reference(tech, version, "2008-12-03", "https://www.python.org/download/releases/3.0/")
    matches = [
        (stamp, minor + "." + patch)
        for minor, patches in _INDEX.get(package, {}).items()
        if (minor + ".").startswith(".".join(parts[:2]) + ".")
        for patch, stamp in patches.items()
        if len(parts) < 3 or patch == parts[2]
    ]
    if matches:
        stamp, full = min(matches)
        url = (
            f"https://pypi.org/project/{package}/{full}/"
            if package in _PYPI
            else f"https://www.npmjs.com/package/{package}/v/{full}"
        )
        if package == "node":
            url = f"https://nodejs.org/en/blog/release/v{full}"
        if package == "python":
            url = f"https://www.python.org/downloads/release/python-{full.replace('.', '')}/"
        return Reference(tech, version, stamp, url)
    for row in _ROWS:
        if tech == row["tech"] and version == row["version"]:
            return Reference(tech, version, row["released"], row["url"])
    return Reference(tech, version, "", "")


def references(text: str) -> list[Reference]:
    versions = [release(_ALIASES[m[1].casefold()], m[2]) for m in _VERSION.finditer(text)]
    features = [ref for rx, ref in _FEATURES if rx.search(text)]
    return list(dict.fromkeys(versions + features))


def chronology(refs: list[Reference], period: str) -> list[str]:
    errors = []
    for ref in refs:
        if not ref.release:
            errors.append(f"{ref.name} — дата релиза не подтверждена.")
            continue
        allowed = available(period, ref.release)
        if allowed is False:
            errors.append(f"{ref.name} недоступна в период {period} (релиз {ref.release}).")
        elif allowed is None:
            errors.append(
                f"{ref.name} — уточните период работы ({period or 'нет дат'}, релиз {ref.release})."
            )
    return errors


def conflicts(refs: list[Reference]) -> list[str]:
    errors = []
    for feature in refs:
        if not feature.feature:
            continue
        floor = tuple(map(int, feature.version.split(".")))
        for version in refs:
            if version.tech == feature.tech and not version.feature:
                parts = tuple(map(int, version.version.split(".")))
                if parts < floor[: len(parts)]:
                    errors.append(
                        f"{version.name} — для {feature.feature} нужна стабильная версия {feature.version} или новее."
                    )
    return errors


# Direct attributions only. Two unrelated clauses may legitimately name both tools.
_MISUSE = re.compile(
    r"\b(?:useMemo|useCallback|useTransition|useDeferredValue)\b(?:\(\))?\s+(?:to |for )?"
    r"(?:cancel|abort|deduplicat|debounc|throttl|cache network|prevent network)\w*|"
    r"(?:cancel|abort|deduplicat|debounc|throttl)\w* [^.]{0,36}(?:with|using|via) (?:React )?use(?:Memo|Callback|Transition|DeferredValue)|"
    r"\b(?:PPR|partial pre-?rendering|Cache Components|Suspense|RSC|Server Components?|Server Actions?)\b"
    r"(?: alone| automatically| by default)? (?:to |for )?(?:prevent\w* (?:CSRF|XSS|SQL injection)|"
    r"authenticat\w* (?:users?|requests?)|encrypt\w*|(?:deduplicat|index)\w* (?:SQL|database)|"
    r"(?:optimiz|speed)\w* (?:SQL|database)|cache\w* (?:all|private|personalized) (?:requests?|responses?|data))|"
    r"(?:prevent|block|mitigat)\w* (?:CSRF|XSS|SQL injection) (?:via|using|with) (?:PPR|Cache Components|RSC|Suspense)|"
    r"(?:\bupdateTag\b[^.]{0,45}\b(?:route handlers?|client components?|stale-while-revalidate)\b|"
    r"(?:route handlers?|client components?) [^.]{0,30}\bupdateTag\b)|"
    r"\b(?:RSCs?|server components?) (?:to |with |using )?(?:useState|useEffect|onClick|localStorage|window\.)|"
    r"\b(?:useState|useEffect|onClick|localStorage) (?:in|inside|within) (?:a |the )?(?:React )?(?:server component|RSC)|"
    r"\buse cache\b [^.]{0,40}(?:read|access)\w* (?:cookies|headers)\(\)",
    re.IGNORECASE,
)


def validate(text: str, period: str, *, targets: str = "", check_dates: bool = True) -> list[str]:
    """Reject unsupported release, missing behavior or an impossible tool/operation pairing."""
    refs = references(text)
    expected = references(targets) if targets else []
    errors = chronology(refs, period) if check_dates else []
    errors.extend(conflicts(refs + [r for r in expected if not r.feature]))
    if _MISUSE.search(text):
        errors.append("Задача приписана неподходящему API.")
    modern_next = any(
        r.tech == "Next.js" and not r.feature and int(r.version.split(".")[0]) >= 16 for r in refs + expected
    )
    if modern_next and re.search(
        r"experimental(?:_|\.)ppr|synchronous (?:cookies|headers)\(", text, re.IGNORECASE
    ):
        errors.append("В Next.js 16 удалены experimental_ppr и синхронный доступ к cookies и headers.")
    for ref in expected:
        if ref.feature and ref not in refs:
            errors.append(f"Не раскрыта возможность {ref.feature}.")
        elif not ref.feature and not any(
            r.tech == ref.tech and not r.feature and (r.version + ".").startswith(ref.version + ".")
            for r in refs
        ):
            errors.append(f"Не указана версия {ref.name}.")
    for pattern, ref in _FEATURES:
        if ref not in refs:
            continue
        # Ignore API names themselves when checking for a concrete operation.
        if not re.search(ref.mechanism, pattern.sub(" ", text), re.IGNORECASE):
            errors.append(f"{ref.feature} — не описан механизм работы.")
    return list(dict.fromkeys(errors))


def guidance(refs: list[Reference]) -> list[str]:
    return [f"{r.name} ({r.release}): {r.guide}".strip(": ") for r in refs if r.release]


def fits_workflow(work: str, refs: list[Reference]) -> bool:
    """Require a plausible project context before assigning a specialized API."""
    if not refs:
        return True
    previous = references(work)
    for ref in refs:
        if ref.tech in {"Next.js", "React", "React Router", "Svelte", "Vue", "Angular"} and not re.search(
            r"\b(?:react|next\.?js|vue\w*|svelte|angular|web|ui|ux|frontend|front-end|browser|SSR|"
            r"layouts?|components?|pages?|forms?|render\w*|dashboards?|interfaces?|editors?|"
            r"portals?|screens?|client-side|приложен\w*|интерфейс\w*|фронтенд\w*)\b",
            work,
            re.IGNORECASE,
        ):
            return False
        if (
            ref.tech == "Python"
            and ref.feature.startswith("asyncio")
            and not re.search(
                r"\b(?:python|async\w*|workers?|queues?|jobs?|coroutines?|backend|back-end|FastAPI)\b",
                work,
                re.IGNORECASE,
            )
        ):
            return False
        # A vacancy cannot upgrade an explicitly versioned project.
        for old in previous:
            if (
                old.tech == ref.tech
                and not old.feature
                and (
                    conflicts([old, ref])
                    or (not ref.feature and old.version.split(".")[0] != ref.version.split(".")[0])
                )
            ):
                return False
    return True
