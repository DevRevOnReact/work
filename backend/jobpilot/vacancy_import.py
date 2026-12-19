"""Read one public posting. No browser, scripts, user credentials or application submission."""
import asyncio
import ipaddress
import json
import re
import socket
import zlib
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .linkedin_jobs import canonical_linkedin_url
from .sources import plain
from .vacancy_identity import canonical_url

MAX_BYTES = 2 * 1024 * 1024


class AmbiguousPosting(ValueError):
    pass


class Posting(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=2, max_length=300)
    company: str = Field(min_length=1, max_length=200)
    location: str = Field(default="", max_length=400)
    description: str = Field(min_length=40, max_length=40000)


    @field_validator("*")
    @classmethod
    def valid_text(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("invalid character")
        return value


def public_link(raw: str, *, transport: bool = False) -> str:
    raw = raw.strip()
    if not raw or len(raw) > 2000 or re.search(r"[\\\s\x00-\x1f\x7f]", raw):
        raise ValueError("invalid URL")
    url = urlsplit(raw)
    if url.scheme != "https" or not url.hostname or url.port not in (None, 443) or "@" in url.netloc:
        raise ValueError("invalid origin")
    host = url.hostname.encode("idna").decode("ascii").rstrip(".").lower()
    if (not re.fullmatch(r"(?:[a-z0-9][a-z0-9-]{0,62}\.)+[a-z][a-z0-9-]{1,62}", host)
            or host.endswith((".local", ".internal", ".localhost", ".home.arpa"))):
        raise ValueError("invalid host")
    if transport:
        return url._replace(netloc=host, fragment="").geturl()
    if host == "hh.ru" or host.endswith(".hh.ru"):
        if job_id := re.fullmatch(r"/vacancy/([0-9]+)/?", url.path):
            return f"https://hh.ru/vacancy/{job_id[1]}"
    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        job = parse_qs(url.query).get("currentJobId", [""])[0]
        if re.fullmatch(r"\d{5,20}", job):
            return f"https://www.linkedin.com/jobs/view/{job}"
        if "/jobs/view/" in url.path:
            return canonical_linkedin_url(raw)
    value = canonical_url(url._replace(netloc=host).geturl())
    if len(value) > 2000:
        raise ValueError("invalid URL")
    return value


async def public_address(host: str) -> str:
    records = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    addresses = [ipaddress.ip_address(item[4][0]) for item in records]
    if not addresses or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in addresses):
        raise ValueError("non-public address")
    return str(min(addresses, key=lambda address: address.version))


async def read_page(url: str) -> tuple[str, str]:
    # Resolve and pin every hop, preserving the original host for TLS verification.
    for _ in range(4):
        target = httpx.URL(public_link(url, transport=True))
        host = target.raw_host.decode("ascii")
        address = await public_address(host)
        headers = {"Host": host, "Accept-Encoding": "gzip, identity", "User-Agent": "JobPilot/1.0 (vacancy reader)"}
        async with httpx.AsyncClient(trust_env=False, timeout=6, follow_redirects=False) as client:
            async with client.stream("GET", target.copy_with(host=address), headers=headers,
                                     extensions={"sni_hostname": host}) as response:
                if response.has_redirect_location:
                    url = urljoin(str(target), response.headers["location"])
                    continue
                response.raise_for_status()
                mime = response.headers.get("content-type", "").split(";")[0].lower().strip()
                if mime not in {"text/html", "application/xhtml+xml", "application/json", "application/ld+json"}:
                    raise ValueError("unsupported page type")
                encoding = response.headers.get("content-encoding", "identity").lower().strip()
                if encoding not in {"identity", "gzip", "x-gzip"}:
                    raise ValueError("unsupported encoding")
                decoder = zlib.decompressobj(16 + zlib.MAX_WBITS) if encoding != "identity" else None
                data = bytearray()
                wire = 0
                async for chunk in response.aiter_raw():
                    wire += len(chunk)
                    if wire > MAX_BYTES:
                        raise ValueError("page too large")
                    if decoder:
                        try:
                            chunk = decoder.decompress(chunk, MAX_BYTES + 1 - len(data))
                        except zlib.error as exc:
                            raise ValueError("invalid gzip") from exc
                    data.extend(chunk)
                    if len(data) > MAX_BYTES:
                        raise ValueError("page too large")
                if decoder and (not decoder.eof or decoder.unused_data):
                    raise ValueError("invalid gzip")
                return data.decode(response.encoding or "utf-8", errors="replace"), mime
    raise ValueError("redirect limit")


