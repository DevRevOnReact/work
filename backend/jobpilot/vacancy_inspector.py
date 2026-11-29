"""Read vacancy/application questions from fixed public ATS destinations. Never fill or submit."""
import asyncio
import hashlib
import json
import re
from time import monotonic
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
from bs4 import BeautifulSoup

from .domain import JobInput
from .security import ATS_HOSTS
from .sources import plain

MAX_FIELDS = 60
MAX_BYTES = 1024 * 1024


def question(label: str, *, kind: str = "text", required: bool = False, options: list[str] | None = None,
             source: str = "vacancy_text", identifier: str = "", required_known: bool = False) -> dict[str, Any]:
    label = re.sub(r"\s+", " ", plain(label)).strip(" *")[:1200]
    return {"id": hashlib.sha256((source + ":" + (identifier or label.casefold())).encode()).hexdigest()[:20],
        "question": label, "type": kind, "required": required, "required_known": required_known, "options": (options or [])[:40], "source": source}


def unique_questions(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    found = {}
    for row in rows:
        if row["question"]:
            key = row["question"].casefold()
            if key not in found:
                found[key] = row
            elif row.get("options"):
                found[key]["options"] = list(dict.fromkeys(found[key]["options"] + row["options"]))[:40]
    return list(found.values())[:MAX_FIELDS]


def text_questions(description: str) -> list[dict[str, Any]]:
    text = plain(description)
    start = re.search(r"application questions|screening questions|please answer (?:the following|these)|"
                      r"вопросы (?:анкеты|для отклика)|ответьте на следующие вопросы", text, re.I)
    if not start:
        return []
    section = text[start.end():start.end() + 14000]
    rows = []
    for line in section.splitlines():
        line = re.sub(r"^\s*(?:\d+[.)]|[-•])\s*", "", line).strip()
        if "?" in line or re.match(r"(?:describe|tell us|explain|share|why |what |how |расскажите|опишите)", line, re.I):
            rows.append(question(line))
    return unique_questions(rows)


def greenhouse_questions(data: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    groups = [*data.get("questions", []), *data.get("location_questions", []), *data.get("compliance", []),
              *(data.get("demographic_questions") or {}).get("questions", [])]
    for value in groups[:MAX_FIELDS]:
        fields = value.get("fields") or [value]
        visible = [f for f in fields if f.get("type") != "input_hidden"]
        if not visible:
            continue
        field = next((f for f in visible if f.get("type") == "input_file"), visible[0])
        options = [str(o.get("label", "")) for o in field.get("values", value.get("answer_options", [])) if o.get("label")]
        rows.append(question(value.get("label", ""), kind=field.get("type", "text"),
            required=bool(value.get("required")), options=options, source="greenhouse_api",
            required_known="required" in value,
            identifier=str(field.get("name") or value.get("id") or value.get("label", ""))))
    for consent in (data.get("data_compliance") or [])[:5]:
        if any(consent.get(key) for key in ("requires_consent", "requires_processing_consent", "requires_retention_consent")):
            rows.append(question("Consent to processing/retention of personal data", kind="checkbox", required=True, required_known=True, source="greenhouse_api"))
    return unique_questions(rows)


def html_questions(html: str) -> list[dict[str, Any]]:
    """Treat a radio/checkbox group as one question, including hidden native controls."""
    soup = BeautifulSoup(html, "html.parser")
    selector = ".ashby-application-form-field-entry,fieldset,[role=group],[role=radiogroup],.application-question,.form-field"
    rows = []
    for wrapper in soup.select(selector)[:150]:
        if wrapper.select_one(selector) or wrapper.find_parent(attrs={"aria-hidden": "true"}) or wrapper.has_attr("hidden"):
            continue
        controls = [c for c in wrapper.select("input,textarea,select,[role=combobox]")
                    if c.get("type") not in {"hidden", "submit", "button", "reset"}]
        if not controls:
            continue
        copy = BeautifulSoup(str(wrapper), "html.parser")
        for node in copy.select('[class*="radio-group-option"],[class*="checkbox-group-option"],input,textarea,select,button,[role=combobox]'):
            node.decompose()
        lines = [value.strip() for value in copy.get_text("\n", strip=True).splitlines() if value.strip()]
        label = lines[0] if lines else ""
        options = []
        for control in controls:
            if control.get("type") in {"radio", "checkbox"}:
                option = wrapper.find("label", attrs={"for": str(control.get("id"))}) if control.get("id") else None
                option = option or control.find_parent("label")
                if option:
                    options.append(option.get_text(" ", strip=True))
        options += [o.get_text(" ", strip=True) for o in wrapper.select("select option") if o.get("value") and not o.has_attr("disabled")]
        button_options = [button.get_text(" ", strip=True) for button in wrapper.select("button")]
        if set(button_options) == {"Yes", "No"}:
            options = button_options
        first = next((c for c in controls if c.get("type") == "file"), controls[0])
        kind = "radio" if options and first.get("type") not in {"checkbox"} else str(first.get("type") or first.name)
        rows.append(question(label, kind=kind, required=any(c.has_attr("required") or c.get("aria-required") == "true" for c in controls)
            or "*" in (lines[0] if lines else ""), options=list(dict.fromkeys(options)), source="public_application_form",
            required_known=any(c.has_attr("required") or c.has_attr("aria-required") for c in controls) or bool(re.search(r"\*|\boptional\b", lines[0] if lines else "", re.I)),
            identifier=str(first.get("name") or first.get("id") or label)))
    return unique_questions(rows)


def public_application_url(job: JobInput) -> str | None:
    for value in (job.application_url, job.canonical_url):
        try:
            url = urlsplit(value)
            if url.scheme != "https" or url.username or url.password or url.port not in {None, 443}:
                continue
            if url.hostname in ATS_HOSTS["ashby"] and re.fullmatch(r"/[\w-]{1,120}/[a-fA-F0-9-]{36}(?:/application)?/?", url.path):
                return f"https://{url.hostname}/{url.path.strip('/').split('/')[0]}/{url.path.strip('/').split('/')[1]}/application"
            if url.hostname in ATS_HOSTS["lever"] and re.fullmatch(r"/[\w-]{1,120}/[\w-]{1,80}(?:/apply)?/?", url.path):
                return f"https://{url.hostname}/{url.path.strip('/').split('/')[0]}/{url.path.strip('/').split('/')[1]}/apply"
        except ValueError:
            continue
    return None


def greenhouse_api_url(job: JobInput) -> str | None:
    board, identifier = "", ""
    api_host = "boards-api.greenhouse.io"
    if job.provider == "greenhouse" and re.fullmatch(r"[\w-]{1,120}:\d{1,20}", job.external_id):
        board, identifier = job.external_id.split(":", 1)
    for value in (job.application_url, job.canonical_url):
        try:
            parsed = urlsplit(value)
            if (parsed.scheme != "https" or parsed.hostname not in ATS_HOSTS["greenhouse"]
                    or parsed.username or parsed.password or parsed.port not in {None, 443}):
                continue
            match = re.fullmatch(r"/([\w-]{1,120})/jobs/(\d{1,20})/?", parsed.path)
            if match:
                board, identifier = match.groups()
            elif parsed.path == "/embed/job_app":
                query = parse_qs(parsed.query)
                board, identifier = query.get("for", [""])[0], query.get("token", [""])[0]
            if parsed.hostname in {"boards.eu.greenhouse.io", "job-boards.eu.greenhouse.io"}:
                api_host = "boards-api.eu.greenhouse.io"
            if board and identifier:
                break
        except ValueError:
            continue
    if re.fullmatch(r"[\w-]{1,120}", board) and re.fullmatch(r"\d{1,20}", identifier):
        return f"https://{api_host}/v1/boards/{board}/jobs/{identifier}?questions=true"
    return None


def readonly_request(url: str, method: str, body: str | None, page_host: str) -> bool:
    """Known public read queries are allowed; mutations, uploads and unknown writes are denied."""
    try:
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in {None, 443}:
            return False
        host = parsed.hostname
        if method in {"GET", "HEAD"}:
            return host in {page_host, "cdn.ashbyprd.com"}
        if method != "POST" or host != "jobs.ashbyhq.com" or parsed.path != "/api/non-user-graphql":
            return False
        if not body or len(body) > 50000:
            return False
        payload = json.loads(body)
        query_text = payload.get("query", "")
        operation = payload.get("operationName") or parse_qs(parsed.query).get("op", [""])[0]
        return (operation in {"ApiJobPostingApplicationForm", "ApiJobPosting", "ApiJobBoard"}
                and (not query_text or (re.match(r"\s*query\b", query_text) is not None and not re.search(r"\bmutation\b", query_text))))
    except (ValueError, TypeError, AttributeError):
        return False


async def inspect_public_form(url: str) -> list[dict[str, Any]]:
    from playwright.async_api import async_playwright
    from .ats import GenericFormAdapter
    host = urlsplit(url).hostname or ""
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        try:
            context = await browser.new_context(service_workers="block", accept_downloads=False)
            async def route_request(route: Any) -> None:
                req = route.request
                if readonly_request(req.url, req.method, req.post_data, host) and req.resource_type not in {"image", "media", "font"}:
                    await route.continue_()
                else:
                    await route.abort()
            await context.route("**/*", route_request)
            await context.route_web_socket("**/*", lambda socket: socket.close())
            page = await context.new_page()
            page.set_default_timeout(12000)
            response = await page.goto(url, wait_until="domcontentloaded", timeout=20000)
            if not response or response.status >= 400:
                return []
            await page.locator("input:not([type=hidden]),textarea,select,[role=combobox]").first.wait_for(timeout=15000)
            await page.wait_for_timeout(700)
            if await page.locator(GenericFormAdapter.control_selector).count() > MAX_FIELDS:
                return []
            html = await page.content()
            if len(html.encode()) > MAX_BYTES:
                return []
            parsed = html_questions(html)
            if parsed:
                return parsed
            fields = await GenericFormAdapter().inspect(page)
            return unique_questions([question(f["question"], kind=f["type"], required=f["required"], options=f["options"],
                identifier=f["identifier"], source="public_application_form") for f in fields])
        finally:
            await browser.close()


def inspect_listing(job: JobInput) -> dict[str, Any]:
    output: dict[str, Any] = {"questions": text_questions(job.description), "status": "description_only", "source_url": job.canonical_url,
        "note": "Вопросы анкеты не подтверждены. Можно добавить их текстом ниже; подготовлено сообщение по сохранённой вакансии."}
    if url := greenhouse_api_url(job):
        identifier = urlsplit(url).path.rsplit("/", 1)[-1]
        try:
            deadline = monotonic() + 25
            with httpx.Client(timeout=15, follow_redirects=False, trust_env=False) as client:
                with client.stream("GET", url) as response:
                    response.raise_for_status()
                    data = bytearray()
                    for chunk in response.iter_bytes(65536):
                        data.extend(chunk)
                        if len(data) > MAX_BYTES or monotonic() > deadline:
                            raise ValueError("Source response exceeds limit")
                record = json.loads(data)
            if str(record.get("id")) != identifier:
                raise ValueError("Source identity mismatch")
            output.update(questions=greenhouse_questions(record), status="source_confirmed", source_url=url,
                note="Вопросы прочитаны из публичного API анкеты. Условные поля могут появиться после ваших ответов.")
            if record.get("content"):
                output["description"] = plain(record["content"])[:24000]
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
            output["status"] = "unavailable"
    elif form_url := public_application_url(job):
        try:
            rows = asyncio.run(asyncio.wait_for(inspect_public_form(form_url), timeout=45))
            if rows:
                output.update(questions=rows, status="visible_form", source_url=form_url,
                    note="Прочитаны видимые поля публичной формы. Условные поля и закрытые анкеты требуют дополнительной проверки.")
            else:
                output["status"] = "unavailable"
        except Exception:
            # Browser/decoder exceptions may contain employer text. No raw error reaches logs or the UI.
            output["status"] = "unavailable"
    return output
