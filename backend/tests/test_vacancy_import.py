import asyncio
import hashlib
import json
import socket
from io import BytesIO

import httpx
import pytest
from pypdf import PdfReader
from sqlalchemy import func, select

from jobpilot import vacancy_import as reader, vacancy_import_api as links
from jobpilot.models import Application, Outbox, VacancyRecord
from test_vacancy_cv import cv_setup

LINK = "https://careers.example.com/jobs/42"
TEXT = "Build Python APIs using PostgreSQL. Python and Postgres required. Kubernetes is preferred."
DATA = {"title": "Python Engineer", "company": "Lambda", "description": TEXT, "location": "Remote"}


def test_import_to_pdf_reopen_and_edit_without_modifying_search(db, cv_setup, monkeypatch):
    client, resume, _, _ = cv_setup
    calls = []
    async def fetch(url):
        calls.append(url)
        return reader.Posting(**DATA)
    monkeypatch.setattr(links, "fetch_posting", fetch)
    result = client.post("/vacancies/import", json={"url": LINK + "?utm_source=email#form"})
    assert result.status_code == 200, result.text
    job = result.json()
    assert job["canonical_url"] == LINK and job["title"] == "Python Engineer"
    assert client.post("/vacancies/import", json={"url": LINK}).json() == job
    assert calls == [LINK]
    assert client.get("/vacancies/imported").json() == [{key: job[key] for key in
        ("canonical_url", "title", "company", "vacancy_id")}]
    source = {"vacancy_id": job["vacancy_id"], "vacancy_url": LINK}
    preview = client.post("/assistant/cv", json={**source, "base_only": True})
    assert preview.status_code == 200, preview.text
    report = preview.json()
    assert report["resume"]["id"] == resume.id and report["vacancy"]["title"] == DATA["title"]
    pdf = client.post("/assistant/cv/file", json={**source, "resume_id": resume.id, "huihui_only": True,
        "document_sha256": report["document_sha256"], "experience_edits": []})
    assert pdf.status_code == 200
    assert hashlib.sha256(pdf.content).hexdigest() == report["document_sha256"]
    assert "Python" in PdfReader(BytesIO(pdf.content)).pages[0].extract_text()
    edit = {**DATA, "title": "Backend Engineer"}
    updated = client.post("/vacancies/import", json={"url": LINK, "posting": edit}).json()
    assert updated["vacancy_id"] == job["vacancy_id"]
    assert client.post("/vacancies/import", json={"url": LINK}).json()["title"] == edit["title"]
    assert db.scalar(select(func.count()).select_from(VacancyRecord)) == 1
    for table in (Application, Outbox):
        assert not db.scalar(select(func.count()).select_from(table))


def test_private_site_offers_manual_import_and_keeps_description_private(db, cv_setup, monkeypatch):
    client, resume, _, _ = cv_setup
    async def fetch(url):
        raise httpx.ReadTimeout("private diagnostic")
    monkeypatch.setattr(links, "fetch_posting", fetch)
    blocked = client.post("/vacancies/import", json={"url": LINK})
    assert blocked.status_code == 424 and "private diagnostic" not in blocked.text
    assert client.get("/vacancies/imported").json() == []
    row = client.post("/vacancies/import", json={"url": LINK, "posting": DATA}).json()
    assert client.post("/assistant/cv", json={"vacancy_id": row["vacancy_id"], "resume_id": resume.id}).status_code == 200
    assert client.post("/vacancies/import", json={"url": LINK, "posting": {**DATA, "description": "tiny"}}).status_code == 422


@pytest.mark.parametrize("bad", ["http://example.org/jobs", "https://example.org:9443/jobs", "file:///etc/hosts",
    "https://x:secret@example.org/jobs", "https://localhost/jobs", "https://127.0.0.1/", "https://[::1]/",
    "https://intranet.local/", "https://a.test\\@example.com", "https://a.org\n.example.org"])
def test_reject_unsafe_urls_without_request(bad):
    with pytest.raises(ValueError):
        reader.public_link(bad)


@pytest.mark.asyncio
async def test_dns_must_be_entirely_public(monkeypatch):
    async def resolve(*args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (ip, 443)) for ip in ("1.1.1.1", "10.0.0.1")]
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    with pytest.raises(ValueError, match="non-public"):
        await reader.public_address("danger.example.com")


@pytest.mark.asyncio
async def test_transport_pins_ip_and_rechecks_redirect(monkeypatch):
    calls = []
    async def resolve(host):
        calls.append(host)
        if host != "careers.example.com":
            raise ValueError("non-public address")
        return "1.1.1.1"
    def reply(req):
        assert req.url.host == "1.1.1.1" and req.headers["host"] == req.extensions["sni_hostname"] == "careers.example.com"
        return httpx.Response(302, headers={"Location": "https://other.example.com/private"})
    cls = httpx.AsyncClient
    monkeypatch.setattr(reader, "public_address", resolve)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: cls(transport=httpx.MockTransport(reply), **kw))
    with pytest.raises(ValueError, match="non-public"):
        await reader.read_page(LINK)
    assert calls == ["careers.example.com", "other.example.com"]


