"""Per-document generated scenarios. Never promote these to stored candidate facts."""

from collections import Counter
from io import BytesIO

from pypdf import PdfReader
from sqlalchemy.orm import Session

from . import cv_alternatives as alt
from . import cv_synthesizer as synth
from .cv_cache import cached
from .cv_knowledge import similar_claim
from .cv_pdf import Block, render_pdf
from .cv_role import RoleTerm


def proposals(db: Session, ctx: dict, instant: list[dict]) -> list[dict]:
    result = []
    row = cached(db, alt.key(ctx))
    if row and row.note == alt.VERSION:
        result.extend(row.projects[0]["proposals"])
    for gap in ctx["gaps"]:
        term = RoleTerm(**gap)
        row = cached(db, synth.keys(ctx, term)[-1])
        if row and row.note == synth.SYNTH:
            result.extend({**item, "skill": term.skill} for item in row.projects[0]["proposals"])
    # Library drafts fill remaining gaps, never repeat a generated case.
    covered = {label for item in result if item.get("match") for label in item.get("covers", [])}
    return result + [item for item in instant if not set(item["covers"]).issubset(covered)]


def assemble(blocks: list[Block], content: bytes, items: list[dict]) -> tuple[list[Block], bytes, list[dict]]:
    positions = {}
    section = ""
    for i, b in enumerate(blocks):
        if b.kind == "heading":
            section = b.text
        if section == "Experience" and b.kind == "subheading":
            pos = i + 1
            while pos < len(blocks) and blocks[pos].kind == "meta":
                pos += 1
            positions[i] = pos
    counts = Counter(blocks[i].text for i in positions)
    existing = [b.text for b in blocks if b.kind == "bullet"]
    additions: dict[int, list[Block]] = {}
    used: list[dict] = []
    output = blocks
    for item in items:
        match = item.get("match")
        if not match:
            continue
        employer = match["employer"].translate(str.maketrans("—–‑", "---"))
        if counts[employer] != 1:
            continue
        text = item["text"]
        if any(similar_claim(text, old) for old in existing):
            continue
        pos = next(pos for i, pos in positions.items() if blocks[i].text == employer)
        bucket = additions.setdefault(pos, [])
        bucket.append(Block("bullet", text))
        candidate = blocks.copy()
        for offset, extra in sorted(additions.items(), reverse=True):
            candidate[offset:offset] = extra
        pdf = render_pdf(candidate, compact=True)
        pages = PdfReader(BytesIO(pdf)).pages
        if len(pages) > 2:
            bucket.pop()
            continue
        rendered = "".join("".join(page.extract_text().split()) for page in pages)
        if "".join(text.split()) not in rendered:
            bucket.pop()
            continue
        output, content = candidate, pdf
        existing.append(text)
        used.append(item)
    return output, content, used
