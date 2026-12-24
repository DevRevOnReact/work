"use client";

import {useState} from "react";
import {ArrowDown, ArrowUpRight, Check, Pencil, Plus} from "lucide-react";
import type {CVBlock} from "./vacancy-cv";
import "./cv-advice.css";

export type ReviewEdit = {index: number; action: "edit" | "after"; text: string};
export type Suggestion = ReviewEdit & {reason: string; requirement?: string};

export function locationLabel(blocks: CVBlock[], index: number) {
  const row = blocks[index];
  if (row?.group === undefined) return "";
  const group = blocks[row.group];
  const number = blocks.slice(0, index + 1).filter(b => b.group === row.group).length;
  return [row.section, group?.kind === "subheading" && group.text, "п. " + number].filter(Boolean).join(" · ");
}

export function AdviceCards({items, blocks, busy, open, apply}: {
  items: Suggestion[]; blocks: CVBlock[]; busy: boolean;
  open: (item: Suggestion) => void; apply: (edits: ReviewEdit[]) => void;
}) {
  const [selected, setSelected] = useState<number[]>([]);
  const ready = items.filter(item => item.text && selected.includes(item.index));
  return <section className="cv-advice" aria-label="Советы по резюме">
    {items.map(item => {
      const {index, reason, text, requirement, action} = item;
      const insert = action === "after";
      const checked = selected.includes(index);
      const canAdd = ["Experience", "Selected Projects"].includes(blocks[index].section || "");
      return <article key={index} data-checked={checked}>
        <div className="advice-location">
          <button disabled={busy} onClick={() => open(item)}>{locationLabel(blocks, index)}<ArrowUpRight size={15}/></button>
        </div>
        <p>{reason}</p>
        {requirement && <details><summary>Из вакансии</summary><p>{requirement}</p></details>}
        <div className="advice-before"><small>{insert ? "После пункта" : "Сейчас"}</small>{blocks[index].text}</div>
        {text && <div className="advice-after"><small>{insert ? "Добавить из резюме" : "Предложение"}</small>{text}</div>}
        <div className="advice-actions">
          {text && <label>
            <input type="checkbox" disabled={busy} checked={checked}
              onChange={() => setSelected(checked ? selected.filter(i => i !== index) : [...selected, index])}/>
            {insert ? "Добавить" : "Заменить"}
          </label>}
          <button disabled={busy} onClick={() => open(item)}><Pencil size={14}/>{text ? "В редакторе" : insert ? "Добавить кейс" : "Изменить"}</button>
          {!insert && canAdd && <button disabled={busy} onClick={() => open({...item, text: "", action: "after",
            reason: "Опишите ещё одну задачу из этого проекта. Укажите, что сделали лично и как проверили результат."})}>
            <Plus size={15}/>Новый кейс</button>}
        </div>
      </article>;
    })}
    {items.some(item => item.text) && <div className="advice-apply">
      <button className="hui-dark" disabled={busy || !ready.length}
        onClick={() => apply(ready.map(({index, action, text}) => ({index, action, text})))}>
        <Check size={16}/>Применить выбранные{ready.length ? " · " + ready.length : ""}
      </button>
      <small>{ready.some(x => x.action === "after") && <ArrowDown size={12}/>} Остальной текст сохранится</small>
    </div>}
  </section>;
}