def test_posting_extraction_and_known_providers():
    schema = {"@graph": [{"@type": "JobPosting", "title": DATA["title"], "hiringOrganization": {"name": DATA["company"]},
               "description": f"<p>{TEXT}</p>", "jobLocationType": "TELECOMMUTE"}]}
    html = '<script type="application/ld+json">' + json.dumps(schema) + "</script>"
    assert reader.parse_page(html, "text/html", LINK).model_dump() == DATA
    assert reader.public_link("https://spb.hh.ru/vacancy/12345?from=search") == "https://hh.ru/vacancy/12345"
    assert reader.endpoint(reader.public_link("https://www.linkedin.com/jobs/search/?currentJobId=123456")) == \
        "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/123456"
    greenhouse = reader.endpoint("https://job-boards.greenhouse.io/demo/jobs/23890")
    assert greenhouse == "https://boards-api.greenhouse.io/v1/boards/demo/jobs/23890"
    assert reader.parse_page(json.dumps({"title": "Engineer", "content": TEXT}), "application/json", greenhouse).company == "demo"
    lever = reader.endpoint("https://jobs.lever.co/demo/abc-098/apply")
    assert reader.parse_page(json.dumps({"text": "Engineer", "lists": [{"content": TEXT}]}), "application/json", lever).description == TEXT
    hh = f'<h1>Developer</h1><a data-qa="vacancy-company-name">Lambda</a><div data-qa="vacancy-description">{TEXT}</div>'
    assert reader.parse_page(hh, "text/html", LINK).company == "Lambda"
    with pytest.raises(ValueError):
        reader.parse_page("<h1>Please sign in</h1><article>Sign in to view details</article>", "text/html", LINK)


@pytest.mark.asyncio
async def test_ashby_js_shell_uses_only_requested_public_listing(monkeypatch):
    async def read(url):
        if url.startswith("https://jobs.ashbyhq.com/"):
            return "<body>Enable JavaScript</body>", "text/html"
        assert url == "https://api.ashbyhq.com/posting-api/job-board/Lambda"
        jobs = [{"jobUrl": f"https://jobs.ashbyhq.com/Lambda/{key}", "title": key,
                 "descriptionPlain": TEXT, "isListed": key != "private"} for key in ("first", "second", "private")]
        return json.dumps({"jobs": jobs}), "application/json"

    monkeypatch.setattr(reader, "read_page", read)
    second = await reader.fetch_posting("https://jobs.ashbyhq.com/Lambda/second/application")
    assert second.title == "second" and second.company == "Lambda" and second.description == TEXT
    with pytest.raises(ValueError, match="job not found"):
        await reader.fetch_posting("https://jobs.ashbyhq.com/Lambda/private")


def test_linked_draft_uses_own_text_for_generation_without_shadowing_search(cv_setup, monkeypatch):
    client, resume, _, vacancy = cv_setup
    response = client.post("/vacancies/import", json={"url": vacancy.canonical_url, "posting": DATA})
    assert response.status_code == 200, response.text
    calls = []

    def generate(job, requirements, blocks, context):
        calls.append((job.title, job.description))
        return []

    monkeypatch.setattr("jobpilot.cv_direct.generate", generate)
    source = {"vacancy_url": vacancy.canonical_url, "resume_id": resume.id}
    result = client.post("/assistant/cv", json={**source, "vacancy_id": response.json()["vacancy_id"],
                                               "huihui_only": True, "auto_cases": True, "refresh_cases": True})
    assert result.status_code == 200, result.text
    assert calls == [(DATA["title"], DATA["description"])]
    original = client.post("/assistant/cv", json={**source, "base_only": True})
    assert original.json()["vacancy"]["title"] == vacancy.title
    assert len(calls) == 1


async def test_provider_failure_uses_public_html(monkeypatch):
    calls = []

    async def read(url):
        calls.append(url)
        if "jobs-guest" in url:
            raise httpx.ReadTimeout("timeout")
        return f'<h1>Engineer</h1><div class="show-more-less-html__markup">{TEXT}</div>', "text/html"

    monkeypatch.setattr(reader, "read_page", read)
    url = reader.public_link("https://www.linkedin.com/jobs/view/engineer-123456/")
    assert (await reader.fetch_posting(url)).description == TEXT
    assert calls == [reader.endpoint(url), url]


