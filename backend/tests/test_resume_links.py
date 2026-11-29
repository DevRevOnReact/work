"""Exact URL provenance: hidden hyperlinks, selected uploads and no generated addresses."""
import asyncio
from io import BytesIO
from zipfile import ZipFile

import pytest
from pypdf import PdfWriter
from pypdf.annotations import Link

from jobpilot.answers import AnswerEngine, NeedsAttention
from jobpilot.application_assistant import static_answer
from jobpilot.domain import Profile
from jobpilot.evidence import unsupported_claims
from jobpilot.resume_links import collect_links, link_answer
from jobpilot.resumes import parse_resume
from jobpilot.tailoring import resume_contexts
from jobpilot.vacancy_inspector import question
from test_resumes import pdf_bytes
from test_tailoring import add_resume


def test_pdf_hidden_links_are_read_without_adding_urls_to_resume_history():
    writer = PdfWriter(clone_from=BytesIO(pdf_bytes("Jane Doe\nPortfolio\nGitHub\nLinkedIn\nPython engineer")))
    for url, y in [("https://jane.example/", 726), ("https://github.com/jane", 712), ("https://www.linkedin.com/in/jane", 698)]:
        writer.add_annotation(page_number=0, annotation=Link(rect=(50, y - 2, 180, y + 12), url=url))
    writer.add_annotation(page_number=0, annotation=Link(rect=(0, 0, 1, 1), url="javascript:alert(1)"))
    stream = BytesIO(); writer.write(stream)
    parsed = parse_resume(stream.getvalue(), "cv.pdf")
    assert "https://" not in parsed.text
    assert parsed.facts["portfolio"] == "https://jane.example/"
    assert parsed.facts["github"] == "https://github.com/jane"
    assert parsed.facts["linkedin"] == "https://www.linkedin.com/in/jane"
    assert len(parsed.facts["resume_links"]) == 3
    assert all(row["source"] == "pdf_hyperlink" for row in parsed.facts["resume_links"])


def test_docx_relationships_headers_and_field_codes_use_only_linked_safe_targets():
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        archive.writestr("word/document.xml", '''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>
            <w:p><w:r><w:t>Jane Doe</w:t></w:r></w:p><w:p><w:hyperlink r:id="git"><w:r><w:t>GitHub</w:t></w:r></w:hyperlink></w:p>
            <w:p><w:hyperlink r:id="bad"><w:r><w:t>Unsafe</w:t></w:r></w:hyperlink></w:p>
            <w:p><w:r><w:instrText> HYPERLINK </w:instrText></w:r><w:r><w:instrText>"https://demo.example/app?ref=cv&amp;lang=en" </w:instrText></w:r><w:r><w:t>Project demo</w:t></w:r></w:p>
            </w:body></w:document>''')
        archive.writestr("word/_rels/document.xml.rels", '''<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
            <Relationship Id="git" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="https://github.com/jane" TargetMode="External"/>
            <Relationship Id="bad" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="file:///secret" TargetMode="External"/>
            <Relationship Id="orphan" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="https://unused.invalid/" TargetMode="External"/>
            </Relationships>''')
        archive.writestr("word/header1.xml", '''<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:p><w:hyperlink r:id="site"><w:r><w:t>Portfolio</w:t></w:r></w:hyperlink></w:p></w:hdr>''')
        archive.writestr("word/_rels/header1.xml.rels", '''<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="site" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="https://jane.example/" TargetMode="External"/></Relationships>''')
    parsed = parse_resume(stream.getvalue(), "cv.docx")
    assert parsed.facts["github"] == "https://github.com/jane" and parsed.facts["portfolio"] == "https://jane.example/"
    urls = {row["url"] for row in parsed.facts["resume_links"]}
    assert urls == {"https://github.com/jane", "https://jane.example/", "https://demo.example/app?ref=cv&lang=en"}


def test_contact_site_does_not_select_employer_project_or_repository_as_personal_profile():
    parsed = parse_resume(b"Jane Doe\nhttps://jane.example/\nhttps://github.com/jane\nSummary\nPython engineer\nWork experience\nCompany: https://company.example/\nProjects\nDemo: https://demo.example/app\nhttps://github.com/jane/project", "cv.txt")
    assert parsed.facts["portfolio"] == "https://jane.example/"
    assert parsed.facts["github"] == "https://github.com/jane"
    assert link_answer("Please share project links", parsed.facts["resume_links"])["answer"]
    repositories_only = parse_resume(b"Jane Doe\nProjects\nhttps://github.com/jane/project", "cv.txt")
    assert repositories_only.facts["github"] is None and not repositories_only.facts["portfolio"]