def endpoint(url: str) -> str:
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    path = parsed.path.rstrip("/")
    if host == "hh.ru" and re.fullmatch(r"/vacancy/\d+", path):
        return "https://api.hh.ru/vacancies/" + path.split("/")[-1]
    if host == "jobs.smartrecruiters.com":
        match = re.fullmatch(r"/([a-zA-Z0-9_-]+)/(\d+)(?:-.*)?", path)
        if match:
            return f"https://api.smartrecruiters.com/v1/companies/{match[1]}/postings/{match[2]}"
    if host.endswith(".myworkdayjobs.com"):
        match = re.fullmatch(r"/(?:[a-z]{2}-[A-Z]{2}/)?([\w-]+)(/job/.+)", path)
        if match:
            return f"https://{host}/wday/cxs/{host.split('.')[0]}/{match[1]}{match[2]}"
    if host in {"boards.greenhouse.io", "job-boards.greenhouse.io", "boards.eu.greenhouse.io", "job-boards.eu.greenhouse.io"}:
        match = re.fullmatch(r"/([A-Za-z0-9_-]+)/jobs/(\d+)", path)
        if match:
            region = "eu." if ".eu." in host else ""
            return f"https://boards-api.{region}greenhouse.io/v1/boards/{match[1]}/jobs/{match[2]}"
    if host in {"jobs.lever.co", "jobs.eu.lever.co"}:
        match = re.fullmatch(r"/([A-Za-z0-9_-]+)/([A-Za-z0-9-]+)(?:/apply)?", path)
        if match:
            region = "eu." if ".eu." in host else ""
            return f"https://api.{region}lever.co/v0/postings/{match[1]}/{match[2]}?mode=json"
    if host == "www.linkedin.com" and re.fullmatch(r"/jobs/view/\d+", path):
        return "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/" + path.split("/")[-1]
    return url


def clean(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"\n\s*\n+", "\n", plain(value)).strip()


def schema_posting(data: Any) -> Posting | None:
    nodes = list(data) if isinstance(data, list) else [data]
    matches: list[dict[str, Any]] = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        entity = node.get("mainEntity")
        if isinstance(entity, dict):
            nodes.append(entity)
        graph = node.get("@graph")
        if isinstance(graph, list):
            nodes.extend(graph)
        matches.append(node)
    jobs = [item for item in matches if item.get("@type") == "JobPosting" or
            isinstance(item.get("@type"), list) and "JobPosting" in item["@type"]]
    if len(jobs) > 1:
        raise AmbiguousPosting("multiple postings")
    if not jobs:
        return None
    job = jobs[0]
    org = job.get("hiringOrganization")
    if isinstance(org, list):
        org = next(iter(org), None)
    if isinstance(org, dict) and not org.get("name") and org.get("@id"):
        org = next((o for o in matches if o.get("@id") == org["@id"] and o.get("name")), org)
    place = job.get("jobLocation")
    if isinstance(place, list):
        place = next(iter(place), {})
    address = place.get("address") if isinstance(place, dict) else None
    location = ""
    if isinstance(address, dict):
        location = ", ".join(clean(address.get(key)) for key in ("addressLocality", "addressRegion", "addressCountry")
                             if clean(address.get(key)))
    if job.get("jobLocationType") == "TELECOMMUTE":
        location = "Remote" + (f" · {location}" if location else "")
    parts: list[str] = []
    for key in ("description", "responsibilities", "qualifications", "skills", "experienceRequirements"):
        value = job.get(key)
        part = clean(", ".join(v for v in value if isinstance(v, str)) if isinstance(value, list) else value)
        if part and part.casefold() not in "\n".join(parts).casefold():
            parts.append(part)
    return Posting(title=clean(job.get("title") or job.get("name")), company=clean(org.get("name") if isinstance(org, dict) else org),
                   description="\n".join(parts), location=location)


