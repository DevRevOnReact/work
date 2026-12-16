"""Bounded discovery from public LinkedIn pages, without a member session."""
import asyncio
import json
from collections import deque
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import monotonic
from typing import Any
from urllib.parse import urlencode

import httpx
from bs4 import BeautifulSoup

from .domain import JobInput, Profile
from .linkedin_jobs import LinkedInJob, canonical_linkedin_url


class LinkedInSource:
    REQUEST_INTERVAL = 2.0
    _blocked_until = 0.0

    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.page_budget = 30
        self.request_budget = 36
        self.per_query_pages = 5
        self.search_plan: list[dict[str, str]] | None = None
        self.profile: Profile | None = None
        self.title_filter = ""
        self.work_mode = ""
        self.posted_days = 30
        self.diagnostics: dict[str, Any] = {"complete": True, "pages": 0, "requests": 0, "stops": []}

    async def page(self, url: str) -> str:
        remaining = type(self)._blocked_until - monotonic()
        if remaining > 0:
            self.diagnostics["retry_after_seconds"] = round(remaining)
            raise ValueError("LinkedIn: действует пауза после ограничения запросов; повторите позже")
        if self.diagnostics["requests"]:
            await asyncio.sleep(self.REQUEST_INTERVAL)
        self.diagnostics["requests"] += 1
        response = await self.client.get(url, timeout=20, follow_redirects=False)
        if response.status_code in {429, 999}:
            delay = 900.0
            retry = response.headers.get("Retry-After", "")
            try:
                delay = max(delay, float(retry))
            except ValueError:
                try:
                    delay = max(delay, (parsedate_to_datetime(retry) - datetime.now(UTC)).total_seconds())
                except (ValueError, TypeError, OverflowError):
                    pass
            type(self)._blocked_until = monotonic() + delay
            self.diagnostics["retry_after_seconds"] = round(delay)
        response.raise_for_status()
        if response.is_redirect:
            raise ValueError("LinkedIn: публичная страница требует входа или недоступна")
        return response.text

    def stop(self, reason: str, **values: Any) -> None:
        self.diagnostics["complete"] = False
        self.diagnostics["stops"].append({"reason": reason, **values})

    async def fetch(self, board: str, company: str) -> list[JobInput]:
        from .search_policy import SearchPolicy
        from .title_match import match_title
        from .searches import matches_title
        plan = self.search_plan if self.search_plan is not None else SearchPolicy().plan()
        if self.work_mode == "remote":
            expanded = []
            seen_queries = set()
            for row in plan:
                for country in (row["country"], ""):
                    key = row["query"], country
                    if key not in seen_queries:
                        expanded.append({**row, "country": country})
                        seen_queries.add(key)
            plan = expanded
        # Fetch several queries before deep pagination. Reserve most HTTP calls
        # for live descriptions; search cards alone cannot establish a match.
        search_budget = min(self.page_budget, max(1, self.request_budget // 3))
        candidates: set[str] = set()
        pending: dict[int, deque[str]] = {}
        active = list(enumerate(plan))
        seen: dict[int, set[str]] = {index: set() for index, _ in active}
        output: list[JobInput] = []

        async def verify(url: str) -> None:
            try:
                identity = url.rsplit("/", 1)[-1]
                html = await self.page("https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/" + identity)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in {404, 410}:
                    self.diagnostics["stops"].append({"reason": "closed", "url": url})
                    return
                raise
            try:
                output.append(self.parse_detail(html, url, datetime.now(UTC)))
            except ValueError:
                self.stop("unverified_detail", url=url)

        phase = "search"
        try:
            for page in range(self.per_query_pages):
                following = []
                for index, row in active:
                    if self.diagnostics["pages"] >= search_budget:
                        self.stop("page_budget", query=row["query"])
                        continue
                    params: dict[str, str | int] = {"keywords": row["query"], "location": row["country"] or "Worldwide",
                        "start": page * 25, "sortBy": "DD"}
                    if self.posted_days:
                        params["f_TPR"] = f"r{self.posted_days * 86400}"
                    if self.work_mode:
                        params["f_WT"] = {"remote": "2", "hybrid": "3", "onsite": "1"}[self.work_mode]
                    phase = "search"
                    html = await self.page("https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?" + urlencode(params))
                    self.diagnostics["pages"] += 1
                    soup = BeautifulSoup(html, "html.parser")
                    cards = soup.select(".base-card")
                    if not cards and html.strip() and not soup.select(".no-results, .jobs-search-no-results-banner"):
                        raise ValueError("LinkedIn: формат публичной выдачи не распознан")
                    ids = set()
                    for card in cards:
                        link = card.select_one("a.base-card__full-link")
                        title = card.select_one(".base-search-card__title")
                        if not link or not title:
                            continue
                        try:
                            url = canonical_linkedin_url(str(link.get("href", "")))
                        except ValueError:
                            continue
                        ids.add(url)
                        name = title.get_text(" ", strip=True)
                        if url in candidates or not matches_title(name, self.title_filter):
                            continue
                        if self.profile and match_title(name, self.profile)["status"] != "matched":
                            continue
                        candidates.add(url)
                        pending.setdefault(index, deque()).append(url)
                    # Verify one result per page up front. A later throttle must
                    # not discard already checked listings or trigger retries.
                    if pending.get(index) and self.diagnostics["requests"] < self.request_budget:
                        phase = "detail"
                        await verify(pending[index].popleft())
                    if not ids or ids <= seen[index]:
                        if ids:
                            self.stop("repeated_page", query=row["query"])
                        continue
                    seen[index].update(ids)
                    if page + 1 < self.per_query_pages:
                        following.append((index, row))
                    else:
                        self.stop("per_query_page_budget", query=row["query"])
                active = following
                if not active:
                    break
            # Share remaining detail requests across queries, not just the
            # first long page of the most generic search.
            while any(pending.values()) and self.diagnostics["requests"] < self.request_budget:
                for queue in pending.values():
                    if queue and self.diagnostics["requests"] < self.request_budget:
                        phase = "detail"
                        await verify(queue.popleft())
            if any(pending.values()):
                self.stop("detail_budget")
        except (httpx.HTTPError, ValueError) as exc:
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            self.stop(f"{phase}_unavailable", error=type(exc).__name__, status=status)
            if not output:
                raise
        self.diagnostics["discovered"] = len(candidates)
        self.diagnostics["verified"] = len(output)
        if candidates and not output and any(s["reason"] != "closed" for s in self.diagnostics["stops"]):
            raise ValueError("LinkedIn: описания найденных вакансий не удалось проверить")
        return output

    @staticmethod
    def parse_detail(html: str, url: str, verified_at: datetime) -> JobInput:
        from .sources import plain
        soup = BeautifulSoup(html, "html.parser")
        if soup.select_one(".closed-job"):
            raise ValueError("LinkedIn: вакансия закрыта")
        structured: dict[str, Any] = {}
        for script in soup.select('script[type="application/ld+json"]'):
            try:
                data = json.loads(script.get_text())
            except (ValueError, TypeError):
                continue
            nodes = data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []
            structured = next((node for node in nodes if isinstance(node, dict) and node.get("@type") == "JobPosting"), structured)
        def text(selector: str) -> str:
            tag = soup.select_one(selector)
            return tag.get_text(" ", strip=True) if tag else ""
        organization = structured.get("hiringOrganization") or {}
        title = text(".top-card-layout__title") or structured.get("title", "")
        employer = text(".topcard__org-name-link") or (organization.get("name", "") if isinstance(organization, dict) else "")
        location = text(".topcard__flavor--bullet")
        description_tag = soup.select_one(".show-more-less-html__markup")
        description = plain(str(description_tag)) if description_tag else plain(structured.get("description", ""))
        published = None
        # Related-job cards carry their own <time> elements. They cannot date
        # the listing being checked, even when their dates are more recent.
        timestamp = soup.select_one(".top-card-layout__entity-info time[datetime], .topcard time[datetime]")
        raw_date = structured.get("datePosted") or (timestamp.get("datetime") if timestamp else None)
        if raw_date:
            published = datetime.fromisoformat(str(raw_date).replace("Z", "+00:00"))
            if published.tzinfo is None:
                published = published.replace(tzinfo=UTC)
        label = "" if published else text(".posted-time-ago__text, .posted-time-ago__text--new")
        checked = LinkedInJob(canonical_url=url, title=title, company=employer, location=location,
            description=description, published_at=published, publication_label=label,
            date_evidence=f"Live public job page: {raw_date or label}", verified_at=verified_at)
        assert checked.published_at is not None
        if checked.published_at > verified_at:
            raise ValueError("LinkedIn: дата публикации находится в будущем")
        return JobInput(provider="linkedin", external_id=checked.canonical_url.rsplit("/", 1)[-1],
            canonical_url=checked.canonical_url, title=checked.title, company=checked.company, location=checked.location,
            description=checked.description, published_at=checked.published_at, description_complete=True,
            publication_label=checked.publication_label, date_evidence=checked.date_evidence,
            verified_at=verified_at, verification_status="public_page_checked")