@pytest.mark.parametrize("label,expected", [
    ("LinkedIn profile URL (optional)", "https://linkedin.com/in/jane"),
    ("Please provide a link to your LinkedIn profile", "https://linkedin.com/in/jane"),
    ("GitHub profile", "https://github.com/jane"),
    ("Your personal website", "https://jane.example/"),
    ("Portfolio / personal website", "https://jane.example/"),
    ("Please share your website", "https://jane.example/"),
    ("Telegram", "https://t.me/jane"),
    ("Please provide a link to ProjectDemo", "https://demo.example/"),
])
def test_link_cards_use_exact_selected_resume_values_without_model_or_stale_approved_answer(label, expected):
    links = collect_links("Jane Doe\nPortfolio: https://jane.example/\nhttps://github.com/jane\nhttps://linkedin.com/in/jane\nhttps://t.me/jane\nProjects\nProjectDemo: https://demo.example/")
    profile = Profile(active_resume_id="selected", resume_links=links, github="https://wrong.example/", portfolio="https://wrong.example/")
    value, evidence, note = static_answer(question(label, kind="url"), profile, {"github profile": "https://stale.example/"})
    assert value == expected and evidence and all(key.startswith("resume.link.") for key in evidence)
    answer = asyncio.run(AnswerEngine(profile, {}).answer(label, ""))
    assert answer["answer"] == expected


def test_missing_ambiguous_and_technical_link_questions_do_not_guess():
    links = collect_links("Portfolio: https://first.example/\nPortfolio: https://second.example/")
    assert link_answer("Portfolio", links)["answer"] == ""
    assert link_answer("GitHub", links)["answer"] == ""
    assert link_answer("Explain GitHub API authentication", links) is None
    assert link_answer("Do you consent to sharing your LinkedIn profile?", links) is None
    profile = Profile(active_resume_id="selected", resume_links=links, github="https://stale.example/")
    with pytest.raises(NeedsAttention):
        asyncio.run(AnswerEngine(profile, {}).answer("GitHub profile", ""))


def test_selected_upload_links_are_not_overridden_or_filled_from_other_resume(db, tmp_path, monkeypatch):
    first = add_resume(db, tmp_path, "Jane Doe\nReact\nhttps://github.com/frontend", "frontend.txt", monkeypatch)
    second = add_resume(db, tmp_path, "Jane Doe\nPython\nhttps://github.com/backend", "backend.txt", monkeypatch)
    third = add_resume(db, tmp_path, "Jane Doe\nRust", "no-links.txt", monkeypatch)
    contexts = {resume.id: profile for resume, profile in resume_contexts(db, Profile(github="https://github.com/stale", portfolio="https://stale.invalid/"))}
    assert contexts[first.id].github == "https://github.com/frontend"
    assert contexts[second.id].github == "https://github.com/backend"
    assert contexts[third.id].github is None and not contexts[third.id].portfolio


def test_recruiter_link_reply_uses_selected_resume_without_any_model_call(db, tmp_path, monkeypatch):
    from uuid import uuid4
    import httpx
    from jobpilot.config import settings
    from jobpilot.reply_assistant import DraftInput, generate, prepare
    resume = add_resume(db, tmp_path, "Jane Doe\nhttps://github.com/jane\nSummary\nPython engineer", "cv.txt", monkeypatch)
    request = DraftInput(id=uuid4(), resume_id=resume.id, question="Please share your GitHub profile URL")
    context = prepare(db, request)
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.invalid")
    monkeypatch.setattr(httpx, "post", lambda *a, **k: pytest.fail("Exact resume links do not require an LLM"))
    result = generate(request, context)
    assert result["variants"]["professional"] == "https://github.com/jane"
    assert result["evidence_ids"] and all(key in result["facts"] for key in result["evidence_ids"])


def test_unknown_generated_url_is_rejected_and_exact_source_url_is_allowed():
    facts = {"resume.link.0": "Portfolio: https://jane.example/"}
    assert "unverified resume link" in unsupported_claims("My portfolio: https://made-up.invalid/", facts, list(facts))
    assert not unsupported_claims("My portfolio: https://jane.example/", facts, list(facts))


def test_embedded_url_query_and_punctuation_are_preserved_exactly():
    url = "https://demo.example/view?id=123&token=aB!"
    assert collect_links("", [{"url": url, "label": "Project demo", "source": "pdf_hyperlink"}])[0]["url"] == url


@pytest.mark.parametrize("url", ["javascript:alert(1)", "file:///etc/passwd", "data:text/html,hi", "https://user:secret@example.com/", "https://example.com/\nsecret", "https://example.com:bad/", "https://" + "x" * 2100])
def test_unsafe_targets_are_not_available_to_copy_or_generation(url):
    assert not collect_links("", [{"url": url, "label": "Portfolio", "source": "pdf_hyperlink"}])