def parse_page(text: str, mime: str, url: str) -> Posting:
    parsed = urlsplit(url)
    if mime.endswith("json"):
        obj = json.loads(text)
        if isinstance(obj, dict) and parsed.hostname == "api.hh.ru":
            if obj.get("archived") or str(obj.get("id")) != parsed.path.split("/")[-1]:
                raise ValueError("unavailable posting")
            return Posting(title=clean(obj.get("name")), company=clean((obj.get("employer") or {}).get("name")),
                           location=clean((obj.get("area") or {}).get("name")), description=clean(obj.get("description")))
        if isinstance(obj, dict) and parsed.hostname == "api.smartrecruiters.com":
            sections = (obj.get("jobAd") or {}).get("sections") or {}
            parts = [clean((sections.get(key) or {}).get("text")) for key in
                     ("jobDescription", "qualifications", "additionalInformation", "companyDescription")]
            return Posting(title=clean(obj.get("name")), company=clean((obj.get("company") or {}).get("name")),
                           location=clean((obj.get("location") or {}).get("fullLocation")), description="\n".join(parts))
        if isinstance(obj, dict) and (parsed.hostname or "").endswith(".myworkdayjobs.com") and "jobPostingInfo" in obj:
            info = obj["jobPostingInfo"]
            return Posting(title=clean(info.get("title")), company=clean(info.get("company")) or (parsed.hostname or "").split(".")[0],
                           location=clean(info.get("location")), description=clean(info.get("jobDescription")))
        if isinstance(obj, dict) and parsed.hostname in {"boards-api.greenhouse.io", "boards-api.eu.greenhouse.io"}:
            board, job_id = parsed.path.split("/")[3::2]
            if str(obj.get("id", job_id)) != job_id:
                raise ValueError("different job")
            location = obj.get("location") or {}
            return Posting(title=clean(obj.get("title")), company=clean(obj.get("company_name")) or board,
                           location=clean(location.get("name")) if isinstance(location, dict) else "",
                           description=clean(obj.get("content")))
        if isinstance(obj, dict) and parsed.hostname in {"api.lever.co", "api.eu.lever.co"}:
            sections = [clean(obj.get("descriptionPlain") or obj.get("description"))]
            lists = obj.get("lists")
            for item in lists if isinstance(lists, list) else []:
                if isinstance(item, dict):
                    sections.extend([clean(item.get("text")), clean(item.get("content"))])
            sections.append(clean(obj.get("additionalPlain") or obj.get("additional")))
            categories = obj.get("categories")
            return Posting(title=clean(obj.get("text")), company=parsed.path.split("/")[3],
                           location=clean(categories.get("location")) if isinstance(categories, dict) else "",
                           description="\n".join(sections))
        posting = schema_posting(obj)
        if posting:
            return posting
        raise ValueError("no posting")
    soup = BeautifulSoup(text, "html.parser")
    found = []
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            posting = schema_posting(json.loads(script.get_text()))
        except AmbiguousPosting:
            raise
        except (ValueError, RecursionError):
            continue
        if posting:
            found.append(posting)
    if len(found) > 1 and any(item != found[0] for item in found):
        raise AmbiguousPosting("multiple postings")
    if found:
        return found[0]

    def extract(selector: str) -> str:
        for key in selector.split(", "):
            tag = soup.select_one(key)
            if tag:
                value = tag.get_text(" ", strip=True) or str(tag.get("content", "")).strip()
                if value:
                    return value
        return ""

    if parsed.hostname in {"boards.greenhouse.io", "job-boards.greenhouse.io",
                            "boards.eu.greenhouse.io", "job-boards.eu.greenhouse.io"}:
        match = re.fullmatch(r"/([A-Za-z0-9_-]+)/jobs/([0-9]+)/?", parsed.path)
        body = soup.select_one(".job__description, #app_body #content, #content")
        if match and body and not soup.select_one(".closed-job, .job-posts"):
            company = extract('.company-name, [itemprop="hiringOrganization"], meta[property="og:site_name"]')
            if not company or "greenhouse" in company.casefold():
                title = extract("title")
                company = title.rsplit(" at ", 1)[-1] if " at " in title else match[1]
            return Posting(title=extract(".job__title h1, h1.app-title, h1"), company=company.removeprefix("at "),
                           location=extract(".job__location, .location"), description=clean(str(body)))

    description = soup.select_one('[data-automation-id="jobPostingDescription"], [data-testid="job-description"], '
                                  '.job-description__content, .vacancy-description, .jobs-description__content, '
                                  '[data-qa="vacancy-description"], [itemprop="description"], .show-more-less-html__markup, '
                                  '#jobDescriptionText, .job-description, .jobDescription, #job-description, .posting-description')
    if not description or soup.select_one(".closed-job"):
        raise ValueError("no vacancy description")
    return Posting(title=extract('[data-qa="vacancy-title"], .top-card-layout__title, [itemprop="title"], h1, meta[property="og:title"]'),
                   company=extract('[data-qa="vacancy-company-name"], .topcard__org-name-link, .company-name, '
                                   '[itemprop="hiringOrganization"], meta[property="og:site_name"]') or parsed.hostname or "",
                   location=extract('[data-qa="vacancy-view-location"], .topcard__flavor--bullet, .job-location'),
                   description=clean(str(description)))


