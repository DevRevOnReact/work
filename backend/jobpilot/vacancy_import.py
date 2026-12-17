"""Read one public posting. No browser, scripts, user credentials or application submission."""
import asyncio
import ipaddress
import json
import re
import socket
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .linkedin_jobs import canonical_linkedin_url
from .sources import plain
from .vacancy_identity import canonical_url

MAX_BYTES = 2 * 1024 * 1024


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
        headers = {"Host": host, "Accept-Encoding": "identity", "User-Agent": "JobPilot/1.0 (vacancy reader)"}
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
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise ValueError("compressed response")
                data = bytearray()
                async for chunk in response.aiter_raw():
                    if len(data) + len(chunk) > MAX_BYTES:
                        raise ValueError("page too large")
                    data.extend(chunk)
                return data.decode(response.encoding or "utf-8", errors="replace"), mime
    raise ValueError("redirect limit")


def endpoint(url: str) -> str:
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    path = parsed.path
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
    nodes = data if isinstance(data, list) else [data]
    matches: list[dict[str, Any]] = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        graph = node.get("@graph")
        if isinstance(graph, list):
            matches.extend(item for item in graph if isinstance(item, dict))
        matches.append(node)
    jobs = [item for item in matches if item.get("@type") == "JobPosting" or
            isinstance(item.get("@type"), list) and "JobPosting" in item["@type"]]
    if len(jobs) != 1:
        return None
    job = jobs[0]
    org = job.get("hiringOrganization")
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
    return Posting(title=clean(job.get("title")), company=clean(org.get("name") if isinstance(org, dict) else org),
                   description=clean(job.get("description")), location=location)


def parse_page(text: str, mime: str, url: str) -> Posting:
    parsed = urlsplit(url)
    if mime.endswith("json"):
        obj = json.loads(text)
        if isinstance(obj, dict) and parsed.hostname in {"boards-api.greenhouse.io", "boards-api.eu.greenhouse.io"}:
            location = obj.get("location") or {}
            return Posting(title=clean(obj.get("title")), company=clean(obj.get("company_name")) or parsed.path.split("/")[3],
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
        except (ValueError, RecursionError):
            continue
        if posting:
            found.append(posting)
    if len(found) > 1:
        raise ValueError("multiple postings")
    if found:
        return found[0]

    def extract(selector: str) -> str:
        tag = soup.select_one(selector)
        return tag.get_text(" ", strip=True) if tag else ""

    description = soup.select_one('[data-qa="vacancy-description"], [itemprop="description"], .show-more-less-html__markup, '
                                  '#jobDescriptionText, .job-description, .jobDescription, #job-description, .posting-description')
    if not description or soup.select_one(".closed-job"):
        raise ValueError("no vacancy description")
    return Posting(title=extract('[data-qa="vacancy-title"], .top-card-layout__title, h1, [itemprop="title"]'),
                   company=extract('[data-qa="vacancy-company-name"], .topcard__org-name-link, .company-name, '
                                   '[itemprop="hiringOrganization"]') or parsed.hostname or "",
                   location=extract('[data-qa="vacancy-view-location"], .topcard__flavor--bullet, .job-location'),
                   description=clean(str(description)))


async def fetch_posting(url: str) -> Posting:
    target = endpoint(url)
    async with asyncio.timeout(12):
        text, mime = await read_page(target)
        try:
            return parse_page(text, mime, target)
        except ValueError:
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