def test_api_and_nested_schema_sources():
    for link, host, payload in [
        ("https://hh.ru/vacancy/12345", "api.hh.ru", {"id": "12345", "name": "Engineer",
         "employer": {"name": "Demo"}, "description": TEXT}),
        ("https://jobs.smartrecruiters.com/Demo/12345-engineer", "api.smartrecruiters.com",
         {"name": "Engineer", "company": {"name": "Demo"},
          "jobAd": {"sections": {"qualifications": {"text": TEXT}}}}),
        ("https://demo.wd1.myworkdayjobs.com/en-US/External/job/Remote/Engineer_1",
         "demo.wd1.myworkdayjobs.com/wday/cxs/demo/External/job/Remote/Engineer_1",
         {"jobPostingInfo": {"title": "Engineer", "company": "Demo", "jobDescription": TEXT}}),
    ]:
        target = reader.endpoint(link)
        assert target.startswith("https://" + host)
        assert reader.parse_page(json.dumps(payload), "application/json", target).description == TEXT
    schema = {"@graph": [{"@id": "org", "name": "Demo"}, {"mainEntity": {"@type": "JobPosting",
              "title": "Developer", "hiringOrganization": {"@id": "org"}, "description": TEXT,
              "qualifications": ["Redis", "RabbitMQ"]}}]}
    job = reader.parse_page(json.dumps(schema), "application/ld+json", LINK)
    assert job.company == "Demo" and "RabbitMQ" in job.description


async def test_gzip_reader_limits_both_sizes(monkeypatch):
    import gzip

    async def resolve(host):
        return "1.1.1.1"

    payload = gzip.compress(TEXT.encode())

    def reply(req):
        return httpx.Response(200, headers={"Content-Type": "text/html", "Content-Encoding": "gzip"},
                              stream=httpx.ByteStream(payload))

    cls = httpx.AsyncClient
    monkeypatch.setattr(reader, "public_address", resolve)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: cls(transport=httpx.MockTransport(reply), **kw))
    assert await reader.read_page(LINK) == (TEXT, "text/html")
    payload = gzip.compress(b"x" * (reader.MAX_BYTES + 1))
    with pytest.raises(ValueError, match="too large"):
        await reader.read_page(LINK)


def test_refresh_is_explicit_and_failure_preserves_last_version(cv_setup, monkeypatch):
    client, *_ = cv_setup
    old = client.post("/vacancies/import", json={"url": LINK, "posting": DATA}).json()
    async def read(url):
        return reader.Posting(**{**DATA, "title": "Senior Engineer"})

    monkeypatch.setattr(links, "fetch_posting", read)
    refreshed = client.post("/vacancies/import", json={"url": LINK, "refresh": True}).json()
    assert refreshed["vacancy_id"] == old["vacancy_id"] and refreshed["title"] == "Senior Engineer"

    async def fail(url):
        raise httpx.ReadTimeout("unavailable")

    monkeypatch.setattr(links, "fetch_posting", fail)
    assert client.post("/vacancies/import", json={"url": LINK, "refresh": True}).status_code == 424
    assert client.post("/vacancies/import", json={"url": LINK}).json() == refreshed


@pytest.mark.parametrize("source", ["eu", "page", "shared", "wrong"])
async def test_greenhouse_eu_jobgether_exact_link(monkeypatch, source):
    page = "https://job-boards.eu.greenhouse.io/remotepeople/jobs/5079391101"
    api = "https://boards-api.eu.greenhouse.io/v1/boards/remotepeople/jobs/5079391101"
    url = reader.public_link(page + "?utm_source=Jobgether&utm_content=senior-full-stack-engineer"
                             "&utm_campaign=Applicant+Flow&utm_medium=website")
    assert url == page
    calls = []

    async def read(link):
        calls.append(link)
        if link == api and source != "eu":
            raise httpx.ConnectError("unavailable")
        if link == page:
            if source != "page":
                return "<html>Enable scripts</html>", "text/html"
            return (f'<title>Job Application for Engineer at Remote People</title><h1>Engineer</h1>'
                    f'<div class="job__location">Remote</div><div class="job__description body"><p>{TEXT}</p></div>',
                    "text/html")
        return json.dumps({"id": 5079391101, "title": "Engineer", "company_name": "Remote People",
                           "absolute_url": page if source != "wrong" else page.replace("remotepeople", "wrong"),
                           "location": {"name": "Remote"}, "content": f"&lt;p&gt;{TEXT}&lt;/p&gt;"}), "application/json"

    monkeypatch.setattr(reader, "read_page", read)
    if source == "wrong":
        with pytest.raises(ValueError, match="different board"):
            await reader.fetch_posting(url)
        return
    job = await reader.fetch_posting(url)
    assert calls[0] == api
    assert job.company == "Remote People" and job.location == "Remote" and job.description == TEXT