async def fetch_posting(url: str) -> Posting:
    target = endpoint(url)
    if target.startswith("https://boards-api.eu.greenhouse.io/"):
        # Greenhouse EU links can also be served by the shared public board API.
        # Keep the exact board and numeric posting ID through all fallbacks.
        shared = target.replace("boards-api.eu.greenhouse.io", "boards-api.greenhouse.io", 1)
        for source in (target, url, shared):
            try:
                async with asyncio.timeout(5):
                    text, mime = await read_page(source)
                    if source == shared:
                        obj = json.loads(text)
                        if not isinstance(obj, dict) or str(obj.get("id")) != target.split("/")[-1]:
                            raise ValueError("different job")
                        absolute = urlsplit(str(obj.get("absolute_url", "")))
                        if absolute.path.rstrip("/") != urlsplit(url).path.rstrip("/"):
                            raise ValueError("different board")
                    return parse_page(text, mime, source)
            except (httpx.HTTPError, OSError, ValueError, LookupError, RecursionError, AttributeError, TypeError):
                if source == shared:
                    raise
    async with asyncio.timeout(15):
        try:
            async with asyncio.timeout(7):
                text, mime = await read_page(target)
                return parse_page(text, mime, target)
        except AmbiguousPosting:
            raise
        except (httpx.HTTPError, OSError, ValueError, LookupError, RecursionError, AttributeError, TypeError, IndexError):
            if target != url:
                text, mime = await read_page(url)
                return parse_page(text, mime, url)
            # Some Ashby pages serve only an application shell. Match the exact
            # job in the public board instead of assuming its first listing.
            parsed = urlsplit(url)
            match = re.fullmatch(r"/([A-Za-z0-9_-]+)/([A-Za-z0-9-]+)(?:/application)?", parsed.path)
            if parsed.hostname != "jobs.ashbyhq.com" or not match:
                raise
        board, job_id = match.groups()
        payload, _ = await read_page(f"https://api.ashbyhq.com/posting-api/job-board/{board}")
        data = json.loads(payload)
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
            raise ValueError("invalid job board")
        for row in data["jobs"]:
            if not isinstance(row, dict) or not row.get("isListed", True):
                continue
            job_url = urlsplit(str(row.get("jobUrl", "")))
            if job_url.hostname == parsed.hostname and job_url.path.rstrip("/") == f"/{board}/{job_id}":
                return Posting(title=clean(row.get("title")), company=board, location=clean(row.get("location")),
                               description=clean(row.get("descriptionPlain") or row.get("descriptionHtml")))
        raise ValueError("job not found")
