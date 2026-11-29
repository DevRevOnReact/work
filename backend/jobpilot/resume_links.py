"""Exact links from resume text and document hyperlinks. Never fetch link targets."""
import re
import unicodedata
from urllib.parse import urlsplit

MAX_LINKS = 100
URL = re.compile(r"https?://[^\s<>\"'\u201c\u201d]+|(?:www\.)?(?:github\.com|linkedin\.com)/[^\s<>\"']+", re.I)


def safe_url(value: str, *, from_text: bool = False) -> str | None:
    value = value.strip()
    if from_text:
        value = value.rstrip(".,;")
        while value.endswith(")") and value.count(")") > value.count("("):
            value = value[:-1]
    if re.match(r"^(?:www\.)?(?:github\.com|linkedin\.com)/", value, re.I):
        value = "https://" + value
    if len(value) > 2048 or re.search(r"[\s\x00-\x1f\x7f\\]", value):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            return None
        _ = parsed.port
    except ValueError:
        return None
    return value


def kind_for(url: str, label: str) -> str:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    path = parsed.path.strip("/")
    if (host == "linkedin.com" or host.endswith(".linkedin.com")) and re.fullmatch(r"in/[^/]+/?", path):
        return "linkedin"
    if host == "github.com":
        if re.fullmatch(r"[\w-]{1,39}", path) and path.lower() not in {"orgs", "topics", "login", "settings", "features", "sponsors", "marketplace", "explore"}:
            return "github"
        return "repository" if re.fullmatch(r"[\w.-]+/[\w.-]+", path) else "other"
    if host in {"t.me", "telegram.me"} and path:
        return "telegram"
    if re.search(r"\bportfolio\b|personal (?:website|site)|портфолио|личный сайт", label, re.I):
        return "portfolio"
    if re.search(r"\bproject\b|\bdemo\b|проект", label, re.I):
        return "project"
    return "other"


def collect_links(text: str, embedded: list[dict[str, str]] | None = None) -> list[dict[str, str]]:
    section = re.search(r"^(?:summary|profile|professional summary|skills|technical skills|experience|work experience|projects|education|опыт работы|навыки|проекты)\s*:?\s*$", text, re.I | re.M)
    header = text[:min(section.start() if section else 1200, 1200)]
    rows = []
    for match in URL.finditer(text):
        start = text.rfind("\n", 0, match.start()) + 1
        end = text.find("\n", match.end())
        line = text[start:end if end >= 0 else len(text)]
        label = line[:match.start() - start].strip(" :|·-\t")
        headings = list(re.finditer(r"^(projects|selected projects|personal projects|experience|work experience|education|проекты|опыт работы|образование)\s*:?\s*$", text[:match.start()], re.I | re.M))
        rows.append({"url": match.group(), "label": label[:200], "source": "resume_text",
                     "section": headings[-1].group(1).casefold() if headings else ""})
    rows.extend(embedded or [])
    found: dict[str, dict[str, str]] = {}
    for row in rows:
        url = safe_url(row.get("url", ""), from_text=row.get("source") == "resume_text")
        if not url:
            continue
        label = re.sub(r"\s+", " ", row.get("label", "")).strip()[:200]
        kind = kind_for(url, label)
        if kind == "other" and row.get("section") in {"projects", "selected projects", "personal projects", "проекты"}:
            kind = "project"
        # The contact header may contain an unlabelled personal site. Employer
        # and project sites later in the CV must not become a personal portfolio.
        if kind == "other" and (url in header or re.fullmatch(r"website|web ?site|сайт", label, re.I)):
            kind = "portfolio"
        value = {"url": url, "label": label or urlsplit(url).hostname or url, "kind": kind, "source": row.get("source", "resume_text")}
        if url not in found or (found[url]["kind"] == "other" and kind != "other"):
            found[url] = value
        if len(found) >= MAX_LINKS:
            break
    return list(found.values())


def contact_links(links: list[dict[str, str]]) -> dict[str, str | None]:
    result: dict[str, str | None] = {}
    for kind in ("linkedin", "github", "portfolio"):
        urls = list(dict.fromkeys(row["url"] for row in links if row["kind"] == kind))
        result[kind] = urls[0] if len(urls) == 1 else "" if kind == "portfolio" else None
    return result


def link_facts(links: list[dict[str, str]]) -> dict[str, str]:
    return {f"resume.link.{index}": f"{row['label']}: {row['url']}" for index, row in enumerate(links)}


def link_answer(question: str, links: list[dict[str, str]], *, multiple: bool = True) -> dict | None:
    q = " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", question).casefold()))
    if re.search(r"\b(?:api|scrap\w*|integration\w*|oauth|webhooks?|consent|agree|authorize|authorise)\b|соглас|разреш", q):
        return None
    link_words = bool(re.search(r"\blinks?\b|\burls?\b|\bprofiles?\b|\bwebsite\b|\brepositor|ссыл|профил|портфолио|сайт", q))
    kind = None
    if "linkedin" in q and (link_words or re.fullmatch(r"(?:your )?linkedin(?: optional|required)?", q)):
        kind = "linkedin"
    elif "github" in q and (link_words or re.fullmatch(r"(?:your )?github(?: optional|required)?", q)):
        kind = "repository" if re.search(r"repos?\b|repository|repositories|projects?\b|проект", q) else "github"
    elif re.search(r"\bportfolio\b|\bpersonal (?:website|site)\b|портфолио|личный сайт", q) or re.fullmatch(r"(?:(?:please )?(?:provide|enter|share|add) )?(?:your )?(?:website|web site|сайт)(?: url| link| optional|required)?", q):
        kind = "portfolio"
    elif "telegram" in q and (link_words or re.fullmatch(r"(?:your )?telegram(?: optional|required)?", q)):
        kind = "telegram"
    elif link_words and re.search(r"project|work sample|code sample|repositor|all.*links|link to|url for|проект|все.*ссыл|ссылка на", q):
        kind = "named"
    if kind is None:
        return None
    candidates = [row for row in links if row.get("kind") == kind]
    requested = {value for value in ("linkedin", "github", "portfolio", "telegram") if value in q}
    if "website" in q:
        requested.add("portfolio")
    if len(requested) > 1 and kind != "repository":
        candidates = [row for row in links if row["kind"] in requested]
        kind = "combined"
    if kind == "named":
        stop = {"link", "links", "website", "project", "projects", "please", "provide", "share", "your", "work", "samples", "code", "repository", "repositories", "the", "to", "a", "of", "all", "urls"}
        terms = set(q.split()) - stop
        candidates = [row for row in links if terms & set(re.findall(r"\w+", row["label"].casefold() + " " + row["url"].casefold()))]
        if not candidates and re.search(r"repositor|code sample", q):
            candidates = [row for row in links if row["kind"] == "repository"]
        elif not candidates and re.search(r"project|work sample|проект", q):
            candidates = [row for row in links if row["kind"] in {"project", "repository"}]
        if re.search(r"all.*links|все.*ссыл", q):
            candidates = links
    if not candidates or (len(candidates) > 1 and (not multiple or kind in {"linkedin", "github", "portfolio", "telegram"})):
        return {"answer": "", "evidence": [], "note": "В выбранном резюме нет однозначной ссылки для этого поля. Уточните её вручную."}
    selected = list({row["url"]: row for row in candidates}.values())
    answer = selected[0]["url"] if len(selected) == 1 else "\n".join(f"{row['label']}: {row['url']}" for row in selected)
    return {"answer": answer, "evidence": [f"resume.link.{links.index(row)}" for row in selected],
            "note": "Точная ссылка из выбранного резюме; адрес не сгенерирован моделью."}
