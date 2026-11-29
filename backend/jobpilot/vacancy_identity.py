"""Stable vacancy keys shared by notifications, reviews and application policy."""
import hashlib
import json
import re
import unicodedata
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import func, select, text as sql_text
from sqlalchemy.orm import Session

from .models import NotificationSeen


def clean(value: Any) -> str:
    value = unicodedata.normalize("NFKC", str(value or "")).casefold().replace("ё", "е")
    # Keep meaningful technology punctuation (C++, C#, .NET).
    return " ".join(re.findall(r"[^\W_]+(?:[+#]+)?|(?<!\w)\.[^\W_]+", value))


def canonical_url(value: str) -> str:
    p = urlsplit(value.strip())
    query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
             if not k.casefold().startswith("utm_") and k.casefold() not in {"source", "ref", "referrer", "gh_src"}]
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), urlencode(sorted(query)), ""))


def identity(job: dict[str, Any]) -> str:
    provider, external = job.get("provider"), job.get("original_external_id") or job.get("external_id")
    parts = ["ats", provider, external] if provider in {"greenhouse", "ashby", "lever", "linkedin"} and external else ["url", canonical_url(job.get("canonical_url", ""))]
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def same_vacancy(first: dict[str, Any], second: dict[str, Any]) -> bool:
    a, b = first.get("canonical_url"), second.get("canonical_url")
    if bool(a and b and canonical_url(a) == canonical_url(b)) or identity(first) == identity(second):
        return True
    if (first.get("provider") == second.get("provider") and first.get("provider") in {"greenhouse", "ashby", "lever"}
            and all(item.get("external_id") and not str(item["external_id"]).startswith("apply:") for item in (first, second))):
        return False  # Distinct authoritative ATS IDs override a generic shared apply form.
    urls_a = {canonical_url(str(first.get("canonical_url", "")))} | ({application_target(first)} if application_target(first) else set())
    urls_b = {canonical_url(str(second.get("canonical_url", "")))} | ({application_target(second)} if application_target(second) else set())
    urls_a.discard("")
    urls_b.discard("")
    if urls_a & urls_b:
        return True
    if first.get("provider") == second.get("provider"):
        return False  # Distinct requisitions on the same board survive even with copied descriptions.
    if not all(clean(first.get(k)) and clean(first.get(k)) == clean(second.get(k)) for k in ("company", "title", "location")):
        return False
    if first.get("content_signature") and first["content_signature"] == second.get("content_signature"):
        return True
    from rapidfuzz.fuzz import ratio
    content_a, content_b = clean(first.get("description")), clean(second.get("description"))
    return min(len(content_a), len(content_b)) >= 120 and ratio(content_a, content_b) >= 97


def application_target(job: dict[str, Any]) -> str:
    url = canonical_url(str(job.get("application_url") or ""))
    parts = urlsplit(url)
    path = [part for part in parts.path.split("/") if part]
    generic = {"apply", "application", "careers", "jobs", "openings", "positions", "join-us"}
    return url if parts.query or any(part.casefold() not in generic for part in path[-2:]) else ""


def deduplicate_results(jobs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Keep a whole winning assessment and retain links to its mirrors."""
    from .score_rules import ranking_key
    result: list[dict[str, Any]] = []
    buckets: dict[tuple[str, str, str], list[int]] = {}
    urls: dict[str, set[int]] = {}
    identities: dict[str, set[int]] = {}
    duplicates = 0
    for job in jobs:
        bucket = (clean(job.get("company")), clean(job.get("title")), clean(job.get("location")))
        job_urls = {canonical_url(str(job.get("canonical_url", "")))} | ({application_target(job)} if application_target(job) else set())
        candidates = set(buckets.get(bucket, [])) | identities.get(identity(job), set())
        for url in job_urls:
            candidates |= urls.get(url, set())
        index = next((i for i in sorted(candidates) if same_vacancy(job, result[i])), None)
        if index is None:
            index = len(result)
            result.append(job)
            buckets.setdefault(bucket, []).append(index)
        else:
            duplicates += 1
            peer = result[index]
            if job.get("explanation") or peer.get("explanation"):
                winner = job if ranking_key(job) < ranking_key(peer) else peer
            else:
                def source_key(item: dict[str, Any]) -> tuple[Any, ...]:
                    return (item.get("verification_status") not in {"source_feed_confirmed", "source_confirmed", "public_page_checked"},
                            not item.get("description_complete"), -len(item.get("description", "")), item.get("canonical_url", ""))
                winner = min((job, peer), key=source_key)
            links = set(peer.get("source_mirrors", [])) | job_urls | {peer.get("canonical_url", "")}
            result[index] = {**winner, "source_mirrors": sorted(links - {winner.get("canonical_url", "")})}
        for url in job_urls:
            urls.setdefault(url, set()).add(index)
        identities.setdefault(identity(job), set()).add(index)
    return result, duplicates


def delivery_keys(job: dict[str, Any], channel: str = "telegram") -> set[str]:
    url = canonical_url(job.get("canonical_url", ""))
    keys = {hashlib.sha256(f"{channel}-vacancy-role-v3:{identity(job)}".encode()).hexdigest(),
            hashlib.sha256(f"{channel}-vacancy-url-v2:{url}".encode()).hexdigest()}
    if channel == "telegram":
        keys.add(hashlib.sha256(f"telegram-top-v1:{job.get('canonical_url', '')}".encode()).hexdigest())
    target = application_target(job)
    if target:
        keys.add(hashlib.sha256(f"{channel}-vacancy-url-v2:{target}".encode()).hexdigest())
    return keys


def claim_delivery(db: Session, job: dict[str, Any], channel: str = "telegram", *, legacy_keys: tuple[str, ...] = ()) -> bool:
    """Reserve all aliases atomically, including concurrent searches/review queues."""
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    revision = job.get("explanation", {}).get("source_update")
    duplicate_peer = False
    if not revision:
        # Serialize potential mirrors, while retaining distinct authoritative requisitions.
        if db.get_bind().dialect.name == "postgresql":
            lock = hashlib.sha256((channel + ":" + clean(job.get("company")) + ":" + clean(job.get("title"))).encode()).hexdigest()
            db.execute(sql_text("SELECT pg_advisory_xact_lock(:key)"), {"key": int(lock[:15], 16)})
        from .models import VacancyReview
        peers = db.scalars(select(VacancyReview).where(VacancyReview.notification_id.is_not(None),
            func.lower(func.trim(VacancyReview.data["company"].as_string())) == str(job.get("company", "")).strip().casefold()))
        duplicate_peer = channel == "telegram" and any(same_vacancy(peer.data, job) for peer in peers)
    keys = ({hashlib.sha256(f"{channel}-vacancy-update-v1:{identity(job)}:{revision}".encode()).hexdigest()}
            if revision else delivery_keys(job, channel) | set(legacy_keys))
    # One statement resolves concurrent reservations. Keep newly discovered
    # aliases even for a duplicate, so a later title/URL change cannot resend it.
    claimed = list(db.scalars(insert(NotificationSeen).values([{"id": key} for key in sorted(keys)])
                              .on_conflict_do_nothing().returning(NotificationSeen.id)))
    return len(claimed) == len(keys) and not duplicate_peer
