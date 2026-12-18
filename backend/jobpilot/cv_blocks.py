"""Address editable paragraphs by their position in a verified PDF snapshot."""

from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from .cv_chat import UNSAFE, Change, Reply, propose
from .cv_pdf import Block
from .domain import JobInput


class BlockEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["edit", "rewrite", "before", "after"]
    indices: list[StrictInt] = Field(min_length=1, max_length=8)


def describe(blocks: list[Block]) -> list[dict]:
    rows = []
    section = ""
    group = -1
    for i, block in enumerate(blocks):
        if block.kind == "heading":
            section = block.text
            group = i
        elif block.kind == "subheading":
            group = i
        row: dict = {"kind": block.kind, "text": block.text}
        if section and block.kind in {"text", "bullet"}:
            row.update(
                section=section,
                group=group,
                generate=section in {"Experience", "Selected Projects", "Summary", "Technical Skills"}
                and not UNSAFE.search(block.text),
            )
        rows.append(row)
    return rows


def edit_blocks(
    blocks: list[Block], edit: BlockEdit, instruction: str, job: JobInput, trace: dict
) -> tuple[list[Block], dict]:
    rows = describe(blocks)
    indices = sorted(set(edit.indices))
    if (
        len(indices) != len(edit.indices)
        or indices[0] < 0
        or indices[-1] >= len(rows)
        or any("group" not in rows[i] for i in indices)
        or len({rows[i]["group"] for i in indices}) != 1
    ):
        raise HTTPException(422, "Выберите пункты одной компании или одного раздела.")
    first = indices[0]
    section = rows[first]["section"]
    insert = edit.action in {"before", "after"}
    if insert and section not in {"Experience", "Selected Projects"}:
        raise HTTPException(422, "Добавить кейс можно в опыт или проекты.")
    if edit.action == "edit":
        text = " ".join(instruction.split())
        if len(indices) != 1 or not text.isprintable() or not 1 <= len(text) <= 700:
            raise HTTPException(422, "Введите один абзац до 700 символов.")
        reply = Reply(message="Текст обновлён.", changes=[Change(index=first, text=text)])
    else:
        if not all(rows[i]["generate"] for i in indices):
            raise HTTPException(422, "Для этого пункта доступна только ручная правка.")
        reply = propose(blocks, instruction, job, [], trace, selection=indices, insert=insert)
    if not reply.changes:
        raise HTTPException(422, reply.message)
    result = blocks.copy()
    changes = []
    # The model can supply prose only. Placement and section structure stay server-owned.
    for change in reply.changes:
        i = change.index
        if i not in indices or (insert and len(reply.changes) != 1):
            raise HTTPException(422, "Ответ вышел за пределы выделения. Повторите запрос.")
        before = "" if insert else blocks[i].text
        if change.text == before:
            raise HTTPException(422, "Текст не изменился.")
        if insert:
            i = first if edit.action == "before" else indices[-1] + 1
            result.insert(i, Block("bullet", change.text))
        else:
            result[i] = Block(blocks[i].kind, change.text)
        if any(b.text.casefold() == change.text.casefold() for j, b in enumerate(result) if j != i):
            raise HTTPException(422, "Такой текст уже есть в CV. Уточните, чем отличается новый пункт.")
        changes.append(
            {"before": before, "after": change.text, "index": i, "topic": blocks[rows[first]["group"]].text}
        )
    message = "Новый кейс готов. Проверьте факты перед добавлением." if insert else reply.message
    return result, {"message": message, "changes": changes}
