import asyncio
import html
import json
from pathlib import Path
import re
from datetime import datetime, timezone
from typing import Any, Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import httpx
from bs4 import BeautifulSoup
from .domain import JobInput


def plain(value: str) -> str:
    soup = BeautifulSoup(html.unescape(value), "html.parser")
    for tag in soup.find_all(["p", "li", "h1", "h2", "h3", "h4", "br", "div"]):
        tag.insert_before("\n")
        tag.append("\n")
    return re.sub(r"[^\S\n]+", " ", soup.get_text(" ", strip=False)).strip()


def canonical(url: str) -> str:
    p = urlsplit(url)
    query = [
        (k, v)
        for k, v in parse_qsl(p.query)
        if not k.startswith("utm_") and k not in {"source", "ref", "referrer"}
    ]
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), urlencode(sorted(query)), ""))


def date(value: str | int | None) -> datetime | None:
    if not value:
        return None
    if isinstance(value, int):
        return datetime.fromtimestamp(value / 1000, timezone.utc)
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class SourceAdapter(Protocol):
    async def fetch(self, board: str, company: str) -> list[JobInput]: ...


class PublicFeed:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.diagnostics: dict[str, Any] = {"complete": True, "pages": 0, "requests": 0, "stops": []}
        self.page_budget = 30
        self.request_budget = 36
        self.per_query_pages = 5
        self.search_plan: list[dict[str, str]] | None = None

    async def get(self, url: str) -> Any:
        for attempt in range(3):
            try:
                if self.diagnostics["requests"] >= self.request_budget:
                    self.diagnostics["complete"] = False
                    self.diagnostics["stops"].append({"reason": "request_budget"})
                    raise ValueError("Source HTTP request budget exhausted")
                self.diagnostics["requests"] += 1
                response = await self.client.get(url, timeout=30)
                response.raise_for_status()
                return response.json()
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                # Retry temporary upstream/network failures only. In particular,
                # never retry 429 early or hide a missing/forbidden board.
                transient = (not isinstance(exc, httpx.HTTPStatusError)
                             or exc.response.status_code in {500, 502, 503, 504})
                if not transient or attempt == 2:
                    raise
                await asyncio.sleep(2 ** attempt)

    def validate(self, board: str) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", board):
            raise ValueError("Use a board slug, not a URL")


class GreenhouseSource(PublicFeed):
    async def fetch(self, board: str, company: str) -> list[JobInput]:
        self.validate(board)
        data = await self.get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true")
        return [
            JobInput(
                provider="greenhouse",
                external_id=f"{board}:{j['id']}",
                # Some employers still publish HTTP/custom non-web links (e.g. CircleCI).
                # The official ATS URL is a stable HTTPS fallback for the same job ID.
                canonical_url=canonical(j["absolute_url"] if urlsplit(j["absolute_url"]).scheme == "https"
                                        else f"https://boards.greenhouse.io/{board}/jobs/{j['id']}"),
                company=company,
                title=j["title"],
                location=j.get("location", {}).get("name", ""),
                description=plain(j.get("content", "")),
                # updated_at is NOT publication time. Never pretend old jobs are fresh.
                published_at=date(j.get("first_published")),
            )
            for j in data["jobs"]
        ]


class AshbySource(PublicFeed):
    async def fetch(self, board: str, company: str) -> list[JobInput]:
        self.validate(board)
        data = await self.get(
            f"https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true"
        )
        return [
            JobInput(
                provider="ashby",
                external_id=f"{board}:{j['jobUrl'].rstrip('/').split('/')[-1]}",
                canonical_url=canonical(j["applyUrl"]),
                company=company,
                title=j["title"],
                location=((j.get("workplaceType") or ("Remote" if j.get("isRemote") else "")) + " · ")
                + (j.get("location") or ""),
                description=j.get("descriptionPlain") or plain(j.get("descriptionHtml") or ""),
                salary=(j.get("compensation") or {}).get("compensationTierSummary"),
                published_at=date(j.get("publishedAt")),
            )
            for j in data["jobs"]
            if j.get("isListed", True)
        ]


