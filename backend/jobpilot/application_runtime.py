"""Single-process browser executor with durable commands and approval fencing.

Browser sessions remain alive for local CAPTCHA/login intervention and review.
After expiry or a crash, preparation is reconstructed and approval is invalidated
if the document, answers or candidate version changed. Submit is never retried.
"""
import asyncio
import hashlib
import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, or_, select, text, update

from . import automation as flow
from .answers import AnswerEngine, NeedsAttention, RetryLater
from .application_errors import ApplicationSiteError, check_response
from .config import settings, workspace
from .db import SessionLocal
from .domain import Profile
from .models import (
    Answer,
    Application,
    Candidate,
    Control,
    Job,
    Resume,
    SavedSearch,
    TopVacancy,
    VacancyReview,
    now,
)
from .security import (
    ATS_API_HOSTS,
    automation_provider,
    is_submission_request,
    public_url,
    verified_application_url,
)
from .services import audit
from .workspaces import members

log = logging.getLogger(__name__)


@dataclass
class BrowserSession:
    playwright: Any
    browser: Any
    context: Any
    page: Any
    adapter: Any
    profile: Profile
    profile_version: int
    document_hash: str
    attempt_id: str
    expires: float
    answers_version: str
    form_snapshot: Any = None
    submission_write_seen: bool = False


def approved_version(db: Any) -> str:
    return hashlib.sha256(str(sorted((a.question, a.answer) for a in db.scalars(select(Answer)))).encode()).hexdigest()


