"""Per-document generated scenarios. Never promote these to stored candidate facts."""

import re
from collections.abc import Callable
from io import BytesIO

from pypdf import PdfReader
from sqlalchemy.orm import Session

from . import cv_alternatives as alt
from . import cv_synthesizer as synth
from .cv_cache import cached
from .cv_focus import sentences
from .cv_knowledge import similar_claim
from .cv_pdf import Block, render_pdf
from .cv_periods import block_periods
from .cv_practice import clean_case, problems
from .cv_pipeline import implementation
from .cv_review import _tools, interview_issues
from .cv_role import RoleTerm
from .cv_technology import references, validate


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


_GENERIC = frozenset(
    [
        "also",
        "api",
        "use",
        "such",
        "both",
        "their",
        "them",
        "through",
        "result",
        "reduce",
        "cache",
        "prevent",
        "return",
        "keep",
        "without",
        "same",
        "each",
        "ensure",
        "process",
        "instead",
    ]
)


def _subjects(text: str) -> set[str]:
    """Project nouns, excluding generic prose, stack names and version numbers."""
    tools = alt.anchors(" ".join(_tools(text)))
    return alt.anchors(text) - tools - _GENERIC


def _covered(text: str, old: str) -> bool:
    """An existing implementation may subsume a shorter paraphrase, not the reverse."""
    if text.casefold() == old.casefold():
        return True
    parts = sentences(text)
    if len(parts) > 1:
        # A common outcome should not hide different engineering decisions.
        return all(_covered(part, old) for part in parts)
    prior = sentences(old)
    if len(prior) > 1:
        # Tool and operation must occur in the same source statement.
        return any(_covered(text, part) for part in prior)
    if not set(re.findall(r"\d+(?:\.\d+)*", text)) <= set(re.findall(r"\d+(?:\.\d+)*", old)):
        return False
    subject = _subjects(text)
    overlap = subject & _subjects(old)
    if not _tools(text) <= _tools(old) or not set(references(text)) <= set(references(old)):
        return False
    mechanisms = implementation(text)
    if not mechanisms <= implementation(old):
        return False
    # An overlap in technologies alone is not a duplicate. Prefer the source
    # over a differently worded recap of the same operation on the same object.
    return len(overlap) >= 0.75 * len(subject) and (
        similar_claim(text, old) or bool(mechanisms and len(overlap) >= 2)
    )


def _combine(first: dict, second: dict, period: str) -> dict | None:
    """Join complementary operations on one source workflow without inventing causality."""
    if (
        not first.get("workflow_id")
        or first["workflow_id"] != second.get("workflow_id")
        or first.get("combined")
        or second.get("combined")
    ):
        return None
    left, right = first["text"], second["text"]
    parts, more = sentences(left), sentences(right)
    if not parts or not more or len(_subjects(parts[0]) & _subjects(more[0])) < 2:
        return None
    if any(
        a.tech == b.tech and a.version != b.version
        for a in references(left)
        if not a.feature
        for b in references(right)
        if not b.feature
    ):
        return None
    shared_outcome = ""
    if len(parts) > 1 and len(more) > 1 and _covered(more[-1], parts[-1]):
        shared_outcome = parts.pop()
        more.pop()
    for sentence in more:
        if not any(_covered(sentence, existing) for existing in parts):
            parts.append(sentence)
    if shared_outcome:
        parts.append(shared_outcome)
    text = " ".join(parts)
    if len(text.split()) > 52 or interview_issues(text) or validate(text, period) or problems(text):
        return None
    targets = list(dict.fromkeys(first.get("targets", []) + second.get("targets", [])))
    return {**first, "text": text, "targets": targets, "combined": True}


def assemble(
    blocks: list[Block], content: bytes, items: list[dict], *, allow_replace: bool = True,
    align: Callable[[list[Block]], list[Block]] | None = None,
) -> tuple[list[Block], bytes, list[dict]]:
    """Only generated bullets may be consolidated. Never replace source accomplishments."""
    positions: dict[int, int] = {}
    originals: dict[int, list[str]] = {}
    periods = block_periods(blocks)
    section = ""
    role = -1
    for i, b in enumerate(blocks):
        if b.kind == "heading":
            section, role = b.text, -1
        elif section == "Experience":
            if b.kind == "subheading":
                role = i
            elif b.kind in {"text", "bullet"}:
                positions.setdefault(role, i)
                originals.setdefault(role, []).append(b.text)
    source_texts = {line.casefold() for lines in originals.values() for line in lines}
    additions: list[tuple[int, dict]] = []
    output = blocks
    for item in items:
        match = item.get("match")
        if not match:
            continue
        employer = match["employer"].translate(str.maketrans("—–‑", "---"))
        if "index" in match:
            role = match["index"]
            if role not in positions or (role != -1 and blocks[role].text != employer):
                continue
        else:
            matching = [i for i in positions if i != -1 and blocks[i].text == employer]
            if len(matching) != 1:
                continue
            role = matching[0]
        text = clean_case(item["text"])
        item = {**item, "text": text}
        period = periods.get(role, "")
        # Suppress verbatim repeats across the document. Interpret similar
        # language only within one role, never as evidence at another company.
        if text.casefold() in source_texts or any(
            text.casefold() == d["text"].casefold() for _, d in additions
        ):
            continue
        if validate(text, period) or interview_issues(text) or problems(text):
            continue
        previous = [(i, old) for i, (r, old) in enumerate(additions) if r == role]
        if any(_covered(text, old) for old in originals[role]) or any(
            _covered(text, old["text"]) for _, old in previous
        ):
            continue
        proposed = additions.copy()
        for i, old in previous:
            merged = _combine(old, item, period) if allow_replace else None
            if merged and any(j > i and _covered(other["text"], merged["text"]) for j, other in previous):
                # Folding this case into an earlier one would hide an intervening
                # entry on replay of the saved PDF.
                continue
            if merged:
                proposed[i] = (role, merged)
                text = merged["text"]
                break
        else:
            proposed.append((role, item))
        insertions: dict[int, list[Block]] = {}
        for target, draft in proposed:
            insertions.setdefault(positions[target], []).append(Block("bullet", draft["text"]))
        candidate = []
        for i, block in enumerate(blocks):
            candidate.extend(insertions.get(i, []))
            candidate.append(block)
        if align:
            candidate = align(candidate)
        pdf = render_pdf(candidate, compact=True)
        pages = PdfReader(BytesIO(pdf)).pages
        if len(pages) > 2:
            continue
        rendered = "".join("".join(page.extract_text().split()) for page in pages)
        if "".join(text.split()) not in rendered:
            continue
        output, content, additions = candidate, pdf, proposed
    return output, content, [item for _, item in additions]