class LeverSource(PublicFeed):
    async def fetch(self, board: str, company: str) -> list[JobInput]:
        self.validate(board)
        output: list[JobInput] = []
        skip = 0
        seen: set[str] = set()
        while True:
            if self.diagnostics["pages"] >= self.page_budget or self.diagnostics["requests"] >= self.request_budget:
                self.diagnostics["complete"] = False
                self.diagnostics["stops"].append({"reason": "page_budget"})
                return output
            data = await self.get(f"https://api.lever.co/v0/postings/{board}?mode=json&limit=100&skip={skip}")
            self.diagnostics["pages"] += 1
            ids = {str(j["id"]) for j in data}
            if ids and ids <= seen:
                self.diagnostics["complete"] = False
                self.diagnostics["stops"].append({"reason": "repeated_page"})
                return output
            seen.update(ids)
            for j in data:
                description = j.get("descriptionPlain") or plain(j.get("description", ""))
                description += " " + " ".join(
                    plain(x.get("text", "") + " " + x.get("content", "")) for x in j.get("lists", [])
                )
                description += " " + plain(j.get("additional", ""))
                salary = j.get("salaryRange") or {}
                output.append(
                    JobInput(
                        provider="lever",
                        external_id=f"{board}:{j['id']}",
                        canonical_url=canonical(j["applyUrl"]),
                        company=company,
                        title=j["text"],
                        location=f"{j.get('workplaceType', '')} · {j.get('categories', {}).get('location', '')}",
                        description=description,
                        salary=f"{salary.get('min')}–{salary.get('max')} {salary.get('currency')} / {salary.get('interval')}"
                        if salary
                        else None,
                        published_at=date(j.get("createdAt")),
                    )
                )
            if len(data) < 100:
                self.diagnostics["stops"].append({"reason": "exhausted"})
                return output
            skip += 100
            if skip > 10000:
                raise ValueError("Feed pagination exceeded safety bound")


