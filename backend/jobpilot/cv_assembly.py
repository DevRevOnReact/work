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


def assemble(blocks: list[Block], content: bytes, items: list[dict], *,
             allow_replace: bool = True) -> tuple[list[Block], bytes, list[dict]]:
    positions = {}
    section = ""
    for i, b in enumerate(blocks):
        if b.kind == "heading":
            section = b.text
            if section == "Experience" and i + 1 < len(blocks) and blocks[i + 1].kind in {"text", "bullet"}:
                positions[-1] = i + 1
        if section == "Experience" and b.kind == "subheading":
            pos = i + 1
            while pos < len(blocks) and blocks[pos].kind == "meta":
                pos += 1
            positions[i] = pos
    counts = Counter(blocks[i].text for i in positions)
    existing = [b.text for b in blocks if b.kind == "bullet"]
    additions: dict[int, list[Block]] = {}
    replaced: set[int] = set()
    used: list[dict] = []
    output = blocks
    for item in items:
        match = item.get("match")
        if not match:
            continue
        employer = match["employer"].translate(str.maketrans("—–‑", "---"))
        if "index" in match:
            if match["index"] not in positions or (
                match["index"] != -1 and blocks[match["index"]].text != employer
            ):
                continue
            pos = positions[match["index"]]
        elif counts[employer] != 1:
            continue
        else:
            pos = next(pos for i, pos in positions.items() if blocks[i].text == employer)
        text = item["text"]
        duplicates = [old for old in existing if similar_claim(text, old)]
        remove = None
        if allow_replace and duplicates and "index" in match:
            for j in range(pos, len(blocks)):
                if blocks[j].kind in {"subheading", "heading"}:
                    break
                if (
                    duplicates == [blocks[j].text]
                    and j not in replaced
                    and len(blocks[j].text.split()) < 10
                    and len(text) > len(blocks[j].text)
                    and not any(c.isdigit() for c in blocks[j].text)
                ):
                    remove = j
                    break
        if duplicates and remove is None:
            continue
        bucket = additions.setdefault(pos, [])
        bucket.append(Block("bullet", text))
        candidate = []
        for i, block in enumerate(blocks):
            candidate.extend(additions.get(i, []))
            if i not in replaced and i != remove:
                candidate.append(block)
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
        if remove is not None:
            replaced.add(remove)
        existing.append(text)
        used.append(item)
    return output, content, used
