"use client";
import { useState } from "react";
import { Copy } from "lucide-react";

export type ApplicationAnswer = {id: string; question: string; answer: string; status: "queued" | "ready" | "needs_input";
  source: string; type: string; required: boolean; required_known?: boolean; options: string[]; choices?: string[]; evidence_ids: string[]; note: string; answer_mode?: string};

export function ApplicationAnswerCards({draftId, answers, facts, busy, onCopy}: {draftId: string; answers: ApplicationAnswer[];
  facts: Record<string, string>; busy: boolean; onCopy: (value: string) => void}) {
  const [edits, setEdits] = useState<Record<string, string>>({});
  const text = (card: ApplicationAnswer) => edits[`${draftId}:${card.id}`] ?? card.answer;
  const edited = (card: ApplicationAnswer) => Boolean(edits[`${draftId}:${card.id}`]?.trim());
  const copyable = answers.filter(card => text(card).trim());
  const questionCount = answers.filter(card => card.source !== "draft").length;
  return <div className="application-answers">
    <div className="panel-heading"><div><h3>{questionCount ? "Ответы по вопросам" : "Отклик по вакансии"}</h3>
      <p>{questionCount ? `${questionCount} вопросов · ` : ""}{answers.filter(c => c.status === "queued").length} готовятся · {answers.filter(c => c.status === "needs_input" && !edited(c)).length} требуют вашего ответа</p></div>
      <button type="button" className="button" disabled={busy || !copyable.length}
        onClick={() => onCopy(copyable.map(card => `${card.question}\n${text(card)}`).join("\n\n"))}><Copy size={15}/> Скопировать все ответы</button>
    </div>
    {answers.map((card, index) => <article className="application-answer" key={card.id}>
      <div className="panel-heading"><h3>{card.source === "draft" ? "Первое сообщение" : `${index}. ${card.question}`}</h3>
        <span className={`badge ${card.status === "ready" ? "purple" : ""}`}>
          {edited(card) ? "Ваш ответ" : card.status === "queued" ? "Готовится" : card.status === "needs_input" ? "Нужно уточнить" : "Готово"}</span></div>
      {card.source !== "draft" && <small>{card.required ? "Обязательный вопрос" : card.required_known ? "Необязательный вопрос" : "Обязательность не указана"} · {card.source === "owner_added" ? "Добавлен вами" : card.source === "vacancy_text" ? "Из текста вакансии" : "Из анкеты работодателя"}</small>}
      {!!card.options.length && <p className="hint">Варианты работодателя: {card.options.join(" · ")}</p>}
      {card.note && !edited(card) && <p className={card.status === "needs_input" ? "notice" : "hint"}>{card.note}</p>}
      {card.answer_mode === "approach" && <p className="hint">Предлагаемый подход к задаче</p>}
      {card.choices?.length ? <div className="region-tabs" role="group" aria-label={card.question}>
        {card.choices.map(choice => <button key={choice} type="button" aria-pressed={text(card) === choice}
          className={text(card) === choice ? "button primary" : "button"}
          onClick={() => setEdits(old => ({...old, [`${draftId}:${card.id}`]: choice}))}>{choice}</button>)}
      </div> : null}
      <label>Ответ на {card.source === "draft" ? "первое сообщение" : `вопрос ${index}`}<textarea rows={4}
        value={text(card)} placeholder={card.status === "queued" ? "Ответ появится автоматически" : "Введите или уточните точный ответ на английском"}
        onChange={event => setEdits(old => ({...old, [`${draftId}:${card.id}`]: event.target.value}))}/></label>
      <button type="button" className="button primary" disabled={busy || !text(card).trim()} onClick={() => onCopy(text(card))}>
        <Copy size={15}/> {card.source === "draft" ? "Скопировать сообщение" : `Скопировать ответ ${index}`}</button>
      {!!card.evidence_ids.length && <details><summary>Основание ответа</summary><ul>{card.evidence_ids.map(id =>
        <li key={id}>{facts[id] || (id.startsWith("approved.") ? "Сохранённый вами ответ" : "Подтверждённое значение профиля")}</li>)}</ul></details>}
    </article>)}
  </div>;
}