class RemotiveSource(PublicFeed):
    async def fetch(self, board: str, company: str) -> list[JobInput]:
        # One shared request across searches; six-hour disk cache survives restarts.
        from .config import settings
        from time import time
        cache = settings().data_dir / "remotive-feed.json"
        data = None
        try:
            cached = json.loads(cache.read_text(encoding="utf-8"))
            if time() - cached["fetched_at"] < 6 * 3600:
                data = cached["data"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        if data is None:
            data = await self.get("https://remotive.com/api/remote-jobs")
            cache.parent.mkdir(parents=True, exist_ok=True)
            temporary = cache.with_suffix(".tmp")
            temporary.write_text(json.dumps({"fetched_at": time(), "data": data}), encoding="utf-8")
            temporary.replace(cache)
        return [
            JobInput(provider="remotive", external_id=str(j["id"]), canonical_url=canonical(j["url"]),
                     company=j["company_name"], title=j["title"],
                     location="Remote · " + (j.get("candidate_required_location") or "Location unspecified"),
                     description="Source: Remotive. " + plain(j.get("description", "")) + " " + (j.get("job_type") or ""),
                     salary=j.get("salary") or None, published_at=date(j.get("publication_date")))
            for j in data["jobs"]
        ]


class ArbeitnowSource(PublicFeed):
    REQUEST_INTERVAL = 1.0

    async def fetch(self, board: str, company: str) -> list[JobInput]:
        from .config import settings
        from time import time
        cache = settings().data_dir / "arbeitnow-feed.json"
        try:
            saved = json.loads(cache.read_text(encoding="utf-8"))
            if time() - saved["fetched_at"] < 3600:
                self.diagnostics = {**saved["diagnostics"], "cached": True}
                return [JobInput.model_validate(job) for job in saved["jobs"]]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        output: list[JobInput] = []
        # A bounded set of pages from a fixed host; never follow untrusted next URLs.
        seen: set[str] = set()
        for page in range(1, self.page_budget + 1):
            if self.diagnostics["requests"] >= self.request_budget:
                self.diagnostics["complete"] = False
                self.diagnostics["stops"].append({"reason": "request_budget"})
                break
            if page > 1:
                await asyncio.sleep(self.REQUEST_INTERVAL)
            try:
                data = await self.get(f"https://www.arbeitnow.com/api/job-board-api?page={page}")
            except (httpx.HTTPError, ValueError) as exc:
                if not output:
                    raise
                self.diagnostics["complete"] = False
                status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                self.diagnostics["stops"].append({"reason": "rate_limited" if status == 429 else "upstream_error", "page": page})
                break
            self.diagnostics["pages"] += 1
            ids = {j["slug"] for j in data["data"]}
            if not ids or ids <= seen:
                if ids:
                    self.diagnostics["complete"] = False
                self.diagnostics["stops"].append({"reason": "exhausted" if not ids else "repeated_page"})
                break
            seen.update(ids)
            for j in data["data"]:
                output.append(JobInput(
                    provider="arbeitnow", external_id=j["slug"], canonical_url=canonical(j["url"]),
                    company=j["company_name"], title=j["title"],
                    location=("Remote · " if j.get("remote") else "") + (j.get("location") or ""),
                    description=plain(j.get("description", "")) + " " + " ".join(j.get("job_types") or []),
                    published_at=datetime.fromtimestamp(j["created_at"], timezone.utc) if j.get("created_at") else None,
                ))
            if not data.get("links", {}).get("next"):
                self.diagnostics["stops"].append({"reason": "exhausted"})
                break
            if page == self.page_budget:
                self.diagnostics["complete"] = False
                self.diagnostics["stops"].append({"reason": "page_budget"})
        cache.parent.mkdir(parents=True, exist_ok=True)
        temporary = cache.with_suffix(".tmp")
        temporary.write_text(json.dumps({"fetched_at": time(), "jobs": [job.model_dump(mode="json") for job in output],
                                          "diagnostics": self.diagnostics}), encoding="utf-8")
        temporary.replace(cache)
        return output


class HimalayasSource(PublicFeed):
    """Bounded keyword searches, shared disk cache and unchanged application links."""
    QUERIES = ("frontend", "react", "full stack", "ai engineer", "python")
    MAX_PAGES = 30  # Absolute safety bound; the editable per-query budget is normally five.
    REQUEST_INTERVAL = 6.0

    async def fetch(self, board: str, company: str, *, country: str = "") -> list[JobInput]:
        import hashlib
        from time import time
        from .config import settings
        self.validate(board)
        from .search_policy import SearchPolicy
        plan = self.search_plan if self.search_plan is not None else (SearchPolicy(geography=[country]).plan() if board == "remote" else
                                   [{"direction": "custom", "query": board.replace("-", " "), "country": country}])
        if not plan:
            self.diagnostics["stops"].append({"reason": "no_queries"})
            return []
        signature = json.dumps([plan, self.page_budget, self.per_query_pages, self.request_budget], sort_keys=True)
        cache = settings().data_dir / ("himalayas-" + board + "-" + hashlib.sha256(signature.encode()).hexdigest()[:12] + ".json")
        data = None
        try:
            saved = json.loads(cache.read_text(encoding="utf-8"))
            if time() - saved["fetched_at"] < 3600:
                data = saved["jobs"]
                self.diagnostics = {**saved.get("diagnostics", self.diagnostics), "cached": True}
        except (OSError, ValueError, KeyError, TypeError):
            pass
        if data is None:
            jobs: dict[str, Any] = {}
            active = list(enumerate(plan))
            seen: dict[int, set[str]] = {index: set() for index, _ in active}
            for page in range(1, min(self.MAX_PAGES, self.per_query_pages) + 1):
                following: list[tuple[int, dict[str, str]]] = []
                for index, row in active:
                    if self.diagnostics["pages"] >= self.page_budget or self.diagnostics["requests"] >= self.request_budget:
                        self.diagnostics["complete"] = False
                        self.diagnostics["stops"].append({**row, "reason": "request_budget" if self.diagnostics["requests"] >= self.request_budget else "page_budget"})
                        continue
                    if self.diagnostics["requests"]:
                        await asyncio.sleep(self.REQUEST_INTERVAL)
                    params: dict[str, str | int] = {"q": row["query"], "sort": "recent", "page": page, "ai_training": "hide"}
                    if row["country"]:
                        params["country"] = row["country"]
                    try:
                        payload = await self.get("https://himalayas.app/jobs/api/search?" + urlencode(params))
                    except (httpx.HTTPError, ValueError) as exc:
                        if not jobs:
                            raise
                        self.diagnostics["complete"] = False
                        self.diagnostics["stops"].append({**row, "reason": "upstream_error", "error": type(exc).__name__})
                        active = []
                        following = []
                        break
                    batch = payload["jobs"]
                    self.diagnostics["pages"] += 1
                    ids = {job["guid"] for job in batch}
                    reason = "exhausted" if not ids else "repeated_page" if ids <= seen[index] else ""
                    if reason:
                        if reason == "repeated_page":
                            self.diagnostics["complete"] = False
                        self.diagnostics["stops"].append({**row, "page": page, "reason": reason})
                        continue
                    seen[index].update(ids)
                    for job in batch:
                        jobs[job["guid"]] = job
                    if page == min(self.MAX_PAGES, self.per_query_pages):
                        self.diagnostics["complete"] = False
                        self.diagnostics["stops"].append({**row, "page": page, "reason": "per_query_page_budget"})
                    else:
                        following.append((index, row))
                active = following
                if not active:
                    break
            data = list(jobs.values())
            cache.parent.mkdir(parents=True, exist_ok=True)
            temporary = cache.with_suffix(".tmp")
            temporary.write_text(json.dumps({"fetched_at": time(), "jobs": data, "diagnostics": self.diagnostics}), encoding="utf-8")
            temporary.replace(cache)
        return self.parse_list(data)

    @staticmethod
    def parse_list(data: list[dict[str, Any]]) -> list[JobInput]:
        output = []
        for job in data:
            expiry = datetime.fromtimestamp(job["expiryDate"], timezone.utc)
            if expiry <= datetime.now(timezone.utc):
                continue
            guid = job["guid"]
            apply = job["applicationLink"]
            if urlsplit(guid).hostname != "himalayas.app" or urlsplit(guid).scheme != "https":
                raise ValueError("Himalayas returned an invalid source URL")
            if urlsplit(apply).scheme != "https" or not urlsplit(apply).hostname:
                raise ValueError("Himalayas returned an invalid application URL")
            countries = job.get("locationRestrictions") or []
            offsets = job.get("timezoneRestrictions") or []
            salary = None
            if job.get("minSalary") is not None or job.get("maxSalary") is not None:
                salary = (f"{job.get('minSalary') or ''}–{job.get('maxSalary') or ''} " +
                          f"{job.get('currency', '')} / {job.get('salaryPeriod') or 'annual'}")
            output.append(JobInput(provider="himalayas", external_id=guid,
                canonical_url=guid, application_url=apply, company=job["companyName"], title=job["title"],
                location="Remote · " + (", ".join(countries) if countries else "Worldwide"),
                description=plain(job.get("description") or job.get("excerpt") or ""),
                salary=salary, published_at=None, updated_at=datetime.fromtimestamp(job["pubDate"], timezone.utc),
                description_complete=bool(job.get("description")),
                publication_kind="updated", expires_at=expiry, remote_countries=countries,
                remote_timezone_offsets=offsets))
        return output


from .linkedin_source import LinkedInSource  # noqa: E402

ADAPTERS: dict[str, type[GreenhouseSource | AshbySource | LeverSource | RemotiveSource | ArbeitnowSource | HimalayasSource | LinkedInSource]] = {
    "greenhouse": GreenhouseSource,
    "ashby": AshbySource,
    "lever": LeverSource,
    "remotive": RemotiveSource,
    "arbeitnow": ArbeitnowSource,
    "himalayas": HimalayasSource,
    "linkedin": LinkedInSource,
}

# Public employer boards, not an internet-wide search index. These are high-
# signal technology employers with public feeds on supported ATS platforms.
# Users can add any supported employer board and disable individual suggestions.
STARTER_SOURCES = [
    # Greenhouse
    {"provider": "greenhouse", "board": "stripe", "company": "Stripe"},
    {"provider": "greenhouse", "board": "figma", "company": "Figma"},
    {"provider": "greenhouse", "board": "datadog", "company": "Datadog"},
    {"provider": "greenhouse", "board": "airbnb", "company": "Airbnb"},
    {"provider": "greenhouse", "board": "cloudflare", "company": "Cloudflare"},
    {"provider": "greenhouse", "board": "reddit", "company": "Reddit"},
    {"provider": "greenhouse", "board": "discord", "company": "Discord"},
    {"provider": "greenhouse", "board": "coinbase", "company": "Coinbase"},
    {"provider": "greenhouse", "board": "duolingo", "company": "Duolingo"},
    {"provider": "greenhouse", "board": "dropbox", "company": "Dropbox"},
    {"provider": "greenhouse", "board": "twilio", "company": "Twilio"},
    {"provider": "greenhouse", "board": "instacart", "company": "Instacart"},
    {"provider": "greenhouse", "board": "lyft", "company": "Lyft"},
    {"provider": "greenhouse", "board": "pinterest", "company": "Pinterest"},
    {"provider": "greenhouse", "board": "okta", "company": "Okta"},
    {"provider": "greenhouse", "board": "mongodb", "company": "MongoDB"},
    {"provider": "greenhouse", "board": "elastic", "company": "Elastic"},
    {"provider": "greenhouse", "board": "brex", "company": "Brex"},
    {"provider": "greenhouse", "board": "vercel", "company": "Vercel"},
    {"provider": "greenhouse", "board": "scaleai", "company": "Scale AI"},
    {"provider": "greenhouse", "board": "waymo", "company": "Waymo"},
    {"provider": "greenhouse", "board": "doordashusa", "company": "DoorDash"},
    {"provider": "greenhouse", "board": "asana", "company": "Asana"},
    # Ashby
    {"provider": "ashby", "board": "openai", "company": "OpenAI"},
    {"provider": "ashby", "board": "anthropic", "company": "Anthropic"},
    {"provider": "ashby", "board": "ramp", "company": "Ramp"},
    {"provider": "ashby", "board": "notion", "company": "Notion"},
    {"provider": "ashby", "board": "linear", "company": "Linear"},
    {"provider": "ashby", "board": "perplexity", "company": "Perplexity"},
    {"provider": "ashby", "board": "cursor", "company": "Cursor"},
    {"provider": "ashby", "board": "replit", "company": "Replit"},
    {"provider": "ashby", "board": "cerebras", "company": "Cerebras"},
    {"provider": "ashby", "board": "deel", "company": "Deel"},
    {"provider": "ashby", "board": "mercury", "company": "Mercury"},
    {"provider": "ashby", "board": "vanta", "company": "Vanta"},
    {"provider": "ashby", "board": "modal", "company": "Modal"},
    {"provider": "ashby", "board": "elevenlabs", "company": "ElevenLabs"},
    {"provider": "ashby", "board": "suno", "company": "Suno"},
    # Lever
    {"provider": "greenhouse", "board": "gitlab", "company": "GitLab"},
    {"provider": "ashby", "board": "ashby", "company": "Ashby"},
    {"provider": "lever", "board": "palantir", "company": "Palantir"},
    {"provider": "lever", "board": "flexport", "company": "Flexport"},
    {"provider": "lever", "board": "robinhood", "company": "Robinhood"},
    {"provider": "lever", "board": "foursquare", "company": "Foursquare"},
    {"provider": "lever", "board": "mixpanel", "company": "Mixpanel"},
]

# The verified catalog is generated by scripts/load_global_sources.py.
_catalog = Path(__file__).with_name("starter_catalog.json")
if _catalog.exists():
    STARTER_SOURCES = json.loads(_catalog.read_text(encoding="utf-8"))
STARTER_SOURCES += [
    {"provider": "linkedin", "board": "public", "company": "LinkedIn · публичные вакансии"},
    {"provider": "himalayas", "board": "remote", "company": "Himalayas · remote jobs"},
    {"provider": "remotive", "board": "all", "company": "Remotive · международные удалённые вакансии"},
    {"provider": "arbeitnow", "board": "all", "company": "Arbeitnow · компании Европы"},
]