class ApplicationRuntime:
    def __init__(self, session_factory: Any = None) -> None:
        self.session_factory = session_factory or SessionLocal
        self.sessions: dict[str, BrowserSession] = {}
        self.thread: threading.Thread | None = None
        self.stopping = threading.Event()
        self.last_selection = 0.0
        self.poll_seconds: float = 2
        self.wakeup = flow.work_available
        self.selection_revision: Any = None
        self.selection_checked_at = 0.0

    def start(self) -> None:
        # Headed Chromium requires a desktop; containers explicitly use headless.
        self.thread = threading.Thread(target=self.run, name="application-browser", daemon=True)
        self.thread.start()

    def run(self) -> None:
        try:
            asyncio.run(self.loop())
        except Exception:
            log.exception("Application runtime stopped")

    def stop(self) -> None:
        self.stopping.set()
        self.wakeup.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(timeout=3)

    async def loop(self) -> None:
        runtimes: dict[str, ApplicationRuntime] = {}
        try:
            while not self.stopping.is_set():
                self.wakeup.clear()
                try:
                    active = ["", *members()]
                    for key in runtimes.keys() - set(active):
                        with workspace(key):
                            await runtimes.pop(key).close_all()
                    for key in active:
                        with workspace(key):
                            try:
                                if key not in runtimes:
                                    with self.session_factory() as db:
                                        flow.recover(db, stale_only=settings().hosted_mode)
                                    runtimes[key] = ApplicationRuntime(self.session_factory) if key else self
                                await runtimes[key].tick()
                            except Exception:
                                log.exception("Application dispatch failed")
                except Exception:
                    log.exception("Workspace lookup failed")
                delay = min((r.poll_seconds for r in runtimes.values()), default=2)
                await asyncio.to_thread(self.wakeup.wait, delay)
        finally:
            for key, runtime in runtimes.items():
                with workspace(key):
                    await runtime.close_all()

    async def close_all(self) -> None:
        for application_id in list(self.sessions):
            await self.close(application_id)

    async def close(self, application_id: str) -> None:
        browser = self.sessions.pop(application_id, None)
        if browser:
            try:
                await browser.context.close()
                await browser.browser.close()
            except Exception:
                pass
            finally:
                try:
                    await browser.playwright.stop()
                except Exception:
                    log.warning("Could not stop application browser", exc_info=True)

    async def make_room(self) -> bool:
        """Release a waiting browser; its persisted application remains resumable."""
        if len(self.sessions) < settings().application_session_limit:
            return True
        with self.session_factory() as db:
            waiting = [app for app in db.scalars(select(Application).where(
                Application.id.in_(self.sessions), Application.state.in_(flow.WAIT_STATES | {"SUBMISSION_UNCERTAIN"})))
                if not app.command]
            if not waiting:
                return False
            # Keep review/verification sessions as long as possible.
            app = min(waiting, key=lambda item: (
                item.state not in {"PAUSED", "NEEDS_HUMAN_ACTION"}, self.sessions[item.id].expires))
            application_id = app.id
            app.progress = {**app.progress, "browser_status": "closed"}
            db.commit()
        await self.close(application_id)
        return True

    async def tick(self) -> None:
        # Commands are persisted and observed even when the browser process died.
        with self.session_factory() as db:
            commands = list(db.execute(select(Application.id, Application.command).where(Application.command.is_not(None))))
        for application_id, command in commands:
            if command in {"cancel", "pause"}:
                await self.close(application_id)
                with self.session_factory() as db:
                    db.execute(update(Application).where(Application.id == application_id,
                        Application.command == command).values(command=None))
                    db.commit()
            elif command == "verify":
                await self.verify(application_id)
            elif command == "approve":
                if application_id in self.sessions:
                    await self.submit(application_id)
                else:
                    with self.session_factory() as db:
                        app = db.get(Application, application_id)
                        if app and app.state == "AWAITING_APPROVAL" and not app.submit_intent_at:
                            flow.set_step(db, app, "QUEUED", "Восстанавливаем браузер и проверяем подтверждённую версию")
                            app.command = None
                            db.commit()
            elif command == "resume":
                # Keep a live page after manual login/CAPTCHA; re-analyse its form.
                with self.session_factory() as db:
                    db.execute(update(Application).where(Application.id == application_id,
                        Application.command == "resume").values(command=None))
                    db.commit()
        for application_id, browser in list(self.sessions.items()):
            if time.monotonic() > browser.expires:
                await self.close(application_id)
                with self.session_factory() as db:
                    app = db.get(Application, application_id)
                    if app and app.state in flow.WAIT_STATES:
                        app.progress = {**app.progress, "browser_status": "closed", "message": "Сессия браузера истекла; возобновление восстановит форму"}
                        db.commit()
        if time.monotonic() - self.last_selection >= 30:
            with self.session_factory() as db:
                flow.recover(db, stale_only=True)
            self.select_eligible()
            self.last_selection = time.monotonic()
        with self.session_factory() as db:
            retry_at = Application.progress["retry_at"].as_string()
            queued = list(db.scalars(select(Application.id).where(Application.state == "QUEUED",
                or_(retry_at.is_(None), retry_at == "", retry_at <= now().isoformat()))
                .order_by(Application.created_at).limit(20)))
        self.poll_seconds = 2 if queued or commands or self.sessions else settings().application_idle_poll_seconds
        for application_id in queued:
            if self.stopping.is_set():
                return
            if application_id not in self.sessions and not await self.make_room():
                break
            with self.session_factory() as db:
                if not flow.claim(db, application_id):
                    continue
            try:
                await asyncio.wait_for(self.prepare(application_id), timeout=settings().application_timeout_seconds)
            except Exception as exc:
                await self.failure(application_id, exc)

    def select_eligible(self) -> None:
        from .domain import evaluate
        from .services import job_input
        from .tailoring import resume_contexts, select_resume
        from .top_vacancies import WINDOW_HOURS, publication, top_rows
        with self.session_factory() as db:
            control = db.get(Control, 1)
            if not control or not control.enabled or control.mode == "manual":
                return
            if control.mode == "autonomous" and not control.auto_apply:
                return
            remaining, _ = flow.submission_budget(db, control)
            pending = db.scalar(select(func.count()).select_from(Application).where(
                Application.state.in_(flow.ACTIVE_STATES | {"AWAITING_APPROVAL"}),
                Application.submit_intent_at.is_(None))) or 0
            remaining -= pending
            if remaining <= 0:
                return
            # Repeated selection used to download every CV and every saved
            # description even when no input changed. Poll narrow revisions;
            # final preparation/submission always revalidate current full facts.
            revision = (
                db.scalar(select(Candidate.version).where(Candidate.id == 1)),
                tuple(db.execute(select(Resume.id, Resume.sha256).where(Resume.storage_key != "").order_by(Resume.id))),
                tuple(db.execute(select(SavedSearch.id, SavedSearch.resume_id, SavedSearch.enabled,
                    SavedSearch.completed_at, SavedSearch.status, SavedSearch.result_count).order_by(SavedSearch.id))),
                tuple(db.execute(select(func.count(TopVacancy.id), func.max(TopVacancy.updated_at))).one()),
                tuple(db.execute(select(func.count(VacancyReview.id), func.max(VacancyReview.updated_at))).one()),
                db.scalar(select(func.count()).select_from(Application)),
                pending, remaining, control.mode, control.min_score,
                tuple(control.authorized_domains), tuple(control.excluded_companies),
            )
            if revision == self.selection_revision and time.monotonic() - self.selection_checked_at < 300:
                return
            candidate = db.get(Candidate, 1)
            if not candidate:
                return
            profile = Profile.model_validate(candidate.facts)
            records = []
            for row in top_rows(db):
                published = publication(row.data.get("published_at"))
                if getattr(row, "favorite", False) and not (
                        published and now() - timedelta(hours=WINDOW_HOURS) <= published <= now()):
                    continue
                records.append(row.data)
            for search in db.scalars(select(SavedSearch).where(SavedSearch.enabled.is_(True))):
                records.extend(search.results)
            # Discard known aliases before reading CV files or rescoring. This
            # also avoids re-evaluating the same vacancy from several searches.
            from .vacancy_identity import identity
            attempted = db.execute(select(Application, Job).join(Job).where(
                (Application.attempt_id.is_not(None)) | (Application.submit_intent_at.is_not(None)) |
                Application.state.in_(flow.ACTIVE_STATES | flow.WAIT_STATES | flow.FINAL_STATES | {"REJECTED", "CANCELLED"}))).all()
            attempted_urls = {flow.canonical(job.canonical_url) for _, job in attempted}
            attempted_roles = {identity(flow.job_input(job).model_dump()) for _, job in attempted}
            candidates: dict[str, dict[str, Any]] = {}
            excluded = {c.strip().casefold() for c in control.excluded_companies}
            for record in sorted(records, key=lambda r: -r.get("score", 0)):
                url = record.get("canonical_url", "")
                role = identity(record)
                if (not url or flow.canonical(url) in attempted_urls or role in attempted_roles
                        or record.get("company", "").strip().casefold() in excluded):
                    continue
                candidates.setdefault(role, record)
            if not candidates:
                self.selection_revision, self.selection_checked_at = revision, time.monotonic()
                return
            contexts = resume_contexts(db, profile)
            if not contexts:
                return
            queued = 0
            for record in candidates.values():
                url = record.get("canonical_url", "")
                try:
                    verified_application_url(url, control.authorized_domains)
                    job = flow.resolve_job(db, url)
                    existing = db.scalar(select(Application).where(Application.job_id == job.id))
                    if existing and (existing.attempt_id or existing.submit_intent_at):
                        continue
                    _, selected_profile = select_resume(db, job, profile, contexts=contexts)
                    match = evaluate(job_input(job), selected_profile)
                    from .vacancy_review import approved_for_preparation
                    confirmed = match["eligibility"] == "eligible" or (
                        match["eligibility"] == "unknown" and approved_for_preparation(db, record))
                    if (match["score"] < control.min_score or not confirmed
                            or not match.get("recommendable", True)):
                        continue
                    if control.mode == "autonomous" and match.get("scoring_version", "").startswith("matching-v3") and match.get("category") != "priority":
                        continue
                    flow.request_application(db, job, control.mode)
                    queued += 1
                    if queued >= min(remaining, 10):
                        break
                except (ValueError, NeedsAttention):
                    continue
            db.commit()
            self.selection_revision, self.selection_checked_at = revision, time.monotonic()

    async def checkpoint(self, application_id: str) -> None:
        with self.session_factory() as db:
            app = db.get(Application, application_id)
            control = db.get(Control, 1)
            if self.stopping.is_set():
                raise NeedsAttention("Исполнитель останавливается; подготовку можно возобновить после запуска")
            if not app or app.state in {"CANCELLED", "PAUSED"} or app.command in {"pause", "cancel"}:
                raise NeedsAttention("Отклик остановлен пользователем")
            if not control or not control.enabled:
                raise NeedsAttention("Автоматизация приостановлена в настройках")
            from .vacancy_review import approved_for_preparation, is_rejected
            job = db.get(Job, app.job_id)
            if job:
                data = flow.job_input(job).model_dump(mode="json")
                if is_rejected(db, data):
                    raise NeedsAttention("Вакансия отклонена; подготовка остановлена")
                if app.resume_id and job.eligibility == "unknown" and not approved_for_preparation(db, data):
                    raise NeedsAttention("Подтверждение вакансии больше не действует; подготовка остановлена")

    async def record(self, application_id: str, step: str, message: str) -> None:
        with self.session_factory() as db:
            app = db.get(Application, application_id)
            fenced = bool(app and app.submit_intent_at)
        if not fenced:
            await self.checkpoint(application_id)
        with self.session_factory() as db:
            app = db.get(Application, application_id)
            assert app is not None
            state = app.state if app.submit_intent_at else "FILLING_FORM"
            flow.set_step(db, app, state, message, browser_action=step, browser_status="active")
            db.commit()

    async def open_browser(self, application_id: str, profile: Profile, version: int, document_hash: str,
                           attempt_id: str, answers_version: str) -> BrowserSession:
        from playwright.async_api import async_playwright

        from .ats import ATS_ADAPTERS, GenericFormAdapter
        with self.session_factory() as db:
            app = db.get(Application, application_id)
            assert app is not None
            job = db.get(Job, app.job_id)
            control = db.get(Control, 1)
            assert job and control
            url, domains = job.canonical_url, list(control.authorized_domains)
        verified_application_url(url, domains)
        provider = automation_provider(url)
        adapter = ATS_ADAPTERS.get(provider, GenericFormAdapter)(
            progress=lambda step, detail: self.record(application_id, step, detail), navigation_hosts=set(domains))
        pw = await async_playwright().start()
        try:
            browser = await pw.chromium.launch(headless=settings().application_browser_headless)
            context = await browser.new_context(viewport={"width": 1440, "height": 1000}, service_workers="block",
                                                accept_downloads=False)
        except Exception:
            await pw.stop()
            raise
        browser_session = BrowserSession(pw, browser, context, None, adapter, profile, version, document_hash,
                                         attempt_id, time.monotonic() + settings().application_session_seconds, answers_version)
        self.sessions[application_id] = browser_session
        safe_cache: dict[str, bool] = {}

        async def guard(route: Any) -> None:
            request = route.request
            if getattr(request, "resource_type", "") in {"media", "font"}:
                # Application controls and challenge images remain available.
                await route.abort()
                return
            p = urlsplit(request.url)
            origin = f"{p.scheme}://{p.netloc}"
            if origin not in safe_cache:
                safe_cache[origin] = await public_url(request.url)
            safe = safe_cache[origin] and not p.username and not p.password
            if safe and not request.is_navigation_request() and request.method.upper() in {"GET", "HEAD", "OPTIONS"}:
                # Public read-only assets were already permitted independently
                # of submit policy. They do not need two database reads each.
                await route.continue_()
                return
            # User edits to policy take effect before the next network action.
            with self.session_factory() as db:
                policy = db.execute(select(Control.authorized_domains, Control.enabled, Application.state,
                    Application.submit_intent_at).select_from(Application).join(Control, Control.id == 1)
                    .where(Application.id == application_id)).first()
                allowed = set(policy.authorized_domains) if policy else set()
                enabled = bool(policy and policy.enabled and policy.state not in {"CANCELLED", "PAUSED"})
                has_intent = bool(policy and policy.submit_intent_at)
                human_action = bool(policy and policy.state == "NEEDS_HUMAN_ACTION")
            # Following an authorized Apply link can change ATS provider, including
            # an embedded application frame. Authorize only that frame's ATS APIs.
            try:
                form_url = request.frame.url
            except Exception:
                # Service workers are blocked; request mocks have no frame.
                form_url = getattr(browser_session.page, "url", None) or url
            form_host = (urlsplit(form_url).hostname or "").lower()
            current_provider = automation_provider(form_url)
            trusted = allowed | (ATS_API_HOSTS.get(current_provider, set()) if form_host in allowed else set())
            if request.is_navigation_request() or request.method.upper() not in {"GET", "HEAD", "OPTIONS"}:
                safe = safe and p.hostname in trusted and p.scheme == "https" and enabled
            body = request.post_data if "json" in request.headers.get("content-type", "") else None
            final_write = is_submission_request(current_provider, request.url, request.method, body)
            native_write = request.is_navigation_request() and request.method.upper() not in {"GET", "HEAD", "OPTIONS"}
            authentication = human_action and not final_write and bool(re.search(
                r"(?:^|/)(?:log-?in|sign-?in|sign_in|authenticate|authentication|oauth2?|sessions?|captcha|challenge|verify)(?:/|$)",
                p.path, re.IGNORECASE))
            if final_write or (native_write and not authentication):
                # Block recognized application writes even if an ATS script tries
                # to issue them during preparation or retries after a timeout.
                safe = safe and has_intent and not browser_session.submission_write_seen
                if safe:
                    browser_session.submission_write_seen = True
            if safe:
                await route.continue_()
            else:
                with self.session_factory() as db:
                    app = db.get(Application, application_id)
                    if app:
                        audit(db, "browser_request_blocked", {"host": p.hostname, "method": request.method}, app)
                        app.progress = {**app.progress, "blocked_host": p.hostname}
                        db.commit()
                await route.abort()

        await context.route("**/*", guard)
        # WebSockets bypass HTTP route interception; ATS application forms do
        # not need them. Block rather than permit an unverified data channel.
        await context.route_web_socket("**", lambda socket: socket.close())
        page = await context.new_page()
        browser_session.page = page
        adapter.watch(page)
        page.set_default_timeout(settings().browser_timeout_ms)
        check_response(await page.goto(url, wait_until="domcontentloaded"))
        await page.wait_for_timeout(700)
        return browser_session

    async def prepare(self, application_id: str) -> None:
        from .tailoring import generate_resume, select_resume
        await self.checkpoint(application_id)
        with self.session_factory() as db:
            app = db.get(Application, application_id)
            assert app is not None
            job, candidate = db.get(Job, app.job_id), db.get(Candidate, 1)
            assert job and candidate
            flow.set_step(db, app, "PREPARING", "Выбираем подходящее загруженное резюме", retry_at=None, blocked_host=None)
            db.commit()
            flow.refresh_pending_job(db, app, job)
            resume, profile = select_resume(db, job, Profile.model_validate(candidate.facts))
            flow.policy_check(db, app, job, profile)
            app.resume_id = resume.id
            root = settings().data_dir / "artifacts" / app.id / str(app.attempt_id)
            root.mkdir(parents=True, exist_ok=True)
            generated = generate_resume(resume, profile, job, root)
            path = generated
            # A small number of forms accept DOCX only. Keep a factual fallback
            # next to the default PDF; approval will bind the actual upload.
            generate_resume(resume, profile, job, root, file_format="docx")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            app.generated_resume_key = str(path.relative_to(settings().data_dir))
            flow.store_artifact(db, app, path)
            version, attempt_id, aversion = candidate.version, str(app.attempt_id), approved_version(db)
            flow.set_step(db, app, "RESUME_GENERATED", "Подготовлено адаптированное PDF с подтверждёнными фактами",
                          resume_filename=resume.filename, uploaded_resume_filename=path.name, generated_sha256=digest)
            db.commit()
        browser = self.sessions.get(application_id)
        if browser and (browser.profile_version != version or browser.document_hash != digest or browser.attempt_id != attempt_id):
            await self.close(application_id)
            browser = None
        if browser is None:
            browser = await self.open_browser(application_id, profile, version, digest, attempt_id, aversion)
        browser.expires = time.monotonic() + settings().application_session_seconds
        browser.answers_version = aversion
        await self.checkpoint(application_id)
        with self.session_factory() as db:
            app = db.get(Application, application_id)
            assert app is not None
            flow.set_step(db, app, "ANSWERING_QUESTIONS", "Анализируем форму и готовим подтверждённые ответы", browser_status="active")
            approved_answers = {a.question: a.answer for a in db.scalars(select(Answer))}
            scoped = {item["question"]: item["answer"] for item in app.progress.get("confirmed_answers", {}).values()}
            engine = AnswerEngine(profile, {**approved_answers, **scoped})
            job = db.get(Job, app.job_id)
            assert job
            description = f"{job.title}\n{job.company}\n{job.description}"
            db.commit()
        answers = await browser.adapter.prepare(browser.page, path.resolve(), engine, description)
        browser.form_snapshot = await browser.adapter.snapshot(browser.page)
        await browser.page.screenshot(path=str(root / "before.png"), full_page=True)
        await self.checkpoint(application_id)
        with self.session_factory() as db:
            app = db.get(Application, application_id)
            candidate, control = db.get(Candidate, 1), db.get(Control, 1)
            assert app and candidate and control
            if candidate.version != version or approved_version(db) != aversion:
                raise NeedsAttention("Профиль или утверждённые ответы изменились; возобновите подготовку")
            app.answers = answers
            uploaded_resume = getattr(browser.adapter, "resume_path", None)
            if uploaded_resume and uploaded_resume.name in {"resume.pdf", "resume.docx"} and uploaded_resume.is_file():
                flow.store_artifact(db, app, uploaded_resume)
                digest = hashlib.sha256(uploaded_resume.read_bytes()).hexdigest()
                browser.document_hash = digest
                app.generated_resume_key = str(uploaded_resume.relative_to(settings().data_dir))
                app.progress = {**app.progress, "uploaded_resume_filename": uploaded_resume.name, "generated_sha256": digest}
            flow.store_artifact(db, app, root / "before.png")
            app.progress = {**app.progress, "form_fingerprint": hashlib.sha256(
                json.dumps(browser.form_snapshot, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
                "application_url": browser.page.url}
            app.prepared_fingerprint = flow.fingerprint(app, version, digest, browser.page.url)
            if job.eligibility != "eligible":
                # Telegram confirmation authorizes preparation only. Hand the
                # complete form back without inventing work authorization.
                app.prepared_fingerprint = app.approved_fingerprint = None
                flow.set_step(db, app, "NEEDS_HUMAN_ACTION",
                              "Вопросы и ответы подготовлены. Проверьте условия допуска и завершите отклик вручную.",
                              fields=[], questions=[], screenshot="before.png", browser_status="waiting")
                flow.notify(db, app, job, "Подготовлены ответы для ручного отклика")
                db.commit()
                return
            categories = flow.approval_categories(answers)
            autonomous = (app.mode == "autonomous" and control.mode == "autonomous" and control.auto_apply
                          and not (categories & set(control.required_approval_categories))
                          and "all" not in control.required_approval_categories)
            approved = app.approved_fingerprint == app.prepared_fingerprint
            flow.set_step(db, app, "AWAITING_APPROVAL", "Форма заполнена. Проверьте резюме и ответы перед отправкой",
                          questions=[], fields=[], screenshot="before.png", browser_status="waiting",
                          approval_categories=sorted(categories))
            job = db.get(Job, app.job_id)
            assert job
            if not autonomous and not approved:
                flow.notify(db, app, job, "Требуется подтверждение отправки")
            db.commit()
        if autonomous or approved:
            await self.submit(application_id, autonomous=autonomous)

    async def submit(self, application_id: str, *, autonomous: bool = False) -> None:
        browser = self.sessions.get(application_id)
        if browser is None:
            return
        try:
            await self.checkpoint(application_id)
            uploaded = getattr(browser.adapter, "resume_path", None)
            if isinstance(uploaded, Path):
                # Chromium cannot reread a file changed after set_input_files.
                # Explain that integrity failure before the form snapshot reads it.
                try:
                    current_hash = hashlib.sha256(uploaded.read_bytes()).hexdigest()
                except OSError as exc:
                    raise NeedsAttention("Подготовленное резюме недоступно; требуется повторная подготовка") from exc
                if current_hash != browser.document_hash:
                    raise NeedsAttention("Сгенерированное резюме изменилось; требуется повторная подготовка")
            await browser.adapter.guard(browser.page)
            await browser.adapter.validate_submission(browser.page)
            # Revalidate page before crossing the durable submission fence.
            if await browser.adapter.snapshot(browser.page) != browser.form_snapshot:
                raise NeedsAttention("Содержимое формы изменилось после предпросмотра; возобновите подготовку")
            with self.session_factory() as db:
                if db.get_bind().dialect.name == "postgresql":
                    db.execute(text("SELECT pg_advisory_xact_lock(804222)"))
                else:
                    db.execute(text("BEGIN IMMEDIATE"))
                app = db.get(Application, application_id, populate_existing=True)
                assert app is not None
                job, candidate, control = db.get(Job, app.job_id), db.get(Candidate, 1, with_for_update=True), db.get(Control, 1)
                assert app and job and candidate and control
                if app.state != "AWAITING_APPROVAL":
                    return
                if candidate.version != browser.profile_version or approved_version(db) != browser.answers_version:
                    raise NeedsAttention("Данные изменились после предпросмотра; требуется повторная подготовка")
                root = settings().data_dir / "artifacts" / app.id / str(app.attempt_id)
                document_path = root / str(app.progress.get("uploaded_resume_filename", "resume.docx"))
                if hashlib.sha256(document_path.read_bytes()).hexdigest() != browser.document_hash:
                    raise NeedsAttention("Сгенерированное резюме изменилось; требуется повторная подготовка")
                if flow.fingerprint(app, candidate.version, browser.document_hash, browser.page.url) != app.prepared_fingerprint:
                    raise NeedsAttention("Страница или ответы изменились; требуется новый предпросмотр")
                if autonomous:
                    if (control.mode != "autonomous" or not control.auto_apply or
                            flow.approval_categories(app.answers) & set(control.required_approval_categories)
                            or "all" in control.required_approval_categories):
                        return
                elif app.approved_fingerprint != app.prepared_fingerprint:
                    return
                flow.policy_check(db, app, job, browser.profile, submitting=True)
                verified_application_url(browser.page.url, control.authorized_domains)
                changed = db.scalar(update(Application).where(Application.id == app.id,
                    Application.state == "AWAITING_APPROVAL", Application.submit_intent_at.is_(None))
                    .values(submit_intent_at=now(), state="SUBMITTING", command=None).returning(Application.id))
                if not changed:
                    db.rollback()
                    return
                flow.set_step(db, app, "SUBMITTING", "Отправляем подтверждённую заявку; повторная отправка заблокирована")
                audit(db, "submit_intent", {"fingerprint": app.prepared_fingerprint, "attempt_id": app.attempt_id}, app)
                db.commit()
            await browser.adapter.submit(browser.page)
            confirmed = await browser.adapter.verify(browser.page)
            await self.finish(application_id, confirmed)
        except Exception as exc:
            await self.failure(application_id, exc)

    async def finish(self, application_id: str, confirmed: bool) -> None:
        browser = self.sessions.get(application_id)
        with self.session_factory() as db:
            app = db.get(Application, application_id)
            assert app is not None
            job = db.get(Job, app.job_id)
            assert job
            if browser:
                root = settings().data_dir / "artifacts" / app.id / str(app.attempt_id)
                try:
                    await browser.page.screenshot(path=str(root / "after.png"), full_page=True)
                    flow.store_artifact(db, app, root / "after.png")
                    app.progress = {**app.progress, "screenshot": "after.png"}
                except Exception:
                    pass
            if confirmed:
                app.submitted_at = now()
                flow.set_step(db, app, "SUBMITTED", "Сайт подтвердил получение заявки", browser_status="closed",
                              confirmation_url=browser.page.url if browser else None)
                flow.notify(db, app, job, "Отклик отправлен: подтверждено сайтом")
            else:
                flow.set_step(db, app, "SUBMISSION_UNCERTAIN", "Нет однозначного подтверждения сайта. Повторная отправка заблокирована.", browser_status="waiting")
                flow.notify(db, app, job, "Проверьте результат отправки")
            app.command = None
            db.commit()
        if confirmed:
            await self.close(application_id)

    async def verify(self, application_id: str) -> None:
        browser = self.sessions.get(application_id)
        with self.session_factory() as db:
            app = db.get(Application, application_id)
            if not app or app.state != "SUBMISSION_UNCERTAIN":
                return
            app.command = None
            db.commit()
        if browser:
            try:
                await self.finish(application_id, await browser.adapter.verify(browser.page))
                return
            except Exception:
                pass
        with self.session_factory() as db:
            app = db.get(Application, application_id)
            if app:
                flow.set_step(db, app, "SUBMISSION_UNCERTAIN", "Исходная сессия недоступна. Проверьте письмо или статус на сайте; автоматический повтор отключён.")
                db.commit()

    async def failure(self, application_id: str, exc: Exception) -> None:
        from playwright.async_api import Error as BrowserError
        from playwright.async_api import TimeoutError as BrowserTimeout

        browser = self.sessions.get(application_id)
        close_browser = False
        with self.session_factory() as db:
            app = db.get(Application, application_id)
            if not app:
                return
            if app.state in {"CANCELLED", "PAUSED"}:
                return
            if isinstance(exc, RetryLater) and not app.submit_intent_at:
                flow.set_step(db, app, "QUEUED", str(exc), retry_at=exc.retry_at.isoformat(),
                              browser_status="closed", error_code="daily_limit")
                app.command = None
                db.commit()
                await self.close(application_id)
                return
            site_error = exc if isinstance(exc, ApplicationSiteError) else None
            transient = bool(site_error and site_error.transient) or isinstance(exc, (TimeoutError, ConnectionError, BrowserTimeout)) or (
                isinstance(exc, BrowserError) and any(reason in str(exc) for reason in (
                    "net::ERR_CONNECTION", "net::ERR_TIMED_OUT", "net::ERR_NETWORK_CHANGED",
                    "net::ERR_NAME_NOT_RESOLVED", "Target page, context or browser has been closed")))
            retries = app.progress.get("retry_count", 0)
            if transient and not app.submit_intent_at and retries < 2 and not self.stopping.is_set():
                delay = max(15 * (3 ** retries), site_error.retry_after if site_error else 0,
                            60 if site_error and site_error.status == 429 else 0)
                if browser:
                    partial = getattr(browser.adapter, "prepared_answers", None)
                    if isinstance(partial, list) and partial:
                        app.answers = partial
                flow.set_step(db, app, "QUEUED", f"Временный сбой. Повторим подготовку через {delay} сек.",
                              retry_count=retries + 1, retry_at=(now() + timedelta(seconds=delay)).isoformat(),
                              browser_status="closed", error_code=site_error.code if site_error else "temporary_failure")
                app.command = None
                db.commit()
                await self.close(application_id)
                return
            message = str(exc)[:1500] if isinstance(exc, (NeedsAttention, ValueError)) else f"Ошибка браузера: {type(exc).__name__}. Возобновите отклик после проверки."
            state = ("SUBMISSION_UNCERTAIN" if app.submit_intent_at else "FAILED" if transient else
                     "NEEDS_HUMAN_ACTION" if isinstance(exc, (NeedsAttention, ValueError)) else "FAILED")
            questions = getattr(exc, "questions", [])
            app.answers = getattr(exc, "answers", app.answers)
            if browser and not app.submit_intent_at and callable(getattr(browser.adapter, "handoff", None)):
                try:
                    prepared, visible_fields = await browser.adapter.handoff(browser.page)
                    app.answers = list({item.get("question", ""): item
                                        for item in [*prepared, *(app.answers or [])]}.values())
                    questions = list({item.get("question", ""): item
                                      for item in [*visible_fields, *questions]}.values())
                except Exception as handoff_error:
                    # Keep the original failure and captured answers; external
                    # error messages may contain filled personal information.
                    audit(db, "handoff_unavailable", {"error": type(handoff_error).__name__}, app)
            if browser and browser.page:
                app.progress = {**app.progress, "application_url": browser.page.url}
                root = settings().data_dir / "artifacts" / app.id / str(app.attempt_id)
                try:
                    await browser.page.screenshot(path=str(root / "error.png"), full_page=True)
                    flow.store_artifact(db, app, root / "error.png")
                    app.progress = {**app.progress, "screenshot": "error.png"}
                except Exception:
                    pass
            flow.set_step(db, app, state, message, fields=questions,
                          questions=[q.get("question", "") for q in questions],
                          retry_at=None, error_code="submission_uncertain" if app.submit_intent_at else
                          site_error.code if site_error else "needs_input" if isinstance(exc, (NeedsAttention, ValueError)) else "preparation_failed",
                          browser_status="waiting" if browser else "closed")
            close_browser = state == "FAILED" or (state == "NEEDS_HUMAN_ACTION" and settings().application_browser_headless)
            if close_browser:
                app.progress = {**app.progress, "browser_status": "closed"}
            app.command = None
            job = db.get(Job, app.job_id)
            if job:
                flow.notify(db, app, job, "Требуется действие: " + message[:500])
            db.commit()
        if close_browser:
            await self.close(application_id)
