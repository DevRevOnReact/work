"""Address editable paragraphs by their position in a verified PDF snapshot."""

from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from .cv_chat import UNSAFE, Change, Reply, propose
from .cv_insert import generate_case
from .cv_pdf import Block
from .domain import JobInput


class BlockEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["move", "delete", "edit", "rewrite", "before", "after", "append"]
    manual: bool = False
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
    first = indices[0]
    if len(indices) != len(edit.indices) or first < 0 or indices[-1] >= len(rows):
        raise HTTPException(422, "Некорректное выделение.")
    if edit.action == "append":
        if len(indices) != 1 or blocks[first].kind not in {"heading", "subheading"}:
            raise HTTPException(422, "Укажите компанию или проект.")
        group = first
    else:
        if "group" not in rows[first] or any(rows[i].get("group") != rows[first]["group"] for i in indices):
            raise HTTPException(422, "Выберите пункты одной компании или одного раздела.")
        group = rows[first]["group"]
    insert = edit.action in {"before", "after", "append"}
    if edit.manual and not insert:
        raise HTTPException(422, "Выберите место для нового пункта.")
    if edit.action == "move":
        if len(indices) != 2 or rows[first]["section"] not in {"Experience", "Selected Projects"}:
            raise HTTPException(422, "Выберите два пункта одной компании или проекта.")
        # The request preserves direction, unlike the sorted selection above.
        source, destination = edit.indices
        moved = blocks.copy()
        moved.insert(destination, moved.pop(source))
        return moved, {"message": "Порядок пунктов изменён.", "changes": [
            {"index": i, "before": blocks[i].text, "after": moved[i].text}
            for i in range(first, indices[-1] + 1) if moved[i] != blocks[i]
        ]}
    if edit.action == "delete":
        if rows[first]["section"] not in {"Experience", "Selected Projects"}:
            raise HTTPException(422, "Выберите пункты опыта или проекта.")
        result = [block for i, block in enumerate(blocks) if i not in indices]
        removed = [{"before": blocks[i].text, "after": "", "topic": blocks[group].text} for i in indices]
        message = "Пункт удалён." if len(indices) == 1 else f"Удалено пунктов: {len(indices)}."
        return result, {"message": message, "changes": removed}
    if edit.action == "edit" or edit.manual:
        text = " ".join(instruction.split())
        if (not insert and len(indices) != 1) or not text.isprintable() or not 1 <= len(text) <= 700:
            raise HTTPException(422, "Введите один абзац до 700 символов.")
    if insert:
        section = next((b.text for b in reversed(blocks[: group + 1]) if b.kind == "heading"), "")
        end = next(
            (i for i in range(group + 1, len(blocks)) if blocks[i].kind in {"heading", "subheading"}),
            len(blocks),
        )
        if section not in {"Experience", "Selected Projects"} or (
            blocks[group].kind == "heading"
            and end < len(blocks)
            and blocks[end].kind == "subheading"
            and not any(b.kind in {"text", "bullet"} for b in blocks[group + 1 : end])
        ):
            raise HTTPException(422, "Укажите место работы или проект для нового пункта.")
        selected = [] if edit.action == "append" else indices
        if not edit.manual:
            if not all(rows[i]["generate"] for i in selected):
                raise HTTPException(422, "Для этого пункта доступна только ручная правка.")
            text = generate_case(blocks, group, end, section, selected, instruction, job, trace)
        at = end if edit.action == "append" else first if edit.action == "before" else indices[-1] + 1
        message = "Пункт добавлен." if edit.manual else "Проверьте новый кейс и нажмите «Применить»."
        reply = Reply(message=message, changes=[Change(index=at, text=text)])
    elif edit.action == "edit":
        reply = Reply(message="Текст обновлён.", changes=[Change(index=first, text=text)])
    else:
        if not all(rows[i]["generate"] for i in indices):
            raise HTTPException(422, "Для этого пункта доступна только ручная правка.")
        reply = propose(blocks, instruction, job, [], trace, selection=indices)
    if not reply.changes:
        raise HTTPException(422, reply.message)
    result = blocks.copy()
    changes = []
    for change in reply.changes:
        i = change.index
        if not insert and i not in indices:
            raise HTTPException(422, "Ответ вышел за пределы выделения. Повторите запрос.")
        before = "" if insert else blocks[i].text
        if change.text == before:
            raise HTTPException(422, "Текст не изменился.")
        if insert:
            result.insert(i, Block("bullet", change.text))
        else:
            result[i] = Block(blocks[i].kind, change.text)
        if any(b.text.casefold() == change.text.casefold() for j, b in enumerate(result) if j != i):
            raise HTTPException(422, "Такой текст уже есть в CV. Уточните, чем отличается новый пункт.")
        changes.append({"before": before, "after": change.text, "index": i, "topic": blocks[group].text})
    return result, {"message": reply.message, "changes": changes}
