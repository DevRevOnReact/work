from io import BytesIO

from pypdf import PdfReader

from jobpilot.cv_pdf import Block, SECTION_ORDER, cv_blocks, render_pdf, section_blocks
from jobpilot.domain import Profile
from jobpilot.tailoring import ats_plan
from test_tailoring import job


def test_reference_section_order_and_source_boundaries():
    source = """Jane Doe
Applied AI Engineer | Python
Batumi, Georgia
Summary
I build Python APIs.
Technical Skills
Python and data | Python PostgreSQL
Work experience
Acme | Software Engineer
Sep 2020 - Present | Remote
• Connected generation jobs with retries.
Settings persist through checkout.
• Built reporting APIs with PostgreSQL.
Selected Projects
Ticket classifier
Built a classifier using Python and Pydantic to validate
the output, including ambiguous requests.
Education
School | Software Engineering | 2020
Languages
English B2 | Russian native"""
    profile = Profile(full_name="Jane Doe", location="georgia", resume_text=source)
    blocks = cv_blocks(profile, job(), ats_plan(profile, job()))
    assert [b.text for b in blocks if b.kind == "heading"] == list(SECTION_ORDER)
    assert sum(b.text.casefold() == "georgia" for b in blocks) == 0
    projects = section_blocks("Selected Projects", ["Ticket classifier", "Built a classifier using Python and Pydantic to validate",
        "the output, including ambiguous requests."])
    assert [b.kind for b in projects] == ["subheading", "text"]
    assert projects[-1].text.endswith("validate the output, including ambiguous requests.")
    assert any(b.kind == "bullet" and b.text.endswith("Settings persist through checkout.")
               for b in section_blocks("Experience", ["• Connected generation jobs with retries.", "Settings persist through checkout."]))
    assert not any("Settings persist through checkout." in b.text for b in blocks)
    pdf = render_pdf(blocks)
    reader = PdfReader(BytesIO(pdf))
    assert len(reader.pages) == 1
    text = reader.pages[0].extract_text()
    assert "Selected Projects" not in text
    assert "Ticket classifier" not in text and text.index("Experience") < text.index("Technical Skills")
    assert "Sep 2020 - Present" in text and "2020" in text
    assert float(reader.pages[0].mediabox.width) > 595
    font_resources = reader.pages[0]["/Resources"]["/Font"].get_object().values()
    assert any("/FontFile2" in font.get_object()["/FontDescriptor"].get_object()
               for font in font_resources if "/FontDescriptor" in font.get_object())


def test_pdf_bytes_repeat_and_cyrillic_is_selectable():
    blocks = [Block("name", "Данил Ревякин"), Block("heading", "Experience"),
              Block("text", "Разработал API для обработки заказов. Literal <xml> & text.")]
    first = render_pdf(blocks)
    render_pdf([Block("text", "Different subset ABC xyz")])
    assert render_pdf(blocks) == first
    text = PdfReader(BytesIO(first)).pages[0].extract_text()
    assert "Данил Ревякин" in text and "Literal <xml> & text." in text


def test_long_cv_wraps_without_losing_experience():
    blocks = [Block("name", "Jane Doe"), Block("heading", "Experience")]
    blocks += [Block("bullet", f"Project {i}: Built Python APIs. " + "Implemented typed request contracts. " * 7) for i in range(45)]
    pdf = PdfReader(BytesIO(render_pdf(blocks)))
    assert len(pdf.pages) > 2
    text = " ".join(page.extract_text() for page in pdf.pages)
    assert all(f"Project {i}:" in text for i in range(45))


def test_header_filters_do_not_remove_technical_terms_or_work_contacts():
    from jobpilot.cv_presentation import header_line, languages
    assert header_line("React Native Engineer | Remote EMEA | B2B only") == "React Native Engineer"
    assert header_line("native@example.org | Telegram: https://t.me/me") == "native@example.org"
    assert languages(["Russian (native)", "English B2, Spanish A2", "English B2"]) == ["English B2 | Spanish A2"]
    assert languages(["Русский — родной"]) == []
